"""One-shot atomic application of all verified WebView3 v0.3.0 (Release-x64-v36) deep size cuts.

Enforces all standing invariants:
- Preserves CRLF / LF line endings of every modified file.
- Atomic write via .wv3tmp + os.replace.
- Dual-tree byte-for-byte SHA-256 sync between outer D:/Github/electron/ and inner dist/cr161/src/electron/.
- Preserves /O2 + PGO + ThinLTO on all hot paths (v8, blink/core hot, blink/platform, modules/{canvas,webgl,csspaint,webaudio},
  electron:electron_lib [required by check-release.py:69], skia, cc, viz, gpu/command_buffer, angle runtime, base, net,
  dav1d, libvpx, libjpeg_turbo, libwebp, crabbyavif, libyuv, harfbuzz, boringssl, opus, simdutf, zlib, uv, simdjson, ada).
- Zero global compiler define edits -> warm out/WebView3Release/thinlto-cache preserved for all untouched hot targets!
"""
import hashlib
import os
import re
import struct
import sys
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
INNER_E = SRC / "electron"
OUT = SRC / "out/WebView3Release"

modified_files: list[str] = []
dual_synced_relpaths: list[str] = []


def read_raw_and_norm(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    norm = raw.decode("utf-8").replace("\r\n", "\n")
    return norm, crlf


def atomic_write_norm(path: Path, norm_text: str, crlf: bool, dual_electron_rel: str | None = None):
    out_bytes = (norm_text.replace("\n", "\r\n") if crlf else norm_text).encode("utf-8")
    tmp = path.with_name(path.name + ".wv3tmp")
    tmp.write_bytes(out_bytes)
    os.replace(tmp, path)
    modified_files.append(str(path.relative_to(REPO)))
    if dual_electron_rel is not None:
        inner_p = INNER_E / dual_electron_rel
        outer_p = REPO / dual_electron_rel
        other_p = inner_p if path.resolve() == outer_p.resolve() else outer_p
        other_p.parent.mkdir(parents=True, exist_ok=True)
        otmp = other_p.with_name(other_p.name + ".wv3tmp")
        otmp.write_bytes(out_bytes)
        os.replace(otmp, other_p)
        h1 = hashlib.sha256(outer_p.read_bytes()).hexdigest()
        h2 = hashlib.sha256(inner_p.read_bytes()).hexdigest()
        assert h1 == h2, f"Dual-tree SHA-256 mismatch for {dual_electron_rel}: {h1} != {h2}"
        if dual_electron_rel not in dual_synced_relpaths:
            dual_synced_relpaths.append(dual_electron_rel)


def edit_file(path: Path, replacements: list[tuple[str, str]], dual_electron_rel: str | None = None):
    norm, crlf = read_raw_and_norm(path)
    for old, new in replacements:
        old_n = old.replace("\r\n", "\n")
        new_n = new.replace("\r\n", "\n")
        if old_n not in norm:
            if not new_n.strip() or new_n in norm:
                print(f"  [already applied] {path.relative_to(REPO)}: {old_n.splitlines()[0][:65]}")
                continue
            raise RuntimeError(f"Pattern not found in {path}:\n--- OLD ---\n{old_n}\n-----------")
        cnt = norm.count(old_n)
        if cnt != 1:
            raise RuntimeError(f"Pattern matched {cnt} times (expected 1) in {path}:\n{old_n[:140]}")
        norm = norm.replace(old_n, new_n, 1)
    atomic_write_norm(path, norm, crlf, dual_electron_rel=dual_electron_rel)


# ==============================================================================
# TRACK 1: Node & Electron High-Entropy V8 Bytecode Caches (-3.00 MiB .rdata)
# ==============================================================================
print("=== Track 1: Drop Node & Electron High-Entropy V8 Bytecode Caches ===")
edit_file(
    REPO / "build/args/webview3-release.gn",
    [
        (
            "enable_bluetooth_emulation = false",
            """enable_bluetooth_emulation = false

# v0.3.0 deep size cuts: omit high-entropy precompiled V8 bytecode caches
# (V8 heap snapshots remain active; cold JS builtins parse on demand in <1 ms).
node_use_node_code_cache = false
electron_generate_js2c_code_cache = false""",
        )
    ],
    dual_electron_rel="build/args/webview3-release.gn",
)


# ==============================================================================
# TRACK 2: Eliminate Duplicate Rust ICU4X (icu_capi + icu_locale_core) -> ICU4C
#          & Trim Unused confusables.cfu / translit / rbnf from icudtl.dat
# ==============================================================================
print("=== Track 2: Deduplicate Rust icu_capi -> ICU4C & Trim icudtl.dat ===")

# 2A. base/i18n/icubridge/normalizer.cc -> Direct UTF-16 ICU4C Normalizer2
_, crlf_norm = read_raw_and_norm(SRC / "base/i18n/icubridge/normalizer.cc")
atomic_write_norm(
    SRC / "base/i18n/icubridge/normalizer.cc",
    """// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "base/i18n/icubridge/normalizer.h"

#include <memory>
#include <string>
#include <string_view>

#include "base/check.h"
#include "base/notreached.h"
#include "third_party/icu/source/common/unicode/normalizer2.h"
#include "third_party/icu/source/common/unicode/unistr.h"
#include "third_party/icu/source/common/unicode/utypes.h"

namespace base::i18n {

namespace {

const icu::Normalizer2* GetIcuNormalizer(
    IcuBridge::Normalizer::NormalizationForm form) {
  UErrorCode status = U_ZERO_ERROR;
  const icu::Normalizer2* norm = nullptr;
  switch (form) {
    case IcuBridge::Normalizer::NormalizationForm::NFC:
      norm = icu::Normalizer2::getNFCInstance(status);
      break;
    case IcuBridge::Normalizer::NormalizationForm::NFKC:
      norm = icu::Normalizer2::getNFKCInstance(status);
      break;
    case IcuBridge::Normalizer::NormalizationForm::NFD:
      norm = icu::Normalizer2::getNFDInstance(status);
      break;
  }
  CHECK(U_SUCCESS(status) && norm);
  return norm;
}

class Icu4cBridgeNormalizer : public IcuBridge::Normalizer {
 public:
  Icu4cBridgeNormalizer() = default;
  ~Icu4cBridgeNormalizer() override = default;

  std::u16string Normalize(NormalizationForm normalization_form,
                           std::u16string_view input) const override {
    if (input.empty()) {
      return std::u16string();
    }
    UErrorCode status = U_ZERO_ERROR;
    const icu::Normalizer2* norm = GetIcuNormalizer(normalization_form);
    icu::UnicodeString src(false, input.data(),
                           static_cast<int32_t>(input.size()));
    icu::UnicodeString dst = norm->normalize(src, status);
    if (U_FAILURE(status)) {
      return std::u16string(input);
    }
    return std::u16string(dst.getBuffer(),
                          static_cast<size_t>(dst.length()));
  }

  bool IsNormalized(NormalizationForm normalization_form,
                    std::u16string_view input) const override {
    if (input.empty()) {
      return true;
    }
    UErrorCode status = U_ZERO_ERROR;
    const icu::Normalizer2* norm = GetIcuNormalizer(normalization_form);
    icu::UnicodeString src(false, input.data(),
                           static_cast<int32_t>(input.size()));
    UBool ok = norm->isNormalized(src, status);
    return U_SUCCESS(status) && ok;
  }
};

}  // namespace

std::unique_ptr<IcuBridge::Normalizer> CreateIcu4xNormalizer(
    base::PassKey<IcuBridge> pass_key) {
  return std::make_unique<Icu4cBridgeNormalizer>();
}

}  // namespace base::i18n
""",
    crlf_norm,
)

# 2B. base/i18n/tag_converters.h & tag_converters.cc -> ICU4C Locale::forLanguageTag + canonicalize
_, crlf_tch = read_raw_and_norm(SRC / "base/i18n/tag_converters.h")
atomic_write_norm(
    SRC / "base/i18n/tag_converters.h",
    """// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#ifndef BASE_I18N_TAG_CONVERTERS_H_
#define BASE_I18N_TAG_CONVERTERS_H_

#include <memory>
#include <optional>
#include <string_view>

#include "base/component_export.h"
#include "base/containers/fixed_flat_set.h"
#include "base/i18n/language_tag.h"

namespace base::i18n {

class COMPONENT_EXPORT(LANGUAGE_TAG) LanguageTagConverter {
 public:
  LanguageTagConverter();
  ~LanguageTagConverter();

  LanguageTagConverter(const LanguageTagConverter&) = delete;
  LanguageTagConverter& operator=(const LanguageTagConverter&) = delete;

  static const LanguageTagConverter& GetInstance();

  std::optional<LanguageTag> FromString(std::string_view tag) const;
  LanguageTag FromValidatedBcp47String(std::string_view tag) const;

 private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

COMPONENT_EXPORT(LANGUAGE_TAG)
std::optional<LanguageTag> GetLanguageTagFromString(std::string_view tag);

}  // namespace base::i18n

#endif  // BASE_I18N_TAG_CONVERTERS_H_
""",
    crlf_tch,
)

_, crlf_tcc = read_raw_and_norm(SRC / "base/i18n/tag_converters.cc")
atomic_write_norm(
    SRC / "base/i18n/tag_converters.cc",
    """// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "base/i18n/tag_converters.h"

#include <array>
#include <string>
#include <string_view>

#include "base/containers/fixed_flat_set.h"
#include "base/i18n/internal/bcp47_parser.h"
#include "base/i18n/internal/immutable_string.h"
#include "base/i18n/internal/legacy_icu_converter.h"
#include "base/i18n/language_tag.h"
#include "base/no_destructor.h"
#include "base/strings/string_util.h"
#include "build/build_config.h"
#include "third_party/icu/source/common/unicode/locid.h"
#include "third_party/icu/source/common/unicode/utypes.h"

namespace base::i18n {
namespace {

using ::base::i18n_internal::ConvertLegacyCodeToBcp47IfNecessary;
using ::base::i18n_internal::ImmutableString;

bool ShouldSkipCanonicalization(std::string_view tag) {
  size_t dash_pos = tag.find('-');
  std::string_view lang = tag.substr(0, dash_pos);
  static constexpr auto kLanguagesToSkipCanonicalization =
      base::MakeFixedFlatSet<std::string_view>({"sh"});
  return kLanguagesToSkipCanonicalization.contains(base::ToLowerASCII(lang));
}

std::string NormalizeAsciiBcp47Case(std::string_view raw) {
  std::string s(raw);
  for (char& c : s) {
    if (c == '_') {
      c = '-';
    }
  }
  std::string out;
  out.reserve(s.size());
  size_t pos = 0;
  size_t idx = 0;
  bool in_ext_or_priv = false;
  while (pos <= s.size()) {
    size_t next = s.find('-', pos);
    std::string_view part = (next == std::string::npos)
                                ? std::string_view(s).substr(pos)
                                : std::string_view(s).substr(pos, next - pos);
    if (part.empty()) {
      return std::string();
    }
    if (idx > 0) {
      out.push_back('-');
      if (part.size() == 1) {
        in_ext_or_priv = true;
      }
    }
    if (idx == 0 || in_ext_or_priv) {
      out.append(base::ToLowerASCII(part));
    } else if (part.size() == 4 && base::IsAsciiAlpha(part[0])) {
      out.push_back(base::ToUpperASCII(part[0]));
      out.append(base::ToLowerASCII(part.substr(1)));
    } else if ((part.size() == 2 && base::IsAsciiAlpha(part[0]) &&
                base::IsAsciiAlpha(part[1])) ||
               (part.size() == 3 && base::IsAsciiDigit(part[0]))) {
      out.append(base::ToUpperASCII(part));
    } else {
      out.append(base::ToLowerASCII(part));
    }
    if (next == std::string::npos) {
      break;
    }
    pos = next + 1;
    ++idx;
  }
  return out;
}

}  // namespace

class LanguageTagConverter::Impl {
 public:
  Impl() = default;
  ~Impl() = default;

  std::optional<LanguageTag> FromString(std::string_view tag) const {
    if (base::StartsWith(tag, "x-", base::CompareCase::INSENSITIVE_ASCII) ||
        base::StartsWith(tag, "x_", base::CompareCase::INSENSITIVE_ASCII)) {
      return std::nullopt;
    }
    std::string norm = NormalizeAsciiBcp47Case(tag);
    if (norm.empty() || !i18n_internal::ParseBcp47Tag(norm).has_value()) {
      return std::nullopt;
    }
    if (ShouldSkipCanonicalization(norm)) {
      std::array<std::string_view, 1> parts = {norm};
      return LanguageTag(ImmutableString(parts));
    }
    if (base::EqualsCaseInsensitiveASCII(norm, "und")) {
      std::array<std::string_view, 1> parts = {"und"};
      return LanguageTag(ImmutableString(parts));
    }
    UErrorCode status = U_ZERO_ERROR;
    icu::Locale loc = icu::Locale::forLanguageTag(norm, status);
    if (U_FAILURE(status) || loc.isBogus()) {
      return std::nullopt;
    }
    loc.canonicalize(status);
    if (U_FAILURE(status) || loc.isBogus()) {
      return std::nullopt;
    }
    std::string bcp47 = loc.toLanguageTag<std::string>(status);
    if (U_FAILURE(status) || bcp47.empty()) {
      return std::nullopt;
    }
    if (!i18n_internal::ParseBcp47Tag(bcp47).has_value()) {
      std::array<std::string_view, 1> parts = {norm};
      return LanguageTag(ImmutableString(parts));
    }
    std::array<std::string_view, 1> parts = {bcp47};
    return LanguageTag(ImmutableString(parts));
  }
};

LanguageTagConverter::~LanguageTagConverter() = default;
LanguageTagConverter::LanguageTagConverter()
    : impl_(std::make_unique<Impl>()) {}

const LanguageTagConverter& LanguageTagConverter::GetInstance() {
  static base::NoDestructor<LanguageTagConverter> instance;
  return *instance;
}

LanguageTag LanguageTagConverter::FromValidatedBcp47String(
    std::string_view tag) const {
  std::array<std::string_view, 1> parts = {tag};
  return LanguageTag(ImmutableString(parts));
}

std::optional<LanguageTag> LanguageTagConverter::FromString(
    std::string_view tag) const {
  if (tag.size() < 2) {
    return std::nullopt;
  }
#if BUILDFLAG(IS_WIN)
  if (base::EqualsCaseInsensitiveASCII(tag, "zh-chs")) {
    tag = "zh-CN";
  } else if (base::EqualsCaseInsensitiveASCII(tag, "zh-cht")) {
    tag = "zh-TW";
  }
#endif
  std::optional<std::string> bcp47_converted_tag =
      ConvertLegacyCodeToBcp47IfNecessary(tag);
  if (!bcp47_converted_tag.has_value()) {
    return impl_->FromString(tag);
  }
  return impl_->FromString(*bcp47_converted_tag);
}

std::optional<LanguageTag> GetLanguageTagFromString(std::string_view tag) {
  return LanguageTagConverter::GetInstance().FromString(tag);
}

}  // namespace base::i18n
""",
    crlf_tcc,
)

# 2C. base/i18n/language_tag_matcher.h & language_tag_matcher.cc -> Pure C++/ICU4C fallback graph
edit_file(
    SRC / "base/i18n/language_tag_matcher.h",
    [
        (
            """namespace icu4x {
class LocaleFallbacker;
}

namespace base::i18n {""",
            "namespace base::i18n {",
        ),
        (
            """  explicit LanguageTagMatcher(
      base::flat_map<LanguageTag, LanguageTag> closest_supported_tag,
      std::unique_ptr<icu4x::LocaleFallbacker> icu_fallbacker);

  base::flat_map<LanguageTag, LanguageTag> closest_supported_tag_;
  std::unique_ptr<icu4x::LocaleFallbacker> icu_fallbacker_;""",
            """  explicit LanguageTagMatcher(
      base::flat_map<LanguageTag, LanguageTag> closest_supported_tag);

  base::flat_map<LanguageTag, LanguageTag> closest_supported_tag_;""",
        ),
    ],
)

_, crlf_ltm = read_raw_and_norm(SRC / "base/i18n/language_tag_matcher.cc")
atomic_write_norm(
    SRC / "base/i18n/language_tag_matcher.cc",
    """// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "base/i18n/language_tag_matcher.h"

#include <algorithm>
#include <iterator>
#include <limits>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "base/containers/fixed_flat_map.h"
#include "base/containers/fixed_flat_set.h"
#include "base/containers/flat_map.h"
#include "base/containers/span.h"
#include "base/i18n/language_tag.h"
#include "base/i18n/tag_converters.h"
#include "third_party/abseil-cpp/absl/container/flat_hash_map.h"
#include "third_party/icu/source/common/unicode/locid.h"
#include "third_party/icu/source/common/unicode/utypes.h"

namespace base::i18n {
namespace {

void PushUniqueTag(std::vector<LanguageTag>& out,
                   const LanguageTag& origin,
                   std::string_view candidate) {
  if (candidate.empty() || candidate == "und" ||
      candidate == origin.tag_string()) {
    return;
  }
  auto parsed = LanguageTagConverter::GetInstance().FromString(candidate);
  if (!parsed || *parsed == origin || parsed->IsUndefined()) {
    return;
  }
  if (std::ranges::find(out, *parsed) == out.end()) {
    out.push_back(*parsed);
  }
}

std::vector<LanguageTag> GetFallbackLocales(const LanguageTag& locale) {
  std::vector<LanguageTag> result;
  if (locale.IsUndefined()) {
    return result;
  }

  UErrorCode status = U_ZERO_ERROR;
  icu::Locale loc = icu::Locale::forLanguageTag(locale.tag_string(), status);
  if (U_FAILURE(status) || loc.isBogus()) {
    return result;
  }

  std::string lang = loc.getLanguage();
  std::string script = loc.getScript();
  std::string country = loc.getCountry();

  // Maximize via ICU4C likely subtags to infer script affinity (e.g. zh-TW/HK/MO -> Hant).
  icu::Locale max_loc(loc);
  UErrorCode max_status = U_ZERO_ERROR;
  max_loc.addLikelySubtags(max_status);
  std::string likely_script =
      (U_SUCCESS(max_status) && !max_loc.isBogus()) ? max_loc.getScript() : "";

  if (!script.empty() && !country.empty()) {
    PushUniqueTag(result, locale, lang + "-" + script);
  } else if (script.empty() && !likely_script.empty() && !country.empty()) {
    // Preserve Traditional/Simplified Chinese and multi-script affinities.
    if (lang == "zh" && likely_script == "Hant") {
      PushUniqueTag(result, locale, "zh-Hant");
    } else if (lang == "sr" && likely_script == "Latn") {
      PushUniqueTag(result, locale, "sr-Latn");
    }
  }

  // Macro-region fallbacks used by Chromium locales (es-419, en-001).
  static constexpr auto kLatAmCountries =
      base::MakeFixedFlatSet<std::string_view>(
          {"AR", "BO", "BR", "BZ", "CL", "CO", "CR", "CU", "DO", "EC",
           "GT", "HN", "HT", "MX", "NI", "PA", "PE", "PR", "PY", "SV",
           "UY", "VE"});
  static constexpr auto kCommonwealthEnglish =
      base::MakeFixedFlatSet<std::string_view>(
          {"AU", "GB", "IE", "IN", "NZ", "SG", "ZA"});

  if (lang == "es" && kLatAmCountries.contains(country)) {
    PushUniqueTag(result, locale, "es-419");
  } else if (lang == "en" && kCommonwealthEnglish.contains(country)) {
    PushUniqueTag(result, locale, "en-001");
  }

  for (std::optional<LanguageTag> parent = locale.GetParentTag(); parent;
       parent = parent->GetParentTag()) {
    if (!parent->IsUndefined() &&
        std::ranges::find(result, *parent) == result.end()) {
      result.push_back(*parent);
    }
  }

  if (!lang.empty()) {
    PushUniqueTag(result, locale, lang);
  }
  return result;
}

float GetEdgeWeight(const LanguageTag& source, const LanguageTag& target) {
  static constexpr auto kNonDefaultEdges =
      base::MakeFixedFlatMap<std::pair<LanguageTag, LanguageTag>, float>({
          {{GetKnownLanguageTag("es-419"), GetKnownLanguageTag("es-MX")}, 0.8},
          {{GetKnownLanguageTag("en-001"), GetKnownLanguageTag("en-GB")}, 0.8},
          {{GetKnownLanguageTag("en-001"), GetKnownLanguageTag("en-US")}, 0.9},
          {{GetKnownLanguageTag("en"), GetKnownLanguageTag("en-US")}, 0.8},
          {{GetKnownLanguageTag("en"), GetKnownLanguageTag("en-GB")}, 0.9},
          {{GetKnownLanguageTag("es"), GetKnownLanguageTag("es-419")}, 0.8},
          {{GetKnownLanguageTag("pt"), GetKnownLanguageTag("pt-BR")}, 0.8},
          {{GetKnownLanguageTag("zh"), GetKnownLanguageTag("zh-CN")}, 0.8},
          {{GetKnownLanguageTag("zh-Hant"), GetKnownLanguageTag("zh-TW")}, 0.8},
      });

  if (auto it = kNonDefaultEdges.find({source, target});
      it != kNonDefaultEdges.end()) {
    return it->second;
  }
  return 1.0;
}

class LanguageTagPreferenceGraph {
 public:
  explicit LanguageTagPreferenceGraph(
      base::span<const LanguageTag> supported_tags) {
    for (const LanguageTag& supported_tag : supported_tags) {
      LanguageTag previous = supported_tag;
      for (const LanguageTag& fallback_tag :
           GetFallbackLocales(supported_tag)) {
        AddEdge(fallback_tag, previous);
        previous = fallback_tag;
      }
      SetDistance(supported_tag, supported_tag, 0);
    }

    AddEdge(GetKnownLanguageTag("en-PH"), GetKnownLanguageTag("en-US"));
    AddEdge(GetKnownLanguageTag("en-LR"), GetKnownLanguageTag("en-US"));
    AddEdge(GetKnownLanguageTag("en-CA"), GetKnownLanguageTag("en-GB"));
    AddEdge(GetKnownLanguageTag("en"), GetKnownLanguageTag("en-GB"));
  }

  base::flat_map<LanguageTag, LanguageTag> ComputeClosestSupportedTag() && {
    for (auto& it : distance_) {
      Dfs(it.first);
    }
    std::vector<std::pair<LanguageTag, LanguageTag>> output;
    output.reserve(closest_supported_tag_.size());
    std::ranges::move(closest_supported_tag_.begin(),
                      closest_supported_tag_.end(), std::back_inserter(output));
    return base::flat_map(std::move(output));
  }

 private:
  void AddEdge(LanguageTag source, LanguageTag target) {
    edges_[source].push_back(target);
    distance_.try_emplace(source, std::numeric_limits<float>::max());
  }

  void SetDistance(LanguageTag node, LanguageTag closest_node, float distance) {
    distance_.insert_or_assign(node, distance);
    closest_supported_tag_.insert_or_assign(node, closest_node);
  }

  struct Result {
    float distance;
    LanguageTag closest_supported;
  };

  Result Dfs(const LanguageTag& current) {
    auto it = distance_.find(current);
    auto it_closest_supported = closest_supported_tag_.find(current);
    if (it != distance_.end() &&
        it_closest_supported != closest_supported_tag_.end()) {
      return Result{.distance = it->second,
                    .closest_supported = it_closest_supported->second};
    }

    Result best_result = {.distance = std::numeric_limits<float>::max(),
                          .closest_supported = current};
    auto edges_it = edges_.find(current);
    if (edges_it == edges_.end()) {
      return best_result;
    }

    for (const LanguageTag& next_locale : edges_it->second) {
      Result result = Dfs(next_locale);
      if (result.distance + GetEdgeWeight(current, next_locale) <
          best_result.distance) {
        best_result.distance =
            result.distance + GetEdgeWeight(current, next_locale);
        best_result.closest_supported = result.closest_supported;
      }
    }

    if (best_result.distance < std::numeric_limits<float>::max()) {
      SetDistance(current, best_result.closest_supported, best_result.distance);
    }
    return best_result;
  }

  absl::flat_hash_map<LanguageTag, std::vector<LanguageTag>> edges_;
  absl::flat_hash_map<LanguageTag, LanguageTag> closest_supported_tag_;
  absl::flat_hash_map<LanguageTag, float> distance_;
};

}  // namespace

// static
LanguageTagMatcher LanguageTagMatcher::Create(
    base::span<const LanguageTag> supported_tags) {
  LanguageTagPreferenceGraph graph(supported_tags);
  return LanguageTagMatcher(std::move(graph).ComputeClosestSupportedTag());
}

bool LanguageTagMatcher::HasExactMatch(
    const LanguageTag& preferred_locale) const {
  auto it = closest_supported_tag_.find(preferred_locale);
  if (it == closest_supported_tag_.end()) {
    return false;
  }
  return it->second == preferred_locale;
}

std::optional<LanguageTag> LanguageTagMatcher::Match(
    const LanguageTag& preferred_locale) const {
  auto it = closest_supported_tag_.find(preferred_locale);
  if (it != closest_supported_tag_.end()) {
    return it->second;
  }
  for (const LanguageTag& fallback : GetFallbackLocales(preferred_locale)) {
    auto it_fallback = closest_supported_tag_.find(fallback);
    if (it_fallback != closest_supported_tag_.end()) {
      return it_fallback->second;
    }
  }
  return std::nullopt;
}

LanguageTagMatcher::LanguageTagMatcher(
    base::flat_map<LanguageTag, LanguageTag> closest_supported_tag)
    : closest_supported_tag_(std::move(closest_supported_tag)) {}

LanguageTagMatcher::LanguageTagMatcher(LanguageTagMatcher&& other) noexcept =
    default;

LanguageTagMatcher& LanguageTagMatcher::operator=(
    LanguageTagMatcher&& other) noexcept = default;

LanguageTagMatcher::~LanguageTagMatcher() = default;

LanguageTagMatcherWithDefault::LanguageTagMatcherWithDefault(
    LanguageTag default_tag,
    LanguageTagMatcher matcher)
    : default_tag_(std::move(default_tag)), matcher_(std::move(matcher)) {}

std::optional<LanguageTag> LanguageTagMatcherWithDefault::Match(
    const LanguageTag& preferred_tag) const {
  return matcher_.Match(preferred_tag);
}

bool LanguageTagMatcherWithDefault::HasExactMatch(
    const LanguageTag& preferred_tag) const {
  return matcher_.HasExactMatch(preferred_tag);
}

LanguageTag LanguageTagMatcherWithDefault::MatchOrDefault(
    const LanguageTag& preferred_tag) const {
  return matcher_.Match(preferred_tag).value_or(default_tag_);
}

// static
LanguageTagMatcherWithDefault LanguageTagMatcherWithDefault::Create(
    LanguageTag default_tag,
    base::span<const LanguageTag> supported_tags) {
  return LanguageTagMatcherWithDefault(
      std::move(default_tag), LanguageTagMatcher::Create(supported_tags));
}

}  // namespace base::i18n
""",
    crlf_ltm,
)

# 2D. Drop //third_party/rust/icu_capi/v2:lib from base/i18n/BUILD.gn & icubridge/BUILD.gn
edit_file(
    SRC / "base/i18n/BUILD.gn",
    [
        (
            '"//third_party/rust/icu_capi/v2:lib",',
            '"//third_party/icu",',
        )
    ],
)
edit_file(
    SRC / "base/i18n/icubridge/BUILD.gn",
    [
        (
            '  deps = [ "//third_party/rust/icu_capi/v2:lib" ]\n',
            "",
        )
    ],
)


# ==============================================================================
# TRACK 3: Windows PDB Resource Allowlist Repacking (resources.pak & locales/*.pak)
#          + Stub UsbIds (drops 226.9 KiB Brotli IDR_USB_IDS_DATA)
# ==============================================================================
print("=== Track 3: Windows PDB Resource Allowlist & IDR_USB_IDS_DATA Removal ===")

# 3A. Stub services/device/public/cpp/usb/usb_ids.cc without referencing IDR_USB_IDS_DATA
_, crlf_usb = read_raw_and_norm(SRC / "services/device/public/cpp/usb/usb_ids.cc")
atomic_write_norm(
    SRC / "services/device/public/cpp/usb/usb_ids.cc",
    """// Copyright 2012 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "services/device/public/cpp/usb/usb_ids.h"

namespace device {

// static
const char* UsbIds::GetVendorName(uint16_t vendor_id) {
  return nullptr;
}

// static
UsbIdNames UsbIds::GetVendorAndProductName(uint16_t vendor_id,
                                           uint16_t product_id) {
  return UsbIdNames{};
}

}  // namespace device
""",
    crlf_usb,
)

# 3B. build/electron_paks.gni: drop usb_ids_resources.pak under webview3_core & support extra_allowlist/extra_deps
edit_file(
    REPO / "build/electron_paks.gni",
    [
        (
            """    if (webview3_core) {
      # Only packages read by the embedder, Blink and the network stack.
      sources = [
        "$root_gen_dir/components/components_resources.pak",
        "$root_gen_dir/content/content_resources.pak",
        "$root_gen_dir/net/net_resources.pak",
        "$root_gen_dir/services/device/public/cpp/usb/usb_ids_resources.pak",
        "$root_gen_dir/third_party/blink/public/resources/blink_resources.pak",
        "$target_gen_dir/electron_resources.pak",
      ]
      deps = [
        "//components/resources",
        "//content:content_resources",
        "//electron:resources",
        "//net:net_resources",
        "//services/device/public/cpp/usb:usb_ids_resources",
        "//third_party/blink/public:resources",
      ]""",
            """    if (webview3_core) {
      # Only packages read by the embedder, Blink and the network stack.
      sources = [
        "$root_gen_dir/components/components_resources.pak",
        "$root_gen_dir/content/content_resources.pak",
        "$root_gen_dir/net/net_resources.pak",
        "$root_gen_dir/third_party/blink/public/resources/blink_resources.pak",
        "$target_gen_dir/electron_resources.pak",
      ]
      deps = [
        "//components/resources",
        "//content:content_resources",
        "//electron:resources",
        "//net:net_resources",
        "//third_party/blink/public:resources",
      ]""",
        ),
        (
            """  electron_extra_paks("${target_name}_extra") {
    forward_variables_from(invoker,
                           [
                             "copy_data_to_bundle",
                             "deps",
                             "output_dir",
                             "repack_whitelist",
                             "visibility",
                           ])
    if (defined(invoker.additional_extra_paks)) {
      additional_paks = invoker.additional_extra_paks
    }
  }""",
            """  electron_extra_paks("${target_name}_extra") {
    forward_variables_from(invoker,
                           [
                             "copy_data_to_bundle",
                             "deps",
                             "output_dir",
                             "repack_whitelist",
                             "visibility",
                           ])
    if (defined(invoker.extra_allowlist)) {
      repack_allowlist = invoker.extra_allowlist
    }
    if (defined(invoker.extra_deps)) {
      if (!defined(deps)) {
        deps = []
      }
      deps += invoker.extra_deps
    }
    if (defined(invoker.additional_extra_paks)) {
      additional_paks = invoker.additional_extra_paks
    }
  }""",
        ),
    ],
    dual_electron_rel="build/electron_paks.gni",
)

# 3C. electron/BUILD.gn: enable PDB-based electron_resource_allowlist on Windows webview3_core
edit_file(
    REPO / "BUILD.gn",
    [
        (
            """electron_use_resource_allowlist =
    enable_resource_allowlist_generation && (is_linux || is_mac)

if (electron_use_resource_allowlist) {
  # The list of grit resource IDs actually referenced by the link inputs of
  # the electron executable (the Electron Framework on macOS), extracted from
  # the ui::AllowlistedResource<id> markers that --allowlist-support plants at
  # every resource-macro use. Used to repack only reachable strings into the
  # locale .pak files.
  electron_resource_allowlist_file =
      "$target_gen_dir/electron_resource_allowlist.txt"

  # On macOS this target is defined with the framework below.
  if (!is_mac) {
    # TODO: on Windows this should extract from electron.exe.pdb instead of the
    # inputs pseudo-link (and the executable must then stop depending on
    # :packed_resources to avoid a dependency cycle).
    generate_resource_allowlist("electron_resource_allowlist") {
      deps = [ ":electron_resource_allowlist_inputs" ]
      inputs = [
        "$root_out_dir/libelectron_resource_allowlist_inputs$shlib_extension",
      ]
      output = electron_resource_allowlist_file
    }
  }
}

electron_paks("packed_resources") {
  if (is_mac) {
    output_dir = "$root_gen_dir/electron_repack"
    copy_data_to_bundle = true
  } else {
    output_dir = root_out_dir
  }
  if (electron_use_resource_allowlist) {
    # locale_deps rather than deps: only the locale repacks consume the
    # allowlist, so the other .pak repacks need not wait for it (it is
    # derived from the binary's link inputs, i.e. all native compilation).
    locale_allowlist = electron_resource_allowlist_file
    locale_deps = [ ":electron_resource_allowlist" ]
  }
}

if (electron_use_resource_allowlist) {""",
            """electron_use_resource_allowlist =
    enable_resource_allowlist_generation &&
    (is_linux || is_mac || (is_win && webview3_core))

if (electron_use_resource_allowlist) {
  # The list of grit resource IDs actually referenced by the link inputs of
  # the electron executable (the Electron Framework on macOS), extracted from
  # the ui::AllowlistedResource<id> markers that --allowlist-support plants at
  # every resource-macro use. Used to repack only reachable strings into the
  # locale .pak files (and resources.pak on WebView3 Windows).
  electron_resource_allowlist_file =
      "$target_gen_dir/electron_resource_allowlist.txt"

  if (is_win && webview3_core) {
    generate_resource_allowlist("electron_resource_allowlist") {
      deps = [ ":electron_app" ]
      inputs = [ "$root_out_dir/${electron_project_name}.exe.pdb" ]
      output = electron_resource_allowlist_file
    }
  } else if (!is_mac) {
    generate_resource_allowlist("electron_resource_allowlist") {
      deps = [ ":electron_resource_allowlist_inputs" ]
      inputs = [
        "$root_out_dir/libelectron_resource_allowlist_inputs$shlib_extension",
      ]
      output = electron_resource_allowlist_file
    }
  }
}

electron_paks("packed_resources") {
  if (is_mac) {
    output_dir = "$root_gen_dir/electron_repack"
    copy_data_to_bundle = true
  } else {
    output_dir = root_out_dir
  }
  if (electron_use_resource_allowlist) {
    locale_allowlist = electron_resource_allowlist_file
    locale_deps = [ ":electron_resource_allowlist" ]
    if (is_win && webview3_core) {
      extra_allowlist = electron_resource_allowlist_file
      extra_deps = [ ":electron_resource_allowlist" ]
    }
  }
}

if (electron_use_resource_allowlist && !(is_win && webview3_core)) {""",
        ),
        (
            "    deps = electron_app_link_deps + [ \":packed_resources\" ]",
            """    deps = electron_app_link_deps
    if (!(is_win && webview3_core && electron_use_resource_allowlist)) {
      deps += [ ":packed_resources" ]
    }""",
        ),
        (
            """  deps = data_deps
  if (electron_use_resource_allowlist) {
    build_deps = [ ":electron_resource_allowlist_check" ]
  }""",
            """  deps = data_deps
  if (is_win && webview3_core && electron_use_resource_allowlist) {
    build_deps = [ ":packed_resources" ]
  } else if (electron_use_resource_allowlist) {
    build_deps = [ ":electron_resource_allowlist_check" ]
  }""",
        ),
        (
            """group("electron") {
  public_deps = [ ":electron_app" ]""",
            """group("electron") {
  public_deps = [ ":electron_app" ]
  if (is_win && webview3_core && electron_use_resource_allowlist) {
    public_deps += [ ":packed_resources" ]
  }""",
        ),
    ],
    dual_electron_rel="BUILD.gn",
)


# ==============================================================================
# TRACK 4: Duplicate Skia Rust JPEG Codec, Blink Font IFT, Skia AVX-512,
#          Zstd Slow Block Compressors, IDN Spoof Tries (+ icudtl.dat trim)
# ==============================================================================
print("=== Track 4: Skia Rust JPEG, Blink IFT, Skia AVX-512, Zstd, IDN Spoof ===")

# 4A. Skia Rust JPEG removal + Skia AVX-512 suppression (keeping libjpeg_turbo + AVX2!)
edit_file(
    SRC / "skia/BUILD.gn",
    [
        # Force Skia-local AVX512 off without touching dav1d/libvpx global allow_avx512!
        (
            'import("//build/config/avx512.gni")',
            'import("//build/config/avx512.gni")\nallow_avx512 = false',
        ),
        (
            '    ":rust_jpeg_ffi",\n',
            "",
        ),
        (
            '    ":rust_jpeg_ffi_cpp",\n',
            "",
        ),
        (
            """config("skcms_library_config") {
  cflags = []""",
            """config("skcms_library_config") {
  cflags = []
  if (!allow_avx512) {
    defines = [ "SKCMS_DISABLE_SKX=1" ]
  }""",
        ),
        (
            """  skia_source_set("skcms_TransformSkx") {
    sources = skcms_TransformSkx
    configs += [
      ":skcms_library_config",
      ":skia_avx512_flags",
    ]
    visibility = [ ":skcms" ]
  }""",
            """  skia_source_set("skcms_TransformSkx") {
    if (allow_avx512) {
      sources = skcms_TransformSkx
      configs += [
        ":skcms_library_config",
        ":skia_avx512_flags",
      ]
    } else {
      sources = []
    }
    visibility = [ ":skcms" ]
  }""",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/platform/image-decoders/BUILD.gn",
    [
        (
            """    "jpeg/jpeg_rust_image_decoder.cc",
    "jpeg/jpeg_rust_image_decoder.h",\n""",
            "",
        )
    ],
)

_, crlf_jdf = read_raw_and_norm(
    SRC / "third_party/blink/renderer/platform/image-decoders/jpeg/jpeg_decoder_factory.cc"
)
atomic_write_norm(
    SRC / "third_party/blink/renderer/platform/image-decoders/jpeg/jpeg_decoder_factory.cc",
    """// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "third_party/blink/renderer/platform/image-decoders/jpeg/jpeg_decoder_factory.h"

#include "third_party/blink/renderer/platform/image-decoders/jpeg/jpeg_image_decoder.h"

namespace blink {

std::unique_ptr<ImageDecoder> CreateJpegImageDecoder(
    ImageDecoder::AlphaOption alpha_option,
    ColorBehavior color_behavior,
    cc::AuxImage aux_image,
    wtf_size_t max_decoded_bytes,
    const gfx::Size& desired_size) {
  return std::make_unique<JPEGImageDecoder>(
      alpha_option, color_behavior, aux_image, max_decoded_bytes, desired_size);
}

}  // namespace blink
""",
    crlf_jdf,
)

edit_file(
    SRC / "ui/gfx/codec/jpeg_codec.cc",
    [
        (
            """#include "skia/rusty_jpeg_feature.h"
#include "third_party/skia/experimental/rust_jpeg/decoder/SkJpegRustDecoder.h"
#include "third_party/skia/experimental/rust_jpeg/encoder/SkJpegRustEncoder.h"
""",
            "",
        ),
        (
            """  if (skia::IsRustyJpegEnabled() && RustEncoderSupportsOptions(options)) {
    if (!SkJpegRustEncoder::Encode(&dst, input, options)) {
      return std::nullopt;
    }
  } else if (!SkJpegEncoder::Encode(&dst, input, options)) {
    return std::nullopt;
  }""",
            """  (void)&RustEncoderSupportsOptions;
  if (!SkJpegEncoder::Encode(&dst, input, options)) {
    return std::nullopt;
  }""",
        ),
        (
            """  if (skia::IsRustyJpegEnabled()) {
    output.codec = SkJpegRustDecoder::Decode(std::move(stream), &result);
  } else {
    output.codec = SkJpegDecoder::Decode(std::move(stream), &result);
  }""",
            "  output.codec = SkJpegDecoder::Decode(std::move(stream), &result);",
        ),
    ],
)

# 4B. Experimental Blink Incremental Font Transfer (IFT) Rust crate removal
p_bgn_norm, p_bgn_crlf = read_raw_and_norm(SRC / "third_party/blink/renderer/platform/BUILD.gn")
p_bgn_norm = p_bgn_norm.replace('    "fonts:ift_patcher_bindings",\n', "")
atomic_write_norm(SRC / "third_party/blink/renderer/platform/BUILD.gn", p_bgn_norm, p_bgn_crlf)

edit_file(
    SRC / "third_party/blink/renderer/platform/fonts/ift/ift_patcher.h",
    [
        (
            '#include "third_party/blink/renderer/platform/fonts/ift_patcher_rs.h"\n',
            "",
        ),
        (
            """  explicit IftSubsetDefinition(ift_patcher_rs::IftSubsetDefinition subset);

  // TODO(https://crbug.com/545486505): Export the autogenerated
  // IftSubsetDefinition instead of wrapping in a C++ class. Blocked on
  // PLATFORM_EXPORT support for crubit generated types.
  ift_patcher_rs::IftSubsetDefinition subset_;""",
            "  uint8_t unused_ = 0;",
        ),
        (
            """ private:
  explicit IftPatcher(ift_patcher_rs::IftPatcher patcher);

  ift_patcher_rs::IftPatcher patcher_;""",
            """ private:
  IftPatcher() = default;""",
        ),
    ],
)

_, crlf_ift = read_raw_and_norm(SRC / "third_party/blink/renderer/platform/fonts/ift/ift_patcher.cc")
atomic_write_norm(
    SRC / "third_party/blink/renderer/platform/fonts/ift/ift_patcher.cc",
    """// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "third_party/blink/renderer/platform/fonts/ift/ift_patcher.h"

namespace blink {

IftSubsetDefinition::IftSubsetDefinition() = default;
IftSubsetDefinition::~IftSubsetDefinition() = default;
IftSubsetDefinition::IftSubsetDefinition(IftSubsetDefinition&&) = default;
IftSubsetDefinition& IftSubsetDefinition::operator=(IftSubsetDefinition&&) = default;
IftSubsetDefinition::IftSubsetDefinition(const IftSubsetDefinition&) = default;
IftSubsetDefinition& IftSubsetDefinition::operator=(const IftSubsetDefinition&) = default;

bool IftSubsetDefinition::AddCodepoint(uint32_t) { return false; }
bool IftSubsetDefinition::AddFeatureTag(uint32_t) { return false; }
bool IftSubsetDefinition::AddDesignSpace(uint32_t, double, double) { return false; }
void IftSubsetDefinition::Union(const IftSubsetDefinition&) {}
void IftSubsetDefinition::Clear() {}

IftPatcher::~IftPatcher() = default;
IftPatcher::IftPatcher(IftPatcher&&) = default;
IftPatcher& IftPatcher::operator=(IftPatcher&&) = default;

std::unique_ptr<IftPatcher> IftPatcher::Clone() const { return nullptr; }
std::unique_ptr<IftPatcher> IftPatcher::Create(base::span<const uint8_t>) { return nullptr; }
base::span<const uint8_t> IftPatcher::GetFontData() const { return {}; }
bool IftPatcher::RenderedFontRequiresPatches(const IftSubsetDefinition&) const { return false; }
bool IftPatcher::HasUnrenderedChanges() const { return false; }
void IftPatcher::MarkFontDataRendered() {}
void IftPatcher::BeginExtension() {}
base::expected<Vector<String>, IftPatcher::RequestError> IftPatcher::RequestPatches(
    const IftSubsetDefinition&) {
  return Vector<String>();
}
void IftPatcher::AddPatchData(const String&, base::span<const uint8_t>) {}
IftPatcher::ApplyStatus IftPatcher::ApplyPatches(const IftSubsetDefinition&) {
  return ApplyStatus::kInvalidFont;
}
bool IftPatcher::HasPendingPatchRequests() const { return false; }
void IftPatcher::SetPatchLimitsForTesting(uint32_t, uint32_t) {}

}  // namespace blink
""",
    crlf_ift,
)

# 4C. Zstd fastest compressor only + /Os on zstd:compress (zstd:decompress stays /O3!)
edit_file(
    SRC / "third_party/zstd/BUILD.gn",
    [
        (
            "zstd_fastest_compressor_only = is_android",
            "zstd_fastest_compressor_only = true",
        ),
        (
            """  configs += [ ":zstd_hide_symbols" ]
  configs += [ ":zstd_internal_config" ]
  configs += [ ":zstd_suppress_warnings_compress" ]""",
            """  configs += [ ":zstd_hide_symbols" ]
  configs += [
    "//build/config/compiler:no_chromium_code",
    "//build/config/compiler:optimize_size_win",
  ]
  configs += [ ":zstd_suppress_warnings_compress" ]""",
        ),
    ],
)

# 4D. IDN Spoof Checker tries & confusables removal (URL omnibox lookalike tries unused in WebView3)
edit_file(
    SRC / "components/url_formatter/BUILD.gn",
    [
        (
            """source_set("idn_spoof_checker_impl") {
  visibility = [ ":*" ]
  public = []
  sources = [ "spoof_checks/idn_spoof_checker.cc" ]
  deps = [
    ":idn_spoof_checker_headers",
    ":skeleton_generator",
    "//base",
    "//base:i18n",
    "//components/url_formatter/spoof_checks/common_words:common",
    "//components/url_formatter/spoof_checks/common_words:common_words_dafsa",
    "//components/url_formatter/spoof_checks/top_domains:common",
    "//components/url_formatter/spoof_checks/top_domains:generate_top_domains_trie",
    "//net",
    "//net:preload_decoder",
    "//third_party/icu",
    "//url",
  ]
}""",
            """source_set("idn_spoof_checker_impl") {
  visibility = [ ":*" ]
  public = []
  sources = [ "spoof_checks/idn_spoof_checker.cc" ]
  deps = [
    ":idn_spoof_checker_headers",
    ":skeleton_generator",
    "//base",
    "//third_party/icu",
    "//url",
  ]
}""",
        )
    ],
)

_, crlf_isc = read_raw_and_norm(SRC / "components/url_formatter/spoof_checks/idn_spoof_checker.cc")
atomic_write_norm(
    SRC / "components/url_formatter/spoof_checks/idn_spoof_checker.cc",
    """// Copyright 2017 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "components/url_formatter/spoof_checks/idn_spoof_checker.h"

#include "components/url_formatter/spoof_checks/skeleton_generator.h"

namespace url_formatter {

IDNSpoofChecker::HuffmanTrieParams::~HuffmanTrieParams() = default;

IDNSpoofChecker::WholeScriptConfusable::WholeScriptConfusable(
    std::unique_ptr<icu::UnicodeSet> arg_all_letters,
    std::unique_ptr<icu::UnicodeSet> arg_latin_lookalike_letters,
    const std::vector<std::string>& allowed_tlds)
    : all_letters(std::move(arg_all_letters)),
      latin_lookalike_letters(std::move(arg_latin_lookalike_letters)),
      allowed_tlds(allowed_tlds) {}

IDNSpoofChecker::WholeScriptConfusable::~WholeScriptConfusable() = default;

IDNSpoofChecker::IDNSpoofChecker() : checker_(nullptr) {}
IDNSpoofChecker::~IDNSpoofChecker() = default;

IDNSpoofCheckerResult IDNSpoofChecker::SafeToDisplayAsUnicode(
    std::u16string_view label,
    std::string_view top_level_domain,
    std::u16string_view top_level_domain_unicode) {
  return IDNSpoofCheckerResult::kSafe;
}

TopDomainEntry IDNSpoofChecker::GetSimilarTopDomain(
    std::u16string_view hostname) {
  return TopDomainEntry{};
}

bool IDNSpoofChecker::IsTopDomain(const GURL& url) {
  return false;
}

bool IDNSpoofChecker::IsDomainAndRegistryATopDomain(
    const std::string& domain_and_registry) {
  return false;
}

Skeletons IDNSpoofChecker::GetSkeletons(std::u16string_view hostname) const {
  return Skeletons{};
}

TopDomainEntry IDNSpoofChecker::LookupSkeletonInTopDomains(
    const std::string& skeleton,
    SkeletonType skeleton_type) {
  return TopDomainEntry{};
}

std::u16string IDNSpoofChecker::MaybeRemoveDiacritics(
    const std::u16string& hostname) {
  return hostname;
}

// static
void IDNSpoofChecker::SetTrieParamsForTesting(
    const HuffmanTrieParams& trie_params) {}

// static
void IDNSpoofChecker::RestoreTrieParamsForTesting() {}

}  // namespace url_formatter
""",
    crlf_isc,
)

# 4E. Trim dead confusables.cfu + translit/*.res + rbnf/*.res from icudtl.dat
raw_icu = (REPO / "dist/webview3/cut2/icudtl.dat.v010.bak").read_bytes()
hdr_sz = struct.unpack_from("<H", raw_icu, 0)[0]
count = struct.unpack_from("<I", raw_icu, hdr_sz)[0]
icu_entries = []
for i in range(count):
    n_off, d_off = struct.unpack_from("<II", raw_icu, hdr_sz + 4 + i * 8)
    end = raw_icu.index(b"\x00", hdr_sz + n_off)
    icu_entries.append((raw_icu[hdr_sz + n_off : end].decode("ascii"), d_off))

KEEP_SUPPLEMENTAL_STEMS = {
    "root", "pool", "res_index", "supplementalData", "supplementalGrades",
    "metadata", "langInfo", "pluralRanges", "units",
    "plurals", "ordinals", "numberingSystems", "keyTypeData", "keyInfo",
    "genderList", "dayPeriods", "grammaticalFeatures", "likelySubtags",
    "metaZones", "timezoneTypes", "windowsZones", "zoneinfo64",
    "currencyNumericCodes", "languageInfo", "icustd", "icuver", "uts46",
    "rfc3491", "rfc3530cs", "rfc3530csci", "rfc3530mixp", "rfc3722",
    "rfc3920node", "rfc3920res", "rfc4011", "rfc4013", "rfc4505", "rfc4518", "rfc4518ci",
}

def keep_icu_v030(name: str) -> bool:
    rel = name.split("/", 1)[1]
    ext = rel.rsplit(".", 1)[-1] if "." in rel else ""
    base = rel.split("/")[-1].rsplit(".", 1)[0]
    tree = rel.split("/")[0] if "/" in rel else ""
    if ext == "cfu" or tree in ("translit", "rbnf"):
        return False
    if ext in ("nrm", "icu", "spp"):
        return True
    if tree == "brkitr":
        if ext == "dict":
            return base == "cjdict"
        if ext == "brk":
            return True
        if base in ("ja", "jaml", "ko"):
            return True
        return base in KEEP_SUPPLEMENTAL_STEMS or base == "en" or base.startswith("en_") or base == "zh" or base.startswith("zh_")
    if ext == "cnv":
        low = base.lower()
        if any(k in low for k in ("ebcdic", "ibm-", "iscii", "lmb", "hz-", "x11-", "imap-", "gsm", "cesu", "bocu", "scsu")):
            return False
        return True
    if ext == "res":
        if base in KEEP_SUPPLEMENTAL_STEMS:
            return True
        if base == "en" or base.startswith("en_") or base == "zh" or base.startswith("zh_"):
            return True
        return False
    return True

kept_icu = []
for i, (name, off) in enumerate(icu_entries):
    next_off = icu_entries[i + 1][1] if i + 1 < len(icu_entries) else (len(raw_icu) - hdr_sz)
    blob = raw_icu[hdr_sz + off : hdr_sz + next_off]
    if keep_icu_v030(name):
        kept_icu.append((name, blob))

names_buf = bytearray()
name_rel_offs = []
for name, _ in kept_icu:
    name_rel_offs.append(len(names_buf))
    names_buf.extend(name.encode("ascii") + b"\x00")
toc_entries_len = 4 + 8 * len(kept_icu)
data_start_rel = (toc_entries_len + len(names_buf) + 15) & ~15
pad_after_names = data_start_rel - (toc_entries_len + len(names_buf))
data_buf = bytearray()
data_rel_offs = []
for name, blob in kept_icu:
    if len(data_buf) % 16 != 0:
        data_buf.extend(b"\x00" * (16 - (len(data_buf) % 16)))
    data_rel_offs.append(data_start_rel + len(data_buf))
    data_buf.extend(blob)
toc_buf = bytearray(struct.pack("<I", len(kept_icu)))
for no, do in zip(name_rel_offs, data_rel_offs):
    toc_buf.extend(struct.pack("<II", toc_entries_len + no, do))
toc_buf.extend(names_buf)
toc_buf.extend(b"\x00" * pad_after_names)
slim_icu = raw_icu[:hdr_sz] + bytes(toc_buf) + bytes(data_buf)
for dst in (SRC / "third_party/icu/common/icudtl.dat", OUT / "icudtl.dat"):
    tmp = dst.with_name("icudtl.dat.wv3tmp")
    tmp.write_bytes(slim_icu)
    os.replace(tmp, dst)
print(f"  icudtl.dat v0.3.0: {len(slim_icu):,d} B ({len(slim_icu)/1048576:.2f} MiB, {len(kept_icu)}/{len(icu_entries)} entries)")


# ==============================================================================
# TRACK 5: Node Dead Embedded JS + Dead WASI/SEA/Report Subsystems + libnode /Os
# ==============================================================================
print("=== Track 5: Node Dead Embedded JS & WASI/SEA/Report Removal + libnode /Os ===")

# 5A. Create src/node_webview3_stubs.cc with lightweight no-op bindings for sea/report/wasi
atomic_write_norm(
    SRC / "third_party/electron_node/src/node_webview3_stubs.cc",
    """#include "env-inl.h"
#include "node.h"
#include "node_binding.h"
#include "node_external_reference.h"
#include "node_internals.h"
#include "node_report.h"
#include "node_sea.h"

namespace node {

NODE_EXTERN std::string TriggerNodeReport(v8::Isolate*,
                                          std::string_view,
                                          std::string_view,
                                          std::string_view,
                                          v8::Local<v8::Value>) {
  return std::string();
}

NODE_EXTERN std::string TriggerNodeReport(Environment*,
                                          std::string_view,
                                          std::string_view,
                                          std::string_view,
                                          v8::Local<v8::Value>) {
  return std::string();
}

NODE_EXTERN void GetNodeReport(v8::Isolate*,
                               std::string_view,
                               std::string_view,
                               v8::Local<v8::Value>,
                               std::ostream&) {}

NODE_EXTERN void GetNodeReport(Environment*,
                               std::string_view,
                               std::string_view,
                               v8::Local<v8::Value>,
                               std::ostream&) {}

namespace report {
void WriteReport(const v8::FunctionCallbackInfo<v8::Value>& info) {
  info.GetReturnValue().SetEmptyString();
}
void GetReport(const v8::FunctionCallbackInfo<v8::Value>& info) {
  info.GetReturnValue().SetEmptyString();
}
static void InitializeReportStub(v8::Local<v8::Object> target,
                                 v8::Local<v8::Value>,
                                 v8::Local<v8::Context> context,
                                 void*) {
  SetMethod(context, target, "writeReport", WriteReport);
  SetMethod(context, target, "getReport", GetReport);
}
static void RegisterReportExtRefs(ExternalReferenceRegistry* registry) {
  registry->Register(WriteReport);
  registry->Register(GetReport);
}
}  // namespace report

namespace sea {
bool SeaResource::use_snapshot() const { return false; }
bool SeaResource::use_code_cache() const { return false; }
bool IsSingleExecutable() { return false; }
std::string_view FindSingleExecutableBlob() { return {}; }
const SeaResource& FindSingleExecutableResource() {
  static const SeaResource kEmpty{};
  return kEmpty;
}
std::tuple<int, char**> FixupArgsForSEA(int argc,
                                        char** argv,
                                        std::vector<std::string>*) {
  return {argc, argv};
}
ExitCode WriteSingleExecutableBlob(const std::string&,
                                   const std::vector<std::string>&,
                                   const std::vector<std::string>&) {
  return ExitCode::kGenericUserError;
}
bool MaybeLoadSingleExecutableApplication(Environment*) { return false; }
ExitCode BuildSingleExecutable(const std::string&,
                               const std::vector<std::string>&,
                               const std::vector<std::string>&) {
  return ExitCode::kGenericUserError;
}

static void ReturnFalse(const v8::FunctionCallbackInfo<v8::Value>& args) {
  args.GetReturnValue().Set(false);
}
static void ReturnUndef(const v8::FunctionCallbackInfo<v8::Value>&) {}
static void InitializeSeaStub(v8::Local<v8::Object> target,
                              v8::Local<v8::Value>,
                              v8::Local<v8::Context> context,
                              void*) {
  SetMethod(context, target, "isSea", ReturnFalse);
  SetMethod(context, target, "isVfsEnabled", ReturnFalse);
  SetMethod(context, target, "isVfsArchiveEnabled", ReturnFalse);
  SetMethod(context, target, "isExperimentalSeaWarningNeeded", ReturnFalse);
  SetMethod(context, target, "getAsset", ReturnUndef);
  SetMethod(context, target, "getAssetKeys", ReturnUndef);
}
static void RegisterSeaExtRefs(ExternalReferenceRegistry* registry) {
  registry->Register(ReturnFalse);
  registry->Register(ReturnUndef);
}
}  // namespace sea

namespace wasi_stub {
static void InitializeWasiStub(v8::Local<v8::Object>,
                               v8::Local<v8::Value>,
                               v8::Local<v8::Context>,
                               void*) {}
}  // namespace wasi_stub

}  // namespace node

#define WV3_INTERNAL_BINDING_STUB(modname, regfunc)                            \\
  void _register_##modname() {                                                 \\
    static node::node_module mod = {                                           \\
        NODE_MODULE_VERSION,                                                   \\
        NM_F_INTERNAL,                                                         \\
        nullptr,                                                               \\
        __FILE__,                                                              \\
        nullptr,                                                               \\
        (node::addon_context_register_func)(regfunc),                          \\
        NODE_STRINGIFY(modname),                                               \\
        nullptr,                                                               \\
        nullptr};                                                              \\
    node_module_register(&mod);                                                \\
  }

WV3_INTERNAL_BINDING_STUB(report, node::report::InitializeReportStub)
NODE_BINDING_EXTERNAL_REFERENCE(report, node::report::RegisterReportExtRefs)
WV3_INTERNAL_BINDING_STUB(sea, node::sea::InitializeSeaStub)
NODE_BINDING_EXTERNAL_REFERENCE(sea, node::sea::RegisterSeaExtRefs)
WV3_INTERNAL_BINDING_STUB(wasi, node::wasi_stub::InitializeWasiStub)
""",
    crlf=True,
)

edit_file(
    SRC / "third_party/electron_node/src/node_metadata.cc",
    [
        (
            '#include "uvwasi.h"',
            '#ifndef NODE_WEBVIEW3_RUNTIME\n#include "uvwasi.h"\n#endif',
        ),
        (
            "  uvwasi = UVWASI_VERSION_STRING;",
            '#ifdef NODE_WEBVIEW3_RUNTIME\n  uvwasi = "0.0.0";\n#else\n  uvwasi = UVWASI_VERSION_STRING;\n#endif',
        ),
    ],
)

edit_file(
    SRC / "third_party/electron_node/unofficial.gni",
    [
        (
            '      defines += [ "NODE_WEBVIEW3_RUNTIME" ]',
            '      defines += [\n        "NODE_WEBVIEW3_RUNTIME",\n        "DISABLE_SINGLE_EXECUTABLE_APPLICATION",\n      ]',
        ),
        (
            """    sources = [
      # GetEmbeddedSnapshotData() is NOT defined here -- every libnode consumer
      # links exactly one provider of it (":node_snapshot" or
      # ":node_snapshot_stub"), so the symbol is never duplicated (which Windows
      # lld-link cannot resolve via weak override).
      "$root_gen_dir/electron_natives.cc",
      "$target_gen_dir/node_javascript.cc",
    ] + gypi_values.node_sources""",
            """    sources = [
      # GetEmbeddedSnapshotData() is NOT defined here -- every libnode consumer
      # links exactly one provider of it (":node_snapshot" or
      # ":node_snapshot_stub"), so the symbol is never duplicated (which Windows
      # lld-link cannot resolve via weak override).
      "$root_gen_dir/electron_natives.cc",
      "$target_gen_dir/node_javascript.cc",
    ] + gypi_values.node_sources

    if (is_win && webview3_core) {
      deps -= [
        "deps/postject",
        "deps/uvwasi",
      ]
      sources -= [
        "src/node_report.cc",
        "src/node_report_module.cc",
        "src/node_report_utils.cc",
        "src/node_sea.cc",
        "src/node_sea_bin.cc",
        "src/node_wasi.cc",
        "src/node_wasi.h",
      ]
      sources += [ "src/node_webview3_stubs.cc" ]
      if (!is_debug) {
        if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
          configs -= [ "//build/config/compiler:default_optimization" ]
        }
        configs += [ "//build/config/compiler:optimize_size_win" ]
      }
    }""",
        ),
        (
            """                                           "lib/internal/test/*",
                                           "lib/internal/test_runner/*",
                                           "lib/internal/v8_prof_polyfill.js",
                                         ])""",
            """                                           "lib/internal/test/*",
                                           "lib/internal/test_runner/*",
                                           "lib/internal/v8_prof_polyfill.js",
                                           "lib/dtls.js",
                                           "lib/quic.js",
                                           "lib/wasi.js",
                                           "lib/sea.js",
                                           "lib/internal/quic/*",
                                           "lib/internal/dtls/*",
                                           "lib/internal/watch_mode/*",
                                           "lib/internal/main/watch_mode.js",
                                           "lib/internal/main/print_help.js",
                                           "lib/internal/main/check_syntax.js",
                                         ])""",
        ),
    ],
)


# ==============================================================================
# TRACK 6 & 7: Selective optimize_size_win (/Os + /clang:-Os) on Cold Targets
#              (ffmpeg.dll C code + ~4,750 cold browser/IPC/WebIDL/UI/storage objs)
# ==============================================================================
print("=== Track 6 & 7: Selective optimize_size_win (/Os) Across Cold Targets ===")

COLD_OPT_SNIPPET = """
  if (is_win && !is_debug) {
    if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
      configs -= [ "//build/config/compiler:default_optimization" ]
    }
    if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
      configs -= [ "//build/config/compiler:optimize_max" ]
    }
    configs += [ "//build/config/compiler:optimize_size_win" ]
  }"""

# 6A. third_party/ffmpeg/BUILD.gn (ffmpeg_internal -> optimize_size_win, NASM SIMD preserved!)
edit_file(
    SRC / "third_party/ffmpeg/BUILD.gn",
    [
        (
            """  configs -= [ "//build/config/compiler:default_optimization" ]
  configs += [ "//build/config/compiler:optimize_max" ]""",
            """  configs -= [ "//build/config/compiler:default_optimization" ]
  if (is_win) {
    configs += [ "//build/config/compiler:optimize_size_win" ]
  } else {
    configs += [ "//build/config/compiler:optimize_max" ]
  }""",
        )
    ],
)

# 6B. third_party/brotli/BUILD.gn (:enc only -> optimize_size_win; :dec stays optimize_max!)
edit_file(
    SRC / "third_party/brotli/BUILD.gn",
    [
        (
            """  # Since we never debug brotli, freeze the optimizations to -O2.
  configs -= [ "//build/config/compiler:default_optimization" ]
  configs += [ "//build/config/compiler:optimize_max" ]
}

if (current_toolchain == host_toolchain) {""",
            """  # Cold encoder uses /Os on Windows; hot decoder (:dec) stays on optimize_max.
  configs -= [ "//build/config/compiler:default_optimization" ]
  if (is_win) {
    configs += [ "//build/config/compiler:optimize_size_win" ]
  } else {
    configs += [ "//build/config/compiler:optimize_max" ]
  }
}

if (current_toolchain == host_toolchain) {""",
        )
    ],
)

# 6C. third_party/inspector_protocol/BUILD.gn (:crdtp -> optimize_size_win)
edit_file(
    SRC / "third_party/inspector_protocol/BUILD.gn",
    [
        (
            """    configs -= [ "//build/config/compiler:default_optimization" ]
    configs += [ "//build/config/compiler:optimize_max" ]""",
            """    configs -= [ "//build/config/compiler:default_optimization" ]
    if (is_win) {
      configs += [ "//build/config/compiler:optimize_size_win" ]
    } else {
      configs += [ "//build/config/compiler:optimize_max" ]
    }""",
        )
    ],
)

# 6D. third_party/angle/BUILD.gn (:translator one-time GLSL->HLSL compiler -> optimize_size_win; D3D11 runtime stays /O2!)
edit_file(
    SRC / "third_party/angle/BUILD.gn",
    [
        (
            """angle_static_library("translator") {
  sources = angle_translator_sources""",
            """angle_static_library("translator") {
  if (is_win && !is_debug) {
    configs += [ "//build/config/compiler:optimize_size_win" ]
  }
  sources = angle_translator_sources""",
        )
    ],
)

# 6E. third_party/crashpad/crashpad/build/crashpad_buildconfig.gni (crashpad_static_library -> optimize_size_win)
edit_file(
    SRC / "third_party/crashpad/crashpad/build/crashpad_buildconfig.gni",
    [
        (
            """template("crashpad_static_library") {
  static_library(target_name) {""",
            """template("crashpad_static_library") {
  static_library(target_name) {
    if (is_win && !is_debug) {
      if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
        configs -= [ "//build/config/compiler:default_optimization" ]
      }
      configs += [ "//build/config/compiler:optimize_size_win" ]
    }""",
        )
    ],
)

# 6F. Blink generated V8 WebIDL marshaling glue (bindings/core/v8 & bindings/modules/v8)
#     + cold Blink modules in modules.gni (KEEPING canvas, webgl, csspaint, webaudio on /O2!)
edit_file(
    SRC / "third_party/blink/renderer/bindings/core/v8/BUILD.gn",
    [
        (
            """blink_core_sources("v8") {
  visibility = []""",
            """blink_core_sources("v8") {""" + COLD_OPT_SNIPPET + """
  visibility = []""",
        )
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/modules/modules.gni",
    [
        (
            """    # Take everything else not handled above from the invoker.
    forward_variables_from(invoker, "*", [ "deps" ])
  }""",
            """    # Take everything else not handled above from the invoker.
    forward_variables_from(invoker, "*", [ "deps" ])
    if (is_win && !is_debug && target_name != "canvas" &&
        target_name != "webgl" && target_name != "csspaint" &&
        target_name != "webaudio") {
      if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
        configs -= [ "//build/config/compiler:default_optimization" ]
      }
      if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
        configs -= [ "//build/config/compiler:optimize_max" ]
      }
      configs += [ "//build/config/compiler:optimize_size_win" ]
    }
  }""",
        )
    ],
)

# 6G. Inject COLD_OPT_SNIPPET right after target header line on 42 verified cold targets
COLD_TARGET_HEADERS: list[tuple[str, str]] = [
    ("content/browser/BUILD.gn", 'source_set("browser") {'),
    ("content/browser/indexed_db/BUILD.gn", 'source_set("indexed_db") {'),
    ("content/renderer/BUILD.gn", 'target(link_target_type, "renderer") {'),
    ("content/common/BUILD.gn", 'source_set("common") {'),
    ("content/child/BUILD.gn", 'target(link_target_type, "child") {'),
    ("content/utility/BUILD.gn", 'source_set("utility") {'),
    ("content/gpu/BUILD.gn", 'target(link_target_type, "gpu_sources") {'),
    ("third_party/blink/common/BUILD.gn", 'source_set("common") {'),
    ("third_party/blink/renderer/controller/BUILD.gn", 'component("controller") {'),
    ("ui/views/BUILD.gn", 'component("views") {'),
    ("ui/accessibility/BUILD.gn", 'component("ax_base") {'),
    ("ui/accessibility/BUILD.gn", 'component("accessibility_internal") {'),
    ("ui/accessibility/platform/BUILD.gn", 'component("platform") {'),
    ("ui/aura/BUILD.gn", 'component("aura") {'),
    ("ui/base/BUILD.gn", 'component("base") {'),
    ("ui/color/BUILD.gn", 'component("color") {'),
    ("ui/native_theme/BUILD.gn", 'component("native_theme") {'),
    ("ui/shell_dialogs/BUILD.gn", 'component("shell_dialogs") {'),
    ("ui/wm/BUILD.gn", 'component("wm") {'),
    ("services/network/BUILD.gn", 'component("network_service") {'),
    ("services/network/public/cpp/BUILD.gn", 'component("cpp") {'),
    ("services/tracing/public/cpp/BUILD.gn", 'target("component", "cpp") {'),
    ("services/device/BUILD.gn", 'source_set("lib") {'),
    ("services/device/usb/BUILD.gn", 'static_library("usb") {'),
    ("services/video_capture/BUILD.gn", 'source_set("lib") {'),
    ("services/media_session/BUILD.gn", 'source_set("lib") {'),
    ("services/cert_verifier/BUILD.gn", 'source_set("lib") {'),
    ("services/audio/BUILD.gn", 'source_set("audio") {'),
    ("components/services/storage/BUILD.gn", 'source_set("storage") {'),
    ("storage/browser/BUILD.gn", 'component("browser") {'),
    ("components/download/internal/common/BUILD.gn", 'source_set("internal") {'),
    ("components/permissions/BUILD.gn", 'source_set("permissions") {'),
    ("components/webcrypto/BUILD.gn", 'static_library("webcrypto") {'),
    ("components/content_settings/core/browser/BUILD.gn", 'static_library("browser") {'),
    ("components/content_settings/core/common/BUILD.gn", 'static_library("common") {'),
    ("components/prefs/BUILD.gn", 'component("prefs") {'),
    ("sql/BUILD.gn", 'component("sql") {'),
    ("media/mojo/services/BUILD.gn", 'component("services") {'),
    ("media/mojo/clients/BUILD.gn", 'source_set("clients") {'),
    ("media/mojo/common/BUILD.gn", 'source_set("common") {'),
    ("media/capture/BUILD.gn", 'component("capture_lib") {'),
    ("third_party/sqlite/BUILD.gn", 'component("chromium_sqlite3") {'),
    ("third_party/leveldatabase/BUILD.gn", 'component("leveldatabase") {'),
    ("third_party/libxml/BUILD.gn", 'static_library("libxml") {'),
    ("third_party/ots/BUILD.gn", 'static_library("ots") {'),
    ("third_party/re2/BUILD.gn", 'static_library("re2") {'),
]

for rel, hdr in COLD_TARGET_HEADERS:
    edit_file(
        SRC / rel,
        [(hdr, hdr + COLD_OPT_SNIPPET)],
    )

# Verify dual-sync integrity across all modified outer/inner electron/ files
ALL_DUAL_ELECTRON_FILES = [
    "build/args/webview3-release.gn",
    "build/electron_paks.gni",
    "build/zip.py",
    "BUILD.gn",
    "script/webview3/release.ps1",
    "shell/browser/ui/inspectable_web_contents.cc",
]
print("\n=== Dual-Tree Electron SHA-256 Verification ===")
for rel in ALL_DUAL_ELECTRON_FILES:
    h_out = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
    h_in = hashlib.sha256((INNER_E / rel).read_bytes()).hexdigest()
    assert h_out == h_in, f"MISMATCH on {rel}: {h_out} != {h_in}"
    print(f"  [OK] {rel:46s} sha256={h_out[:16]}...")

print(f"\nSuccessfully applied v0.3.0 deep cuts across {len(set(modified_files))} unique files!")
