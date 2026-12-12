const events = [];
const ctx = document.querySelector('canvas').getContext('2d');
ctx.fillStyle = '#217694';
ctx.fillRect(0, 0, 640, 360);
let ticks = 0;
setInterval(() => {
  ticks++;
}, 50);
for (const type of ['freeze', 'resume']) {
  document.addEventListener(type, () => events.push({ type, ticks }));
}
window.check = async () => {
  const id = await window.identity();
  const previous = localStorage.getItem('owner');
  if (previous && previous !== id) throw new Error('Storage crossed sessions');
  localStorage.setItem('owner', id);
  return {
    id,
    previous,
    ticks,
    events,
    hidden: document.hidden,
    isolated: typeof require === 'undefined' && typeof process === 'undefined',
    pixel: [...ctx.getImageData(0, 0, 1, 1).data]
  };
};
