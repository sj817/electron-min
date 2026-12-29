let binding: any;
try {
  binding = process._linkedBinding('electron_browser_msix_updater');
} catch {
  binding = {
    updateMsix: () => Promise.reject(new Error('MSIX updater disabled in electron-min')),
    registerPackage: () => Promise.reject(new Error('MSIX updater disabled in electron-min')),
    registerRestartOnUpdate: () => {},
    getPackageInfo: () => null
  };
}
const { updateMsix, registerPackage, registerRestartOnUpdate, getPackageInfo } = binding;

export { updateMsix, registerPackage, registerRestartOnUpdate, getPackageInfo };
