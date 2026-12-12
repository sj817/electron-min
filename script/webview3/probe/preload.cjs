const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('ping', n => ipcRenderer.invoke('probe', n));
contextBridge.exposeInMainWorld('readRows', ids => ipcRenderer.invoke('read-table', ids));
contextBridge.exposeInMainWorld('versions', {
  chrome: process.versions.chrome, electron: process.versions.electron
});
