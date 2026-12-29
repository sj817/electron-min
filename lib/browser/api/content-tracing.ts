const contentTracing = process._linkedBinding('electron_common_features').isContentTracingEnabled()
  ? process._linkedBinding('electron_browser_content_tracing')
  : {
      getCategories: async () => [],
      startRecording: async () => '',
      stopRecording: async (resultFilePath?: string) => resultFilePath || '',
      getTraceBufferUsage: async () => ({ value: 0, percentage: 0 }),
      enableHeapProfiling: async () => {},
      disableHeapProfiling: async () => {},
      getHeapSnapshot: async () => ''
    };

export default contentTracing;
