let binding: any;
try {
  binding = process._linkedBinding('electron_browser_msix_updater');
} catch {
  binding = {
    updateMsix: () => Promise.reject(new Error('MSIX updater disabled in WebView3')),
    registerPackage: () => Promise.reject(new Error('MSIX updater disabled in WebView3')),
    registerRestartOnUpdate: () => {},
    getPackageInfo: () => null
  };
}
const { updateMsix, registerPackage, registerRestartOnUpdate, getPackageInfo } = binding;

export { updateMsix, registerPackage, registerRestartOnUpdate, getPackageInfo };
