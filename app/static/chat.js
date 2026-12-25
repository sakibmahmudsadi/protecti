const $ = id => document.getElementById(id);
let seen = 0, busy = false, detailsOpen = false;
const post = (url, data) => fetch(url, { method: 'POST', body: new URLSearchParams(data) });

async function load() {
  const res = await fetch('/api/chat', { cache: 'no-store' });
  if (!res.ok) return;
  const s = await res.json();
  if (s.messages.length !== seen) {
    seen = s.messages.length;
    $('log').replaceChildren(...s.messages.map(m => Object.assign(document.createElement('p'), { className: 'bubble ' + m.role, textContent: m.text })));
    $('log').scrollTop = $('log').scrollHeight;
  }
  $('details').hidden = !s.need_details;
  if (s.need_details && !detailsOpen) $('details').elements.name.focus();
  detailsOpen = s.need_details;
  $('call').hidden = !s.call;
  if (!busy) $('status').textContent = s.waiting ? 'A person from the shop will answer soon.' : s.order ? `Order ${s.order.code}: ${s.order.status.replace('_', ' ')}` : '';
}
async function say(text) {
  if (busy) return;
  busy = true; $('status').textContent = 'Writing a reply…';
  const sending = post('/api/chat', { text });
  setTimeout(load, 300);  // show the buyer's own message while the AI writes
  let failed = false;
  try { failed = !(await sending).ok; } catch { failed = true; }
  busy = false; await load();
  if (failed) $('status').textContent = 'The message could not be sent. Try again.';
}
$('send').addEventListener('submit', e => { e.preventDefault(); if (busy) return; const f = e.target.elements.text; say(f.value); f.value = ''; });
$('products').addEventListener('click', e => { const b = e.target.closest('button'); if (b) say(b.dataset.say); });
$('details').addEventListener('submit', async e => {
  e.preventDefault();
  const res = await post('/api/details', new FormData(e.target));
  $('details-error').textContent = res.ok ? '' : (await res.json()).error || 'Could not save.';
  if (res.ok) load();
});
load(); setInterval(load, 2000);
