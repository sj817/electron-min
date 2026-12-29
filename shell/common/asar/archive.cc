// Copyright (c) 2014 GitHub, Inc.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/asar/archive.h"

#include <algorithm>
#include <cstdint>
#include <limits>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "base/check.h"
#include "base/containers/span.h"
#include "base/files/file.h"
#include "base/files/file_util.h"
#include "base/logging.h"
#include "base/memory/raw_ptr.h"
#include "base/pickle.h"
#include "base/strings/string_number_conversions.h"
#include "base/strings/string_util.h"
#include "base/strings/utf_string_conversion_utils.h"
#include "electron/fuses.h"
#include "shell/common/asar/asar_util.h"
#include "shell/common/asar/scoped_temporary_file.h"
#include "shell/common/thread_restrictions.h"

#if BUILDFLAG(IS_WIN)
#include <windows.h>

#include <io.h>
#endif

namespace asar {

namespace {

#if BUILDFLAG(IS_WIN)
const char kSeparators[] = "\\/";
#else
const char kSeparators[] = "/";
#endif

// Upper bound on how many "link" entries may be chained while resolving a
// single path. Legitimate archives only ever produce short link chains (one
// hop per symlinked directory captured at pack time), so this generous limit
// never rejects a valid lookup, while stopping a header whose links form a
// cycle from recursing until the stack is exhausted.
constexpr int kMaxLinkDepth = 40;

// Same nesting limit base::JSONReader applies by default.
constexpr int kMaxJsonDepth = 200;

constexpr uint32_t kNone = std::numeric_limits<uint32_t>::max();

}  // namespace

// The header as one flat array. Every node is a record of 16 bytes, and a
// directory's children are a contiguous, name-sorted run of |nodes| so lookups
// are a binary search. The names stay where they are in the mapped header.
// Semantics follow the former base::DictValue walk exactly, including how keys
// of an unexpected type are treated.
struct Archive::Index {
  struct Str {
    uint32_t off = 0;
    uint32_t len = 0;
  };

  // Set in Str::off for a string in |pool|: one with escapes, or any string if
  // the header isn't mapped.
  static constexpr uint32_t kInPool = 1u << 31;

  struct Strings {
    std::string_view View(Str s) const {
      return (s.off & kInPool ? std::string_view(pool) : header)
          .substr(s.off & ~kInPool, s.len);
    }

    std::string_view header;
    std::string pool;
  };

  enum Flags : uint16_t {
    kIsDict = 1 << 0,       // the entry's value is an object
    kLinkKey = 1 << 1,      // has a "link" key (any type)
    kLink = 1 << 2,         // "link" is a string
    kFilesKey = 1 << 3,     // has a "files" key (any type)
    kFiles = 1 << 4,        // "files" is an object
    kSize = 1 << 5,         // "size" is an int
    kOffset = 1 << 6,       // "offset" is a string holding a uint64
    kOffsetKey = 1 << 7,    // "offset" is a string (parsable or not)
    kUnpacked = 1 << 8,     // "unpacked": true
    kExecutable = 1 << 9,   // "executable": true
  };
  // The other bits of the flags are the upper bits of the offset.
  static constexpr int kOffsetHighShift = 10;

  struct Node {
    std::string_view Link(const Strings& in) const { return in.View({a, b}); }
    uint32_t first_child() const { return a; }
    uint32_t child_count() const { return b; }
    uint64_t offset() const {
      return a | (uint64_t{flags} >> kOffsetHighShift) << 32;
    }
    int32_t size() const { return static_cast<int32_t>(b); }

    uint32_t name = 0;
    uint16_t name_length = 0;
    uint16_t flags = 0;
    // Depends on the first of these flags that is set: kLink, the link target;
    // kFiles, the children; none, offset and size of the file.
    uint32_t a = 0;
    uint32_t b = 0;
  };
  static_assert(sizeof(Node) == 16);

  struct Integrity {
    Str algorithm;
    Str hash;
    uint32_t first_block = 0;
    uint32_t block_count = 0;
    int32_t block_size = 0;
    bool has_algorithm = false;
    bool has_hash = false;
    bool has_block_size = false;
    bool has_blocks = false;
    bool bad_block = false;
  };

  std::string_view View(Str s) const { return strings.View(s); }
  std::string_view Name(const Node& node) const {
    return strings.View({node.name, node.name_length});
  }

  // Child |name| of the "files" object of |dir|, or kNone.
  uint32_t FindChild(uint32_t files_owner, std::string_view name) const {
    const Node& d = nodes[files_owner];
    const auto first = nodes.begin() + d.first_child();
    const auto last = first + d.child_count();
    const auto it = std::lower_bound(
        first, last, name,
        [this](const Node& n, auto key) { return Name(n) < key; });
    if (it == last || Name(*it) != name)
      return kNone;
    return static_cast<uint32_t>(it - nodes.begin());
  }

  std::vector<Node> nodes;  // nodes[0] is the root
  // One for each node, or empty if integrity isn't kept.
  std::vector<uint32_t> node_integrity;
  std::vector<Str> blocks;
  std::vector<Integrity> integrities;
  Strings strings;
};

namespace {

using Index = Archive::Index;

// What HeaderParser makes of the header, in the order in which it finds it.
struct ParsedHeader {
  struct Node {
    uint64_t offset = 0;
    Index::Str name;
    Index::Str link;
    uint32_t first_child = 0;
    uint32_t child_count = 0;
    uint32_t integrity = kNone;
    int32_t size = 0;
    uint16_t flags = 0;
  };

  std::string_view Name(uint32_t node) const {
    return strings.View(nodes[node].name);
  }

  std::unique_ptr<Index> ToIndex(bool keep_integrity) &&;

  std::vector<Node> nodes;
  std::vector<uint32_t> children;
  std::vector<Index::Str> blocks;
  std::vector<Index::Integrity> integrities;
  Index::Strings strings;
};

std::unique_ptr<Index> ParsedHeader::ToIndex(bool keep_integrity) && {
  auto index = std::make_unique<Index>();
  index->nodes.reserve(nodes.size());
  if (keep_integrity)
    index->node_integrity.reserve(nodes.size());
  // The nodes in their new order: each directory is followed, at some point, by
  // all of its children.
  std::vector<uint32_t> order;
  order.reserve(nodes.size());
  order.push_back(0);
  for (size_t i = 0; i < order.size(); ++i) {
    const Node& from = nodes[order[i]];
    Index::Node to;
    if (from.name.len > std::numeric_limits<uint16_t>::max())
      return nullptr;
    to.name = from.name.off;
    to.name_length = static_cast<uint16_t>(from.name.len);
    to.flags = from.flags;
    if (from.flags & Index::kLink) {
      to.flags &= ~(Index::kFiles | Index::kSize | Index::kOffset);
      to.a = from.link.off;
      to.b = from.link.len;
    } else if (from.flags & Index::kFiles) {
      to.flags &= ~(Index::kSize | Index::kOffset);
      to.a = static_cast<uint32_t>(order.size());
      to.b = from.child_count;
      const auto first = children.begin() + from.first_child;
      order.insert(order.end(), first, first + from.child_count);
    } else {
      if (from.size < 0)
        to.flags &= ~Index::kSize;
      const uint64_t high = from.offset >> 32;
      if (high >> (16 - Index::kOffsetHighShift))
        to.flags &= ~Index::kOffset;  // no file is that large
      else
        to.flags |= static_cast<uint16_t>(high << Index::kOffsetHighShift);
      to.a = static_cast<uint32_t>(from.offset);
      to.b = static_cast<uint32_t>(from.size);
    }
    index->nodes.push_back(to);
    if (keep_integrity)
      index->node_integrity.push_back(from.integrity);
  }
  index->blocks = std::move(blocks);
  index->integrities = std::move(integrities);
  index->strings = std::move(strings);
  index->nodes.shrink_to_fit();
  index->blocks.shrink_to_fit();
  index->integrities.shrink_to_fit();
  index->strings.pool.shrink_to_fit();
  return index;
}

// A strict JSON reader for the asar header, so a generic value tree is never
// built, not even temporarily.
class HeaderParser {
 public:
  // The strings of |out| point into |json| if |json_is_kept|.
  HeaderParser(std::string_view json,
               bool json_is_kept,
               ParsedHeader* out,
               bool keep_integrity)
      : s_(json), out_(out), keep_integrity_(keep_integrity) {
    if (json_is_kept && json.size() < Index::kInPool)
      out_->strings.header = json;
  }

  bool Parse() {
    out_->nodes.emplace_back();
    out_->nodes[0].flags = Index::kIsDict;
    SkipWs();
    if (!Peek('{') || !ParseNode(0, 1))
      return false;
    SkipWs();
    return pos_ == s_.size();
  }

 private:
  bool Peek(char c) { return pos_ < s_.size() && s_[pos_] == c; }
  bool Eat(char c) {
    SkipWs();
    if (!Peek(c))
      return false;
    ++pos_;
    return true;
  }
  void SkipWs() {
    while (pos_ < s_.size() && (s_[pos_] == ' ' || s_[pos_] == '\n' ||
                                s_[pos_] == '\r' || s_[pos_] == '\t'))
      ++pos_;
  }

  // |v| is what String() read last.
  Index::Str Intern(std::string_view v) {
    const uint32_t length = static_cast<uint32_t>(v.size());
    if (string_end_ > v.size() && !out_->strings.header.empty()) {
      // Something else is there if the string had escapes.
      const size_t start = string_end_ - v.size();
      if (s_.substr(start, v.size()) == v && s_[start - 1] == '"')
        return {static_cast<uint32_t>(start), length};
    }
    std::string& pool = out_->strings.pool;
    CHECK_LT(pool.size(), size_t{Index::kInPool});
    const Index::Str r{Index::kInPool | static_cast<uint32_t>(pool.size()),
                       length};
    pool.append(v);
    return r;
  }

  bool Hex(size_t n, uint32_t* v) {
    if (pos_ + n > s_.size())
      return false;
    *v = 0;
    for (size_t i = 0; i < n; ++i) {
      if (!base::IsHexDigit(s_[pos_ + i]))
        return false;
      *v = *v * 16 + static_cast<uint32_t>(base::HexDigitToInt(s_[pos_ + i]));
    }
    pos_ += n;
    return true;
  }

  // Parses a string at pos_ into |out| (cleared first).
  bool String(std::string* out) {
    out->clear();
    if (!Eat('"'))
      return false;
    for (;;) {
      size_t run = pos_;
      while (pos_ < s_.size() && s_[pos_] != '"' && s_[pos_] != '\\' &&
             static_cast<unsigned char>(s_[pos_]) >= 0x20)
        ++pos_;
      out->append(s_.substr(run, pos_ - run));
      if (pos_ >= s_.size())
        return false;
      const char c = s_[pos_++];
      if (c == '"') {
        string_end_ = pos_ - 1;
        return true;
      }
      if (c != '\\')
        return false;  // raw control character
      if (pos_ >= s_.size())
        return false;
      const char e = s_[pos_++];
      uint32_t cp;
      switch (e) {
        case '"': case '\\': case '/': out->push_back(e); break;
        case 'b': out->push_back('\b'); break;
        case 'f': out->push_back('\f'); break;
        case 'n': out->push_back('\n'); break;
        case 'r': out->push_back('\r'); break;
        case 't': out->push_back('\t'); break;
        case 'v': out->push_back('\v'); break;  // Chromium extension
        case 'x':                               // Chromium extension
          if (!Hex(2, &cp))
            return false;
          base::WriteUnicodeCharacter(static_cast<base_icu::UChar32>(cp), out);
          break;
        case 'u': {
          if (!Hex(4, &cp))
            return false;
          if (cp >= 0xD800 && cp <= 0xDBFF) {
            uint32_t lo;
            if (s_.substr(pos_, 2) != "\\u")
              return false;
            pos_ += 2;
            if (!Hex(4, &lo) || lo < 0xDC00 || lo > 0xDFFF)
              return false;
            cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
          } else if (cp >= 0xDC00 && cp <= 0xDFFF) {
            return false;
          }
          base::WriteUnicodeCharacter(static_cast<base_icu::UChar32>(cp), out);
          break;
        }
        default:
          return false;
      }
    }
  }

  // Parses a number; |*is_int| tells whether it is an integer that fits int.
  bool Number(bool* is_int, int32_t* value) {
    SkipWs();
    const size_t start = pos_;
    if (Peek('-'))
      ++pos_;
    const size_t digits = pos_;
    while (pos_ < s_.size() && base::IsAsciiDigit(s_[pos_]))
      ++pos_;
    if (pos_ == digits || (s_[digits] == '0' && pos_ - digits > 1))
      return false;
    bool integral = true;
    if (Peek('.')) {
      integral = false;
      const size_t f = ++pos_;
      while (pos_ < s_.size() && base::IsAsciiDigit(s_[pos_]))
        ++pos_;
      if (pos_ == f)
        return false;
    }
    if (Peek('e') || Peek('E')) {
      integral = false;
      ++pos_;
      if (Peek('+') || Peek('-'))
        ++pos_;
      const size_t x = pos_;
      while (pos_ < s_.size() && base::IsAsciiDigit(s_[pos_]))
        ++pos_;
      if (pos_ == x)
        return false;
    }
    int v;
    *is_int = integral && base::StringToInt(s_.substr(start, pos_ - start), &v);
    *value = *is_int ? v : 0;
    return true;
  }

  // A value that is read as an int only if it is an integer literal fitting
  // int (as base::JSONReader would produce Value::Type::INTEGER); any other
  // value is skipped and |*is_int| is false.
  bool IntValue(int depth, bool* is_int, int32_t* v) {
    SkipWs();
    *is_int = false;
    *v = 0;
    if (pos_ < s_.size() && (s_[pos_] == '-' || base::IsAsciiDigit(s_[pos_])))
      return Number(is_int, v);
    return SkipValue(depth);
  }

  bool Literal(std::string_view word) {
    SkipWs();
    if (s_.substr(pos_, word.size()) != word)
      return false;
    pos_ += word.size();
    return true;
  }

  // Returns 1 for true, 0 for false, -1 for anything else (skipped).
  int Bool(int depth) {
    SkipWs();
    if (Literal("true"))
      return 1;
    if (Literal("false"))
      return 0;
    return SkipValue(depth) ? -1 : -2;
  }

  bool SkipValue(int depth) {
    if (depth > kMaxJsonDepth)
      return false;
    SkipWs();
    if (pos_ >= s_.size())
      return false;
    switch (s_[pos_]) {
      case '"':
        return String(&scratch_);
      case '{':
        ++pos_;
        if (Eat('}'))
          return true;
        do {
          if (!String(&scratch_) || !Eat(':') || !SkipValue(depth + 1))
            return false;
        } while (Eat(','));
        return Eat('}');
      case '[':
        ++pos_;
        if (Eat(']'))
          return true;
        do {
          if (!SkipValue(depth + 1))
            return false;
        } while (Eat(','));
        return Eat(']');
      case 't':
        return Literal("true");
      case 'f':
        return Literal("false");
      case 'n':
        return Literal("null");
      default: {
        bool is_int;
        int32_t v;
        return Number(&is_int, &v);
      }
    }
  }

  // Value at pos_ is a string? (Does not consume.)
  bool AtString() {
    SkipWs();
    return Peek('"');
  }
  bool AtObject() {
    SkipWs();
    return Peek('{');
  }

  bool ParseIntegrity(uint32_t node, int depth) {
    Index::Integrity rec;
    std::string key, value;
    ++pos_;  // '{'
    if (!Eat('}')) {
      do {
        if (!String(&key) || !Eat(':'))
          return false;
        if (key == "algorithm" && AtString()) {
          if (!String(&value))
            return false;
          rec.algorithm = Intern(value);
          rec.has_algorithm = true;
        } else if (key == "hash" && AtString()) {
          if (!String(&value))
            return false;
          rec.hash = Intern(value);
          rec.has_hash = true;
        } else if (key == "blockSize") {
          bool is_int;
          int32_t v;
          if (!IntValue(depth + 1, &is_int, &v))
            return false;
          rec.has_block_size = is_int;
          rec.block_size = v;
        } else if (key == "blocks" && (SkipWs(), Peek('['))) {
          ++pos_;
          rec.has_blocks = true;
          rec.bad_block = false;
          rec.first_block = static_cast<uint32_t>(out_->blocks.size());
          rec.block_count = 0;
          if (!Eat(']')) {
            do {
              if (AtString()) {
                if (!String(&value))
                  return false;
                out_->blocks.push_back(Intern(value));
                ++rec.block_count;
              } else {
                if (!SkipValue(depth + 2))
                  return false;
                rec.bad_block = true;
              }
            } while (Eat(','));
            if (!Eat(']'))
              return false;
          }
        } else if (!SkipValue(depth + 1)) {
          return false;
        }
      } while (Eat(','));
      if (!Eat('}'))
        return false;
    }
    out_->nodes[node].integrity =
        static_cast<uint32_t>(out_->integrities.size());
    out_->integrities.push_back(rec);
    return true;
  }

  // pos_ is at the '{' of the object describing |node|.
  bool ParseNode(uint32_t node, int depth) {
    if (depth > kMaxJsonDepth)
      return false;
    std::string key, value;
    ++pos_;
    if (Eat('}'))
      return true;
    do {
      if (!String(&key) || !Eat(':'))
        return false;
      uint16_t& flags = out_->nodes[node].flags;
      if (key == "files") {
        flags |= Index::kFilesKey;
        if (AtObject()) {
          if (!ParseFiles(node, depth + 1))
            return false;
          out_->nodes[node].flags |= Index::kFiles;
        } else {
          out_->nodes[node].flags &= ~Index::kFiles;
          if (!SkipValue(depth + 1))
            return false;
        }
      } else if (key == "link") {
        flags |= Index::kLinkKey;
        if (AtString()) {
          if (!String(&value))
            return false;
          out_->nodes[node].link = Intern(value);
          out_->nodes[node].flags |= Index::kLink;
        } else {
          flags &= ~Index::kLink;
          if (!SkipValue(depth + 1))
            return false;
        }
      } else if (key == "size") {
        bool is_int;
        int32_t v;
        if (!IntValue(depth + 1, &is_int, &v))
          return false;
        if (is_int) {
          flags |= Index::kSize;
          out_->nodes[node].size = v;
        } else {
          flags &= ~Index::kSize;
        }
      } else if (key == "offset") {
        if (AtString()) {
          if (!String(&value))
            return false;
          uint64_t off;
          flags |= Index::kOffsetKey;
          if (base::StringToUint64(value, &off)) {
            flags |= Index::kOffset;
            out_->nodes[node].offset = off;
          } else {
            flags &= ~Index::kOffset;
          }
        } else {
          flags &= ~(Index::kOffset | Index::kOffsetKey);
          if (!SkipValue(depth + 1))
            return false;
        }
      } else if (key == "unpacked" || key == "executable") {
        const uint16_t bit =
            key == "unpacked" ? Index::kUnpacked : Index::kExecutable;
        const int b = Bool(depth + 1);
        if (b == -2)
          return false;
        if (b == 1)
          flags |= bit;
        else
          flags &= ~bit;
      } else if (key == "integrity" && keep_integrity_ && AtObject()) {
        if (!ParseIntegrity(node, depth + 1))
          return false;
      } else {
        if (key == "integrity")
          out_->nodes[node].integrity = kNone;
        if (!SkipValue(depth + 1))
          return false;
      }
    } while (Eat(','));
    return Eat('}');
  }

  // pos_ is at the '{' of |parent|'s "files" object.
  bool ParseFiles(uint32_t parent, int depth) {
    if (depth > kMaxJsonDepth)
      return false;
    std::vector<uint32_t> kids;
    std::string name;
    ++pos_;
    if (!Eat('}')) {
      do {
        if (!String(&name) || !Eat(':'))
          return false;
        const uint32_t child = static_cast<uint32_t>(out_->nodes.size());
        out_->nodes.emplace_back();
        out_->nodes[child].name = Intern(name);
        if (AtObject()) {
          out_->nodes[child].flags = Index::kIsDict;
          if (!ParseNode(child, depth + 1))
            return false;
        } else if (!SkipValue(depth + 1)) {
          return false;
        }
        kids.push_back(child);
      } while (Eat(','));
      if (!Eat('}'))
        return false;
    }
    // Sorted by name; for a repeated name the last one wins, as in a dict.
    std::stable_sort(kids.begin(), kids.end(), [this](uint32_t a, uint32_t b) {
      return out_->Name(a) < out_->Name(b);
    });
    std::vector<uint32_t> unique;
    unique.reserve(kids.size());
    for (size_t i = 0; i < kids.size(); ++i) {
      if (i + 1 < kids.size() &&
          out_->Name(kids[i]) == out_->Name(kids[i + 1]))
        continue;
      unique.push_back(kids[i]);
    }
    ParsedHeader::Node& p = out_->nodes[parent];
    p.first_child = static_cast<uint32_t>(out_->children.size());
    p.child_count = static_cast<uint32_t>(unique.size());
    out_->children.insert(out_->children.end(), unique.begin(), unique.end());
    return true;
  }

  std::string_view s_;
  size_t pos_ = 0;
  size_t string_end_ = 0;  // of the closing quote
  raw_ptr<ParsedHeader> out_;
  const bool keep_integrity_;
  std::string scratch_;
};

uint32_t GetNodeFromPath(const Index& index, std::string_view path, int depth);

// The node whose "files" object holds |dir|'s entries, or kNone.
uint32_t GetFilesOwner(const Index& index, uint32_t dir, int depth) {
  const Index::Node& d = index.nodes[dir];
  // Test for symbol linked directory.
  if (d.flags & Index::kLink) {
    if (depth >= kMaxLinkDepth)
      return kNone;
    const uint32_t linked =
        GetNodeFromPath(index, d.Link(index.strings), depth + 1);
    if (linked == kNone)
      return kNone;
    return (index.nodes[linked].flags & Index::kFiles) ? linked : kNone;
  }
  return (d.flags & Index::kFiles) ? dir : kNone;
}

// Gets the node of "path" from the root. Walks |path| one component at a time
// as views into the caller's string; nothing is copied. Empty components
// (leading, trailing or doubled separators) are skipped; "." and ".." are
// ordinary names here -- callers pass lexically normalized paths.
uint32_t GetNodeFromPath(const Index& index, std::string_view path, int depth) {
  uint32_t node = 0;
  while (!path.empty()) {
    const size_t delimiter_position = path.find_first_of(kSeparators);
    const std::string_view component = path.substr(0, delimiter_position);
    if (!component.empty()) {
      const uint32_t owner = GetFilesOwner(index, node, depth);
      if (owner == kNone)
        return kNone;
      node = index.FindChild(owner, component);
      if (node == kNone || !(index.nodes[node].flags & Index::kIsDict))
        return kNone;
    }
    if (delimiter_position == std::string_view::npos)
      break;
    path.remove_prefix(delimiter_position + 1);
  }
  return node;
}

bool FillFileInfoWithNode(Archive::FileInfo* info,
                          uint32_t header_size,
                          uint64_t file_size,
                          bool load_integrity,
                          const Index& index,
                          uint32_t n) {
  const Index::Node& node = index.nodes[n];
  if (!(node.flags & Index::kSize))
    return false;
  info->size = static_cast<uint32_t>(node.size());

  if (node.flags & Index::kUnpacked) {
    info->unpacked = true;
    return true;
  }
  info->unpacked = false;

  if (!(node.flags & Index::kOffset))
    return false;
  const uint64_t relative_offset = node.offset();

  // Init() guarantees |file_size| >= |header_size|.
  const uint64_t content_size = file_size - header_size;
  if (relative_offset > content_size ||
      info->size > content_size - relative_offset) {
    return false;
  }
  info->offset = header_size + relative_offset;

  info->executable = node.flags & Index::kExecutable;

#if BUILDFLAG(IS_MAC) || BUILDFLAG(IS_WIN)
  if (load_integrity &&
      electron::fuses::IsEmbeddedAsarIntegrityValidationEnabled()) {
    if (index.node_integrity[n] != kNone) {
      const Index::Integrity& rec = index.integrities[index.node_integrity[n]];
      if (rec.has_algorithm && rec.has_hash && rec.has_block_size &&
          rec.block_size > 0 && rec.has_blocks) {
        if (rec.bad_block) {
          LOG(FATAL) << "Invalid block integrity value for file in ASAR archive";
        }
        IntegrityPayload integrity_payload;
        integrity_payload.hash = std::string(index.View(rec.hash));
        integrity_payload.block_size = static_cast<uint32_t>(rec.block_size);
        integrity_payload.blocks.reserve(rec.block_count);
        for (uint32_t i = 0; i < rec.block_count; ++i) {
          integrity_payload.blocks.emplace_back(
              index.View(index.blocks[rec.first_block + i]));
        }
        if (index.View(rec.algorithm) == "SHA256") {
          integrity_payload.algorithm = HashAlgorithm::kSHA256;
          info->integrity = std::move(integrity_payload);
        }
      }
    }

    if (!info->integrity.has_value()) {
      LOG(FATAL) << "Failed to read integrity for file in ASAR archive";
    }
  }
#endif

  return true;
}

}  // namespace

IntegrityPayload::IntegrityPayload() = default;
IntegrityPayload::~IntegrityPayload() = default;
IntegrityPayload::IntegrityPayload(const IntegrityPayload& other) = default;
IntegrityPayload::IntegrityPayload(IntegrityPayload&& other) = default;
IntegrityPayload& IntegrityPayload::operator=(const IntegrityPayload& other) =
    default;
IntegrityPayload& IntegrityPayload::operator=(IntegrityPayload&& other) =
    default;

Archive::FileInfo::FileInfo() = default;
Archive::FileInfo::~FileInfo() = default;

Archive::Archive(const base::FilePath& path) : path_{path} {
  electron::ScopedAllowBlockingForElectron allow_blocking;
  file_.Initialize(path_, base::File::FLAG_OPEN | base::File::FLAG_READ);
#if BUILDFLAG(IS_WIN)
  fd_ = _open_osfhandle(reinterpret_cast<intptr_t>(file_.GetPlatformFile()), 0);
#elif BUILDFLAG(IS_POSIX)
  fd_ = file_.GetPlatformFile();
#endif
}

Archive::~Archive() {
#if BUILDFLAG(IS_WIN)
  if (fd_ != -1) {
    _close(fd_);
    // Don't close the handle since we already closed the fd.
    file_.TakePlatformFile();
  }
#endif
  electron::ScopedAllowBlockingForElectron allow_blocking;
  file_.Close();
}

bool Archive::IsSameFile(const Archive& other) const {
#if BUILDFLAG(IS_WIN)
  BY_HANDLE_FILE_INFORMATION a, b;
  return file_.IsValid() && other.file_.IsValid() &&
         ::GetFileInformationByHandle(file_.GetPlatformFile(), &a) &&
         ::GetFileInformationByHandle(other.file_.GetPlatformFile(), &b) &&
         a.dwVolumeSerialNumber == b.dwVolumeSerialNumber &&
         a.nFileIndexHigh == b.nFileIndexHigh &&
         a.nFileIndexLow == b.nFileIndexLow;
#else
  return false;
#endif
}

bool Archive::Init() {
  // Should only be initialized once
  CHECK(!initialized_);
  initialized_ = true;

  if (!file_.IsValid()) {
    if (file_.error_details() != base::File::FILE_ERROR_NOT_FOUND) {
      LOG(WARNING) << "Opening " << path_.value() << ": "
                   << base::File::ErrorToString(file_.error_details());
    }
    return false;
  }

  std::vector<uint8_t> buf;

  buf.resize(8);
  {
    electron::ScopedAllowBlockingForElectron allow_blocking;
    if (!file_.ReadAtCurrentPosAndCheck(buf)) {
      PLOG(ERROR) << "Failed to read header size from " << path_.value();
      return false;
    }
  }

  uint32_t size;
  if (!base::PickleIterator(base::Pickle::WithData(buf)).ReadUInt32(&size)) {
    LOG(ERROR) << "Failed to parse header size from " << path_.value();
    return false;
  }

  int64_t file_length;
  {
    electron::ScopedAllowBlockingForElectron allow_blocking;
    file_length = file_.GetLength();
  }
  if (file_length < 0 || static_cast<uint64_t>(file_length) < buf.size() ||
      size > static_cast<uint64_t>(file_length) - buf.size()) {
    LOG(ERROR) << "Header size exceeds archive size in " << path_.value();
    return false;
  }
  file_size_ = static_cast<uint64_t>(file_length);

  bool validate = false;
#if BUILDFLAG(IS_MAC) || BUILDFLAG(IS_WIN)
  validate = electron::fuses::IsEmbeddedAsarIntegrityValidationEnabled() &&
             RelativePath().has_value();
#endif

  // The names in the header are used in place. A header that has to be
  // validated is copied, so that it is what was validated.
  const base::span<const uint8_t> mapped_header =
      validate ? base::span<const uint8_t>() : MappedBytes(buf.size(), size);
  if (mapped_header.empty()) {
    buf.resize(size);
    electron::ScopedAllowBlockingForElectron allow_blocking;
    if (!file_.ReadAtCurrentPosAndCheck(buf)) {
      PLOG(ERROR) << "Failed to read header from " << path_.value();
      return false;
    }
  }

  // A view into the mapping or |buf|; the header is never copied.
  std::string_view header;
  const base::Pickle pickle = base::Pickle::WithUnownedBuffer(
      mapped_header.empty() ? base::span<const uint8_t>(buf) : mapped_header);
  if (!base::PickleIterator(pickle).ReadStringPiece(&header)) {
    LOG(ERROR) << "Failed to parse header from " << path_.value();
    return false;
  }

#if BUILDFLAG(IS_MAC) || BUILDFLAG(IS_WIN)
  // Validate header signature if required and possible
  if (validate) {
    std::optional<IntegrityPayload> integrity = HeaderIntegrity();
    if (!integrity.has_value()) {
      LOG(FATAL) << "Failed to get integrity for validatable asar archive: "
                 << RelativePath().value();
    }

    // Currently we only support the sha256 algorithm, we can add support for
    // more below ensure we read them in preference order from most secure to
    // least
    if (integrity->algorithm != HashAlgorithm::kNone) {
      ValidateIntegrityOrDie(base::as_byte_span(header), *integrity,
                             "<header>");
    } else {
      LOG(FATAL) << "No eligible hash for validatable asar archive: "
                 << RelativePath().value();
    }

    header_validated_ = true;
  }
#endif

  // Per-file integrity is only ever read when the header itself was
  // validated, so otherwise it is not kept at all.
  ParsedHeader parsed;
  std::unique_ptr<const Index> index;
  if (HeaderParser(header, !mapped_header.empty(), &parsed, header_validated_)
          .Parse()) {
    index = std::move(parsed).ToIndex(header_validated_);
  }
  if (!index) {
    LOG(ERROR) << "Failed to parse header";
    return false;
  }

  header_size_ = 8 + size;
  index_ = std::move(index);
  return true;
}

uint32_t Archive::LookupNode(std::string_view path) const {
  DCHECK(index_);
  return GetNodeFromPath(*index_, path, 0);
}

bool Archive::GetFileInfo(const base::FilePath& path, FileInfo* info) const {
  return GetFileInfo(path.AsUTF8Unsafe(), info, 0);
}

bool Archive::GetFileInfo(std::string_view path, FileInfo* info) const {
  return GetFileInfo(path, info, 0);
}

bool Archive::GetFileInfo(std::string_view path,
                          FileInfo* info,
                          int depth) const {
  if (!index_)
    return false;

  const uint32_t node = LookupNode(path);
  if (node == kNone)
    return false;

  const Index::Node& n = index_->nodes[node];
  if (n.flags & Index::kLink) {
    if (depth >= kMaxLinkDepth)
      return false;
    return GetFileInfo(n.Link(index_->strings), info, depth + 1);
  }

  return FillFileInfoWithNode(info, header_size_, file_size_, header_validated_,
                              *index_, node);
}

bool Archive::Stat(std::string_view path, Stats* stats) const {
  if (!index_)
    return false;

  const uint32_t node = LookupNode(path);
  if (node == kNone)
    return false;

  const Index::Node& n = index_->nodes[node];
  if (n.flags & Index::kLinkKey) {
    stats->type = FileType::kLink;
    return true;
  }

  if (n.flags & Index::kFilesKey) {
    stats->type = FileType::kDirectory;
    return true;
  }

  return FillFileInfoWithNode(stats, header_size_, file_size_,
                              header_validated_, *index_, node);
}

bool Archive::Readdir(std::string_view path,
                      std::vector<std::string>* names,
                      std::vector<FileType>* types) const {
  if (!index_)
    return false;

  const uint32_t node = LookupNode(path);
  if (node == kNone)
    return false;

  const uint32_t owner = GetFilesOwner(*index_, node, 0);
  if (owner == kNone)
    return false;

  const Index::Node& o = index_->nodes[owner];
  names->reserve(o.child_count());
  if (types)
    types->reserve(o.child_count());
  for (uint32_t i = 0; i < o.child_count(); ++i) {
    const Index::Node& child = index_->nodes[o.first_child() + i];
    names->emplace_back(index_->Name(child));
    if (types) {
      const uint16_t f = child.flags;
      if ((f & Index::kIsDict) && (f & Index::kLinkKey))
        types->push_back(FileType::kLink);
      else if ((f & Index::kIsDict) && (f & Index::kFilesKey))
        types->push_back(FileType::kDirectory);
      else
        types->push_back(FileType::kFile);
    }
  }
  return true;
}

bool Archive::Realpath(std::string_view path, std::string* realpath) const {
  if (!index_)
    return false;

  const uint32_t node = LookupNode(path);
  if (node == kNone)
    return false;

  const Index::Node& n = index_->nodes[node];
  if (n.flags & Index::kLink) {
    *realpath = std::string(n.Link(index_->strings));
    return true;
  }

  realpath->assign(path);
  return true;
}

bool Archive::CopyFileOut(const base::FilePath& path, base::FilePath* out) {
  if (!index_)
    return false;

  base::AutoLock auto_lock(external_files_lock_);

  auto it = external_files_.find(path.value());
  if (it != external_files_.end()) {
    *out = it->second->path();
    return true;
  }

  FileInfo info;
  if (!GetFileInfo(path, &info))
    return false;

  if (info.unpacked) {
    *out = path_.AddExtension(FILE_PATH_LITERAL("unpacked")).Append(path);
    return true;
  }

  auto temp_file = std::make_unique<ScopedTemporaryFile>();
  base::FilePath::StringType ext = path.Extension();
  if (!temp_file->InitFromFile(&file_, ext, info.offset, info.size,
                               info.integrity))
    return false;

#if BUILDFLAG(IS_POSIX)
  {
    // The temporary file is a cached, integrity-validated copy that may be
    // handed out again for the lifetime of this process, so make it read-only
    // to keep it from being modified out from under later consumers.
    electron::ScopedAllowBlockingForElectron allow_blocking;
    base::SetPosixFilePermissions(temp_file->path(),
                                  info.executable ? 0555 : 0444);
  }
#endif

  *out = temp_file->path();
  external_files_[path.value()] = std::move(temp_file);
  return true;
}

bool Archive::ReadFileAt(uint64_t offset, base::span<uint8_t> buf) {
  if (!file_.IsValid())
    return false;

  // Concurrent reads of |file_| are safe as long as every reader passes an
  // explicit offset (POSIX uses pread(); on Windows the offset is passed via
  // OVERLAPPED, though the shared file position still advances). All in-tree
  // readers of this handle - here, ScopedTemporaryFile::InitFromFile(), and
  // the fs wrapper reading GetUnsafeFD() - do so; the only current-position
  // reads happen in Init(), before the archive is shared.
  electron::ScopedAllowBlockingForElectron allow_blocking;
  return file_.ReadAndCheck(offset, buf);
}

base::span<const uint8_t> Archive::MappedBytes(uint64_t offset,
                                               uint32_t size) {
  base::AutoLock auto_lock(mapping_lock_);
  if (!mapping_tried_) {
    mapping_tried_ = true;
    electron::ScopedAllowBlockingForElectron allow_blocking;
    auto mapping = std::make_unique<base::MemoryMappedFile>();
    // Map through a duplicate of the retained handle so the view matches the
    // file Init() validated, even if the path was replaced since.
    if (mapping->Initialize(file_.Duplicate()))
      mapping_ = std::move(mapping);
  }
  if (!mapping_)
    return {};
  const base::span<const uint8_t> bytes = mapping_->bytes();
  if (offset > bytes.size() || size > bytes.size() - offset)
    return {};
  return bytes.subspan(static_cast<size_t>(offset), size);
}

base::span<const uint8_t> Archive::FindMappedBytes(
    base::span<const base::span<const uint8_t>> pieces) {
  if (!index_ || header_validated_)
    return {};
  size_t size = 0;
  for (const auto& piece : pieces)
    size += piece.size();
  constexpr uint16_t kFlags = Index::kIsDict | Index::kLinkKey |
                              Index::kFilesKey | Index::kSize |
                              Index::kOffset | Index::kUnpacked;
  constexpr uint16_t kIsFile = Index::kIsDict | Index::kSize | Index::kOffset;
  for (const Index::Node& node : index_->nodes) {
    if ((node.flags & kFlags) != kIsFile || node.size() < 0 ||
        static_cast<size_t>(node.size()) != size) {
      continue;
    }
    const base::span<const uint8_t> bytes =
        MappedBytes(node.offset() + header_size_, node.size());
    base::span<const uint8_t> rest = bytes;
    for (const auto& piece : pieces) {
      if (rest.size() < piece.size() || rest.first(piece.size()) != piece)
        break;
      rest = rest.subspan(piece.size());
    }
    if (!bytes.empty() && rest.empty())
      return bytes;
  }
  return {};
}

std::unique_ptr<base::MemoryMappedFile> Archive::MapWritableCopy(
    base::span<const uint8_t> bytes) {
  base::File file;
  int64_t offset = 0;
  {
    base::AutoLock auto_lock(mapping_lock_);
    if (!mapping_)
      return nullptr;
    offset = bytes.data() - mapping_->bytes().data();
    CHECK_GE(offset, 0);
    CHECK_LE(static_cast<size_t>(offset) + bytes.size(),
             mapping_->bytes().size());
    electron::ScopedAllowBlockingForElectron allow_blocking;
    file = file_.Duplicate();
  }
  auto copy = std::make_unique<base::MemoryMappedFile>();
  electron::ScopedAllowBlockingForElectron allow_blocking;
  if (!copy->Initialize(std::move(file), {offset, bytes.size()},
                        base::MemoryMappedFile::READ_WRITE_COPY)) {
    return nullptr;
  }
  return copy;
}

base::File Archive::DuplicateFile() {
  // Duplicate() on an invalid file returns an invalid file.
  electron::ScopedAllowBlockingForElectron allow_blocking;
  return file_.Duplicate();
}

int Archive::GetUnsafeFD() const {
  return fd_;
}

}  // namespace asar
