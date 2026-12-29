import os, pathlib, re

ROOT = pathlib.Path("dist/cr161/src")

def atomic_write(path: pathlib.Path, content: str):
    tmp = path.with_name(path.name + ".wv3tmp")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    os.replace(tmp, path)

def replace_exact(text: str, old: str, new: str, label: str) -> str:
    cnt = text.count(old)
    assert cnt == 1, f"[{label}] expected 1 occurrence, found {cnt}"
    return text.replace(old, new, 1)

# ---------------------------------------------------------------------------
# 1. Perfetto track_event_macros.h
# ---------------------------------------------------------------------------
p_perf = ROOT / "third_party/perfetto/include/perfetto/tracing/internal/track_event_macros.h"
perf_orig = p_perf.read_text(encoding="utf-8")
perf = perf_orig

# 1a. PERFETTO_INTERNAL_TRACK_EVENT_WITH_METHOD
old_with_method = """#define PERFETTO_INTERNAL_TRACK_EVENT_WITH_METHOD(method, category, ...)       \
  do {                                                                         \
    namespace tns = PERFETTO_TRACK_EVENT_NAMESPACE;                            \
    /* Compute the category index outside the lambda to work around a GCC 7 */ \
    /* bug. */                                                                 \
    /* This is more efficient as a non-static because it's passed into */      \
    /* `method` by reference, so the compiler needs to take the address. */    \
    /* Taking the address of a variable with static storage duration, held */  \
    /* in .rodata, is more expensive than the address of a local. */           \
    PERFETTO_INTERNAL_STATIC_FOR_MSVC constexpr size_t PERFETTO_UID(           \
        kCatIndex_ADD_TO_PERFETTO_DEFINE_CATEGORIES_IF_FAILS_) =               \
        PERFETTO_GET_CATEGORY_INDEX(category);                                 \
    if (::PERFETTO_TRACK_EVENT_NAMESPACE::internal::IsDynamicCategory(         \
            category)) {                                                       \
      tns::TrackEvent::CallIfEnabled(                                          \
          [&](uint32_t instances) PERFETTO_NO_THREAD_SAFETY_ANALYSIS {         \
            tns::TrackEvent::method(instances, category, ##__VA_ARGS__);       \
          });                                                                  \
    } else {                                                                   \
      tns::TrackEvent::CallIfCategoryEnabled(                                  \
          PERFETTO_UID(kCatIndex_ADD_TO_PERFETTO_DEFINE_CATEGORIES_IF_FAILS_), \
          [&](uint32_t instances) PERFETTO_NO_THREAD_SAFETY_ANALYSIS {         \
            tns::TrackEvent::method(                                           \
                instances,                                                     \
                PERFETTO_UID(                                                  \
                    kCatIndex_ADD_TO_PERFETTO_DEFINE_CATEGORIES_IF_FAILS_),    \
                ##__VA_ARGS__);                                                \
          });                                                                  \
    }                                                                          \
  } while (false)"""

new_with_method = """#define PERFETTO_INTERNAL_TRACK_EVENT_WITH_METHOD(method, category, ...)       \
  do {                                                                         \
    /* WebView3 cut2: compile-time DCE while preserving full type/use checks */\
    if (false) {                                                               \
      namespace tns = PERFETTO_TRACK_EVENT_NAMESPACE;                          \
      PERFETTO_INTERNAL_STATIC_FOR_MSVC constexpr size_t PERFETTO_UID(         \
          kCatIndex_ADD_TO_PERFETTO_DEFINE_CATEGORIES_IF_FAILS_) =             \
          PERFETTO_GET_CATEGORY_INDEX(category);                               \
      if (::PERFETTO_TRACK_EVENT_NAMESPACE::internal::IsDynamicCategory(       \
              category)) {                                                     \
        tns::TrackEvent::CallIfEnabled(                                        \
            [&](uint32_t instances) PERFETTO_NO_THREAD_SAFETY_ANALYSIS {       \
              tns::TrackEvent::method(instances, category, ##__VA_ARGS__);     \
            });                                                                \
      } else {                                                                 \
        tns::TrackEvent::CallIfCategoryEnabled(                                \
            PERFETTO_UID(                                                      \
                kCatIndex_ADD_TO_PERFETTO_DEFINE_CATEGORIES_IF_FAILS_),        \
            [&](uint32_t instances) PERFETTO_NO_THREAD_SAFETY_ANALYSIS {       \
              tns::TrackEvent::method(                                         \
                  instances,                                                   \
                  PERFETTO_UID(                                                \
                      kCatIndex_ADD_TO_PERFETTO_DEFINE_CATEGORIES_IF_FAILS_),  \
                  ##__VA_ARGS__);                                              \
            });                                                                \
      }                                                                        \
    }                                                                          \
  } while (false)"""
perf = replace_exact(perf, old_with_method, new_with_method, "PERFETTO_INTERNAL_TRACK_EVENT_WITH_METHOD")

# 1b. PERFETTO_INTERNAL_CATEGORY_ENABLED (#if branch)
old_cat_if = """#define PERFETTO_INTERNAL_CATEGORY_ENABLED(category)                           \
  (::PERFETTO_TRACK_EVENT_NAMESPACE::internal::IsDynamicCategory(category)     \
       ? PERFETTO_TRACK_EVENT_NAMESPACE::TrackEvent::IsDynamicCategoryEnabled( \
             ::perfetto::DynamicCategory(category))                            \
       : PERFETTO_TRACK_EVENT_NAMESPACE::TrackEvent::IsCategoryEnabled(        \
             PERFETTO_GET_CATEGORY_INDEX(category)))"""

new_cat_if = """#define PERFETTO_INTERNAL_CATEGORY_ENABLED(category)                           \
  (false &&                                                                    \
   (::PERFETTO_TRACK_EVENT_NAMESPACE::internal::IsDynamicCategory(category)    \
        ? PERFETTO_TRACK_EVENT_NAMESPACE::TrackEvent::                         \
              IsDynamicCategoryEnabled(::perfetto::DynamicCategory(category))  \
        : PERFETTO_TRACK_EVENT_NAMESPACE::TrackEvent::IsCategoryEnabled(       \
              PERFETTO_GET_CATEGORY_INDEX(category))))"""
perf = replace_exact(perf, old_cat_if, new_cat_if, "PERFETTO_INTERNAL_CATEGORY_ENABLED #if")

# 1c. PERFETTO_INTERNAL_CATEGORY_ENABLED (#else branch)
old_cat_else = """#define PERFETTO_INTERNAL_CATEGORY_ENABLED(category)                     \
  [&]() -> bool {                                                        \
    using PERFETTO_TRACK_EVENT_NAMESPACE::TrackEvent;                    \
    using ::PERFETTO_TRACK_EVENT_NAMESPACE::internal::IsDynamicCategory; \
    constexpr auto PERFETTO_UID(index) =                                 \
        PERFETTO_GET_CATEGORY_INDEX(category);                           \
    constexpr auto PERFETTO_UID(dynamic) = IsDynamicCategory(category);  \
    return PERFETTO_UID(dynamic)                                         \
               ? TrackEvent::IsDynamicCategoryEnabled(                   \
                     ::perfetto::DynamicCategory(category))              \
               : TrackEvent::IsCategoryEnabled(PERFETTO_UID(index));     \
  }()"""

# Use exact original text (with backslash at end of line 239)
old_cat_else = old_cat_else.replace("IsDynamicCategory; \n", "IsDynamicCategory; \\n")

new_cat_else = """#define PERFETTO_INTERNAL_CATEGORY_ENABLED(category)                     \
  (false &&                                                              \
   [&]() -> bool {                                                       \
     using PERFETTO_TRACK_EVENT_NAMESPACE::TrackEvent;                   \
