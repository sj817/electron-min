const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('wv3', { commit: () => ipcRenderer.sendSync('commit') });
