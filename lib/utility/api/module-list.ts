// Utility side modules, please sort alphabetically.
export const utilityNodeModuleList: ElectronInternal.ModuleEntry[] = [
  { name: 'net', loader: () => require('./net') },
  { name: 'systemPreferences', loader: () => require('@electron/internal/browser/api/system-preferences') }
];

if (process._linkedBinding('electron_common_features').isPromptAPIEnabled()) {
  utilityNodeModuleList.unshift(
    { name: 'LanguageModelUtility', loader: () => require('./language-model-utility') },
    { name: 'localAIHandler', loader: () => require('./local-ai-handler') }
  );
}
