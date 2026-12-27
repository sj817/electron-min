// Copyright (c) 2014 GitHub, Inc.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include <set>
#include <string>

#include "base/files/file_path.h"
#include "electron/shell/browser/browser.h"
#include "electron/shell/common/gin_helper/dictionary.h"
#include "electron/shell/common/gin_helper/promise.h"
#include "electron/shell/common/node_includes.h"
#include "shell/common/javascript_environment.h"
#include "v8/include/v8.h"

namespace {

v8::Local<v8::Promise> GetCategories(v8::Isolate* isolate) {
  gin_helper::Promise<std::set<std::string>> promise(isolate);
  v8::Local<v8::Promise> handle = promise.GetHandle();
  if (!electron::Browser::Get()->is_ready()) {
    promise.RejectWithErrorMessage(
        "contentTracing cannot be used before app is ready");
    return handle;
  }
  promise.Resolve(std::set<std::string>());
  return handle;
}

v8::Local<v8::Promise> StartTracing(gin_helper::Arguments* args) {
  v8::Isolate* isolate = args->isolate();
  if (!electron::Browser::Get()->is_ready()) {
    gin_helper::Promise<void> promise(isolate);
    v8::Local<v8::Promise> handle = promise.GetHandle();
    promise.RejectWithErrorMessage(
        "contentTracing cannot be used before app is ready");
    return handle;
  }
  return gin_helper::Promise<void>::ResolvedPromise(isolate);
}

v8::Local<v8::Promise> StopRecording(v8::Isolate* isolate,
                                     const base::FilePath& result_file_path) {
  gin_helper::Promise<base::FilePath> promise(isolate);
  v8::Local<v8::Promise> handle = promise.GetHandle();
  if (!electron::Browser::Get()->is_ready()) {
    promise.RejectWithErrorMessage(
        "contentTracing cannot be used before app is ready");
    return handle;
  }
  promise.RejectWithErrorMessage("Tracing is disabled");
  return handle;
}

v8::Local<v8::Promise> GetTraceBufferUsage(v8::Isolate* isolate) {
  gin_helper::Promise<gin_helper::Dictionary> promise(isolate);
  v8::Local<v8::Promise> handle = promise.GetHandle();
  if (!electron::Browser::Get()->is_ready()) {
    promise.RejectWithErrorMessage(
        "contentTracing cannot be used before app is ready");
    return handle;
  }
  auto dict = gin_helper::Dictionary::CreateEmpty(isolate);
  dict.Set("percentage", 0.0f);
  dict.Set("value", 0);
  promise.Resolve(dict);
  return handle;
}

void Initialize(v8::Local<v8::Object> exports,
                v8::Local<v8::Value> unused,
                v8::Local<v8::Context> context,
                void* priv) {
  v8::Isolate* const isolate = electron::JavascriptEnvironment::GetIsolate();
  gin_helper::Dictionary dict{isolate, exports};
  dict.SetMethod<&GetCategories>("getCategories");
  dict.SetMethod<&StartTracing>("startRecording");
  dict.SetMethod<&StopRecording>("stopRecording");
  dict.SetMethod<&GetTraceBufferUsage>("getTraceBufferUsage");
}

}  // namespace

NODE_LINKED_BINDING_CONTEXT_AWARE(electron_browser_content_tracing, Initialize)
