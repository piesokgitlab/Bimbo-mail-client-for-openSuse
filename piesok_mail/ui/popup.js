/* Animated progress window; driven by the real progress of the operation. */
let popup = null;
function progressPopup(kind, title, steps){
  const el = document.createElement('div');
  el.className = `pop ${kind}`; el.setAttribute('role', 'dialog');
  el.innerHTML = `<div class="orb"><span class="ring"></span><span class="ring r2"></span><span class="fly">${kind === 'send' ? I.sent : kind === 'sync' ? I.sync : I.link}</span>
      <svg class="ok" viewBox="0 0 24 24"><path d="m5 12.500 4.500 4.500L19 7.500"/></svg></div>
    <h3>${esc(title)}</h3><ul>${steps.map(s => `<li><i></i><span>${esc(s)}</span></li>`).join('')}</ul>
    <div class="bar"><b></b></div><button class="btn">${t('hide')}</button>`;
  el.querySelector('button').onclick = () => el.remove();
  $('#popup').replaceChildren(el);
  const items = [...el.querySelectorAll('li')], bar = el.querySelector('.bar b');
  popup = {kind,
    step(n, status){
      if (items[n]) items[n].className = status;
      const done = items.filter(i => ['done','error'].includes(i.className)).length;
      bar.style.width = `${Math.min(95, (done + .5) / items.length * 100)}%`;
    },
    finish(ok, heading, lines = []){
      el.classList.add(ok ? 'finished' : 'failed');
      bar.style.width = '100%';
      el.querySelector('h3').textContent = heading;
      el.querySelector('ul').innerHTML = lines.map(l => `<li class="msg-done">${esc(l)}</li>`).join('');
      el.querySelector('button').textContent = t('hide');
      if (ok) setTimeout(() => el.remove(), 2200);
    },
    close(){ el.remove(); }
  };
  return popup;
}
const popupOpen = () => !!$('#popup').firstChild;
