const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('identity', () => ipcRenderer.invoke('wv3:identity'));
