const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('desk', {
  status: () => ipcRenderer.invoke('desk:status'),
  switchTo: (id) => ipcRenderer.send('desk:switch', id)
});
