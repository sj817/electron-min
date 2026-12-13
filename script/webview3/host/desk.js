const el = (id) => document.getElementById(id);
const note = document.querySelector('textarea');
const state = el('state');
let resumes = 0;

async function refresh() {
  const data = await window.desk.status();
  el('pid').textContent = data.pid;
  el('processes').textContent = data.processes;
  el('memory').textContent = (data.privateKiB / 1024).toFixed(1) + ' MiB';
  return data;
}

note.value = localStorage.getItem('note') || '';
note.addEventListener('input', () => {
  try {
    localStorage.setItem('note', note.value);
    state.textContent = '已保存到本机';
  } catch {
    state.textContent = '保存失败，请复制笔记';
  }
});
document.addEventListener('resume', () => {
  el('count').textContent = ++resumes;
  state.textContent = '已从冻结状态恢复';
  refresh();
});
refresh().then(({ id, chrome, engine }) => {
  el('version').textContent = engine + ' · Chromium ' + chrome;
  for (const button of document.querySelectorAll('button')) {
    if (button.dataset.id === id) {
      button.setAttribute('aria-current', 'page');
      el('name').textContent = button.textContent.slice(3);
    } else {
      button.addEventListener('click', () => window.desk.switchTo(button.dataset.id));
    }
  }
  state.textContent = '本地存储';
});
setInterval(refresh, 2000);
