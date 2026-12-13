const $ = (s, r=document) => r.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const THEMES = ['light','color','black','system'];
const FOLDERS = ['inbox','drafts','sent','archive','junk','trash'];
const S = {prefs:{lang:'en', theme:'system', palette:'aurora', density:'comfy', pane:'right', interval:'5'}, accounts:[], rules:[], messages:[],
  view:'mail', acc:'all', folder:'inbox', tab:'focused', filter:null, q:'', hits:null, sel:null, compose:null, current:'', pins:[], where:'common', more:{}, enter:0, dlg:null, form:null, rule:null, body:null, syncing:false};

const t = k => (STRINGS[k] || [k,k])[S.prefs.lang === 'sk' ? 1 : 0];
/* English users keep their own regional date and time format (US, GB, ...) */
const locale = () => S.prefs.lang === 'sk' ? 'sk-SK' : navigator.language.startsWith('en') ? navigator.language : 'en-GB';
const errText = e => { const k = e.code === 'signin' && !S.msReady ? 'msNotReady' : 'e_' + e.code; return `${t(STRINGS[k] ? k : 'e_other')}${e.detail ? ` (${e.detail})` : ''}`; };

/* ---------- bridge to the application ---------- */
let bridge, callId = 0;
const waiting = new Map();
function api(method, ...args){
  return new Promise((resolve, reject) => { waiting.set(++callId, {resolve, reject}); bridge.call(callId, method, JSON.stringify(args)); });
}
function onReply(text){
  const r = JSON.parse(text), w = waiting.get(r.id);
  if (!w) return;
  waiting.delete(r.id);
  r.ok ? w.resolve(r.value) : w.reject(r.error);
}
function onEvent(text){
  const [name, data] = JSON.parse(text);
  if (name === 'progress' && popup?.kind === data.job) popup.step(data.step, data.status);
  else if (name === 'draft') S.sentDraft = data;
  else if (name === 'mailto') startCompose(null, data);
  else if (name === 'compose') startCompose();
  else if (name === 'sync') sync(false);
  else if (name === 'print') { if (!S.dlg && !$('#ask').firstChild) printMail('print'); }
  else if (name === 'printed') toast(t(!data.ok ? 'printFail' : data.pdf ? 'pdfSaved' : 'printSent'));
  else if (name === 'quit') keepDraft().then(saved => api(saved ? 'quit_now' : 'quit_cancel'));
  else if (name === 'hover') { $('#status').textContent = data; $('#status').hidden = !data; }
}
/* run an operation; show the error and reload the list when it fails */
async function guard(promise){
  try { return await promise; }
  catch (e) {
    toast(errText(e));
    try { setMessages(await api('messages')); render(); } catch {}
    return undefined;
  }
}
const setMessages = list => { S.messages = list.map(m => ({...m, date:new Date(m.date)})); };
function setState(st){ S.about = st.about || S.about; S.cryptoAssigned = st.assigned || S.cryptoAssigned; S.prefs = st.prefs; S.accounts = st.accounts; S.rules = st.rules; S.contacts = st.contacts || []; S.msReady = st.msReady ?? S.msReady; if (st.panel) { S.pins = st.panel.favorites; S.current = st.panel.account || S.current; } setMessages(st.messages); }

/* ---------- helpers ---------- */
const darkQ = matchMedia('(prefers-color-scheme: dark)');
const themeNow = () => S.prefs.theme === 'system' ? (darkQ.matches ? 'black' : 'light') : S.prefs.theme;
function applyLook(){
  const r = document.documentElement;
  // written only when different: even an unchanged value makes the browser restyle the whole window
  for (const [key, value] of [['theme', themeNow()], ['palette', S.prefs.palette], ['density', S.prefs.density]])
    if (r.dataset[key] !== value) r.dataset[key] = value;
  if (r.lang !== S.prefs.lang) r.lang = S.prefs.lang;
}
const isMail = s => typeof s === 'string' && /^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$/.test(s);
const accOf = id => S.accounts.find(a => a.id === id);
const msgOf = id => S.messages.find(m => m.id === String(id));
const hue = s => [...String(s)].reduce((h,c) => (h*31 + c.charCodeAt(0)) % 360, 7);
const avatar = name => `<div class="av" style="background:linear-gradient(135deg,hsl(${hue(name)} 78% 52%),hsl(${(hue(name)+45)%360} 80% 42%))">${esc(String(name).split(/\s+/).filter(w => /\p{L}/u.test(w)).slice(0,2).map(w => [...w.replace(/^\P{L}+/u,'')][0]).join('').toUpperCase())}</div>`;
const live = () => S.messages.filter(m => accOf(m.acc));
const unreadIn = (acc, folder) => live().filter(m => m.folder === folder && m.unread && (acc === 'all' || m.acc === acc)).length;
const dayDiff = d => Math.round((new Date().setHours(0,0,0,0) - new Date(d).setHours(0,0,0,0)) / 864e5);
/* a formatter is expensive to create and the list needs one per row: make each only once */
const formats = new Map();
const formatter = options => { const key = locale() + JSON.stringify(options); return formats.get(key) || formats.set(key, new Intl.DateTimeFormat(locale(), options)).get(key); };
const shortTime = d => { const n = dayDiff(d); return formatter(n === 0 ? {hour:'2-digit', minute:'2-digit'} : n < 7 ? {weekday:'short'} : {day:'numeric', month:'numeric'}).format(d); };
const groupOf = m => m.pin ? 'pinned' : dayDiff(m.date) <= 0 ? 'today' : dayDiff(m.date) === 1 ? 'yesterday' : dayDiff(m.date) < 7 ? 'week' : 'older';

/* ---------- sender identities ---------- */
const identities = () => S.accounts.flatMap(a => [a, ...a.aliases].map(x => ({key:a.id+'|'+x.email, acc:a.id, name:x.name || x.email, email:x.email, signature:x.signature || '', sigReply:!!x.sigReply})));
const identity = key => identities().find(i => i.key === key);
const addrs = s => String(s || '').split(/[,;]/).map(x => x.trim()).filter(Boolean);
const isOwn = e => identities().some(i => i.email.toLowerCase() === e.toLowerCase());
const fullAddr = i => `${i.name} <${i.email}>`;
function replyIdentity(m){
  const wanted = (m.folder === 'sent' ? [m.addr] : [...addrs(m.to), ...addrs(m.cc)]).map(e => e.toLowerCase());
  const all = identities(), mine = all.filter(i => i.acc === m.acc);
  const find = list => wanted.map(e => list.find(i => i.email.toLowerCase() === e)).find(Boolean);
  return find(mine) || find(all) || mine[0];
}

function visible(){
  const list = live().filter(m => {
    if (S.q.trim()) return S.hits?.has(m.id);
    if (S.folder === 'flagged') { if (!m.flag || m.folder === 'trash') return false; }
    else if (m.folder !== S.folder || (S.acc !== 'all' && m.acc !== S.acc)) return false;
    if (S.folder === 'inbox' && (S.tab === 'other') !== m.other) return false;
    if (S.filter === 'unread') return m.unread || m.id === S.sel;
    if (S.filter === 'files') return m.atts.length > 0;
    return true;
  });
  return list.sort((a,b) => (b.pin - a.pin) || (b.date - a.date));
}

function toast(text, undo){
  const el = document.createElement('div');
  el.className = 'toast'; el.textContent = text;
  if (undo) { const b = document.createElement('button'); b.textContent = t('undo'); b.onclick = () => { el.remove(); undo(); }; el.append(b); }
  $('#toasts').append(el);
  setTimeout(() => el.remove(), 6000);
}

/* ---------- rendering: a region is rewritten only when its markup changes ---------- */
function put(id, html){
  const el = $('#'+id);
  if (el._html === html) return false;
  el._html = html; el.innerHTML = html;
  return true;
}
/* The list can have hundreds of rows and laying them all out takes a slow computer a third of a second,
   so only the rows that changed are replaced. */
function putList({head, items}){
  const list = $('#list');
  if (list._head !== head || !list._rows?.isConnected) {
    const scroll = list._rows?.scrollTop;
    list.innerHTML = head + '<div class="rows"></div>';
    Object.assign(list, {_head:head, _rows:list.lastElementChild, _nodes:new Map()});
    fill(list, items);
    if (scroll) list._rows.scrollTop = scroll;
  } else fill(list, items);
}
function fill({_rows:rows, _nodes:nodes}, items){
  const wanted = new Map(items);
  for (const [key, node] of nodes) if (wanted.get(key) !== node._html) { node.remove(); nodes.delete(key); }
  let at = rows.firstElementChild;
  for (const [key, html] of items) {
    let node = nodes.get(key);
    if (!node) {
      const holder = document.createElement('template');
      holder.innerHTML = html.trim();
      node = holder.content.firstElementChild;
      node._html = html;
      nodes.set(key, node);
    }
    if (node === at) at = at.nextElementSibling;
    else rows.insertBefore(node, at);
  }
}
function render(){
  applyLook();
  put('top', `<div class="brand"><span class="logo"><i></i></span>Piesok Mail</div>
    <label class="search">${I.search}<input id="q" placeholder="${t('search')}  ( / )" autocomplete="off"></label>
    <div class="right"><button class="tbtn" data-a="lang" title="${t('language')}">${S.prefs.lang.toUpperCase()}</button>
      <button class="tbtn" data-a="themeMenu" title="${t('theme')}">${themeNow() === 'light' ? I.sun : I.moon}</button>
      <button class="tbtn" data-a="settings" title="${t('settings')}">${I.gear}</button>
      <button class="tbtn" data-a="about" title="${t('about')}" aria-label="${t('about')}">${I.info}</button></div>`);
  if ($('#q').value !== S.q) $('#q').value = S.q;
  renderRail();
  renderSide();
  const people = S.view === 'people';
  $('#cmd').hidden = $('#split').hidden = people; $('#page').hidden = !people;
  if (people) return put('page', peopleView());
  put('cmd', commandBar());
  $('#split').classList.toggle('bottom', S.prefs.pane === 'bottom');
  putList(listView());
  renderRead();
}
function renderRead(){
  if (S.compose) {
    /* never rebuild the editor while the user is writing */
    const key = `compose:${S.compose.uid}:${S.prefs.lang}`;
    if ($('#read')._key !== key) {
      syncCompose(); $('#read')._key = key; $('#read')._html = null;
      $('#read').innerHTML = composeView(); $('#read .editor').innerHTML = S.compose.html;
      refreshCrypto();
    }
    return;
  }
  $('#read')._key = null;
  put('read', readView());
}

/* ---------- the rail and the side panel: one mailbox at a time ---------- */
const SYSTEM_MORE = ['drafts','sent','archive','junk','trash'];  // behind one line unless wanted
const current = () => accOf(S.current) || S.accounts[0];
/* one after another: the calls run on several threads and an older choice must not be written last */
let saving = Promise.resolve();
const savePanel = () => saving = saving.then(() => guard(api('save_panel', {account:S.current, favorites:S.pins})));
const pinned = (acc, folder) => S.pins.some(p => p.acc === acc && p.folder === folder);
/* the number on a mailbox: what waits there, outside junk and deleted items, each message once */
const unreadOfAccount = id => new Set(live().filter(m => m.acc === id && m.unread && !m.draft && m.folder !== 'junk' && m.folder !== 'trash').map(m => m.mid || m.id)).size;
const initial = a => ([...String(a.label).replace(/^[^\p{L}\p{N}]+/u, '')][0] || '@').toUpperCase();

function renderRail(){
  put('railTop', `<button data-a="view" data-v="mail" class="${S.view === 'mail' ? 'on' : ''}" title="${t('mail')}">${I.mail}</button>
    <button data-a="view" data-v="people" class="${S.view === 'people' ? 'on' : ''}" title="${t('people')}">${I.people}</button>${S.accounts.length ? '<span class="line"></span>' : ''}`);
  const chosen = current()?.id;
  put('railList', S.accounts.map(a => { const n = unreadOfAccount(a.id);
    return `<button class="racc ${a.id === chosen ? 'on' : ''}" style="background:${esc(a.color)}" data-a="pickAccount" data-v="${a.id}" title="${esc(a.label)} · ${esc(a.email)}">${esc(initial(a))}${n ? `<i>${n > 99 ? '99+' : n}</i>` : ''}</button>`; }).join(''));
  put('railEnd', `<button data-a="settings" title="${t('settings')}">${I.gear}</button>`);
  place();
}
/* Measuring makes the browser lay the window out: done once, when everything has been written. */
let placing = 0;
const place = () => placing ||= requestAnimationFrame(() => { placing = 0; ring(); highlight(); });
function ring(){
  const marker = $('#marker'), on = $('#railList .racc.on');
  marker.hidden = !on;
  if (on) marker.style.transform = `translateY(${on.offsetTop - 3}px)`;
}

const isOn = (acc, folder, where) => S.view === 'mail' && !S.q && S.acc === acc && S.folder === folder && S.where === where;
function folderBtn(acc, folder, label, icon, where, before=''){
  const n = folder === 'flagged' ? 0 : unreadIn(acc, folder);
  return `<button ${isCustom(folder) ? 'data-custom ' : ''}class="folder ${isOn(acc, folder, where) ? 'on' : ''}" data-a="folder" data-acc="${acc}" data-v="${esc(folder)}" data-where="${where}">${before}${icon}<span>${esc(label)}</span>${n ? `<b>${n}</b>` : ''}</button>`;
}
const starBtn = (acc, folder, shown) => `<button class="mini star ${shown ? 'set' : ''}" data-a="pinFolder" data-acc="${acc}" data-v="${esc(folder)}" title="${t(pinned(acc, folder) ? 'unpinFav' : 'pinFav')}" aria-label="${t(pinned(acc, folder) ? 'unpinFav' : 'pinFav')}">${pinned(acc, folder) ? '★' : '☆'}</button>`;

function commonFolders(){
  return `<div class="fhead">${t('allBoxes')}</div>` + folderBtn('all','inbox',t('cInbox'),I.inbox,'common') + folderBtn('all','sent',t('cSent'),I.sent,'common') + folderBtn('all','flagged',t('flaggedF'),I.flag,'common');
}
function favoriteFolders(){
  const rows = S.pins.map(p => {
    const a = accOf(p.acc);
    if (!a || (isCustom(p.folder) && !a.folders.includes(p.folder.slice(1)))) return '';
    return `<div class="f-row" title="${esc(a.label)} · ${esc(folderName(p.folder))}">${folderBtn(a.id, p.folder, folderName(p.folder), folderIcon(p.folder), 'favs', `<i class="dot" style="background:${esc(a.color)}"></i>`)}${starBtn(a.id, p.folder, false)}</div>`;
  }).join('');
  return rows && `<div class="fhead">★ ${t('favorites')}</div>${rows}`;  // nothing pinned: no section at all
}
function accountFolders(){
  const a = current();
  if (!a) return '';
  const open = S.more[a.id] || (S.acc === a.id && S.where === 'account' && SYSTEM_MORE.includes(S.folder));
  const row = f => `<div class="f-row">${folderBtn(a.id, f, folderName(f), folderIcon(f), 'account')}${starBtn(a.id, f, pinned(a.id, f))}${isCustom(f) ? `<button class="mini del" data-a="delFolder" data-acc="${a.id}" data-v="${esc(f)}" title="${t('delFolder')}" aria-label="${t('delFolder')}">${I.trash}</button>` : ''}</div>`;
  const hidden = open ? 0 : unreadIn(a.id, 'archive');
  return `<div class="acc-row"><div class="acc-head" title="${esc(a.email)}"><span class="dot" style="background:${esc(a.color)}"></span><span class="nm">${esc(a.label)}</span><span class="proto">${a.protocol.toUpperCase()}</span></div><button class="mini" data-a="newFolder" data-v="${a.id}" title="${t('newFolder')}" aria-label="${t('newFolder')}">+</button></div>
    <div class="acc-mail">${esc(a.email)}</div>
    ${['inbox', ...a.folders.map(n => '@' + n), ...(open ? SYSTEM_MORE : [])].map(row).join('')}
    <button class="more" data-a="moreFolders" data-v="${a.id}" data-open="${open ? 1 : ''}">${open ? '▴ ' + t('lessF') : '▾ ' + t('moreF')}${hidden ? ` <b>${hidden}</b>` : ''}</button>`;
}
function renderSide(){
  const box = $('#sAcc');
  if (!S.enter && box._entered && Date.now() - box._entered > 450) { box.classList.remove('enter'); box._entered = 0; }
  put('sideTop', `<button class="compose-btn" data-a="compose">${I.pen}${t('newMail')}</button>`);
  put('sCommon', commonFolders());
  put('sFavs', favoriteFolders());
  // the slide belongs to a change of mailbox only: a redraw for a new message must not replay it
  if (!S.enter && box._entered && box._html !== accountFolders()) { box.classList.remove('enter'); box._entered = 0; }
  put('sAcc', accountFolders());
  put('sideFoot', `<button class="folder" data-a="addAccount">${I.people}<span>${t('addAccount')}</span></button>`);
  if (S.enter) {
    box.style.setProperty('--from', S.enter > 0 ? '14px' : '-14px');
    [...box.children].forEach((el, i) => el.style.setProperty('--i', Math.min(i, 10)));
    box.classList.remove('enter'); void box.offsetWidth; box.classList.add('enter');
    box._entered = Date.now(); S.enter = 0; $('#tree').scrollTop = 0;
  }
  place();
}
// the panel is hidden in a narrow window: positions are measured again when it comes back
addEventListener('resize', () => { if ($('#tree .folder')) place(); });
/* one highlight for the whole panel, gliding to the folder that was chosen */
function highlight(){
  const pill = $('#pill'), tree = $('#tree'), row = $('#tree .folder.on');
  pill.style.opacity = row ? 1 : 0;
  if (!row) return;
  let y = 0;
  for (let el = row; el && el !== tree; el = el.offsetParent) y += el.offsetTop;
  pill.style.height = row.offsetHeight + 'px';
  pill.style.transform = `translateY(${y}px)`;
  if (!pill.classList.contains('glide')) requestAnimationFrame(() => pill.classList.add('glide'));  // not on first sight
}
function commandBar(){
  const off = !msgOf(S.sel) || S.compose ? 'disabled' : '';
  const b = (a, icon, label, cls='') => `<button class="cbtn ${['replyAll','readA','flag','pin'].includes(a) ? 'minor' : ''} ${cls}" data-a="${a}" ${off} title="${label}">${icon}<span class="lbl">${label}</span></button>`;
  return `${b('del',I.trash,t('del'),'c-red')}${b('arch',I.archive,t('arch'),'c-green')}${b('junkA',I.junk,t('junkA'),'c-orange')}${b('moveMenu',I.folder,t('move'),'c-blue')}<span class="sep"></span>
    ${b('reply',I.reply,t('reply'),'c-violet')}${b('replyAll',I.replyAll,t('replyAll'),'c-violet')}${b('forward',I.forward,t('forward'),'c-blue')}<span class="sep"></span>
    ${b('readA',I.open,t('readA'))}${b('flag',I.flag,t('flag'),'c-red')}${b('pin',I.pin,t('pin'),'c-orange')}<span class="sep"></span>
    <button class="cbtn minor c-green ${S.syncing ? 'spin' : ''}" data-a="sync" title="${t('sync')}">${I.sync}<span class="lbl">${t('sync')}</span></button>`;
}
function listView(){
  const list = visible();
  const heading = S.q ? `“${esc(S.q)}”` : S.folder === 'flagged' ? t('flaggedF') : S.acc === 'all' && S.folder === 'inbox' ? t('unified') : esc(folderName(S.folder));
  let last = '';
  const items = [];
  for (const m of list.slice(0, 500)) {
    const g = groupOf(m);
    if (g !== last) items.push(['g:' + g, `<div class="group">${t(last = g)}</div>`]);
    const who = ['sent','drafts'].includes(m.folder) ? (m.to || t('drafts')) : m.from;
    items.push(['m:' + m.id, `<div class="msg ${m.unread ? 'unread' : ''} ${m.id === S.sel ? 'on' : ''}" data-a="open" data-id="${m.id}" tabindex="0" draggable="${!m.draft}">
      ${avatar(who)}
      <div class="from">${esc(who)}</div><div class="time">${shortTime(m.date)}</div>
      <div class="subj">${m.tag ? `<span class="tag" style="background:hsl(${hue(m.tag)} 70% 40%)">${esc(m.tag)}</span>` : ''}${esc(m.subject || t('noSubject'))}</div>
      <div class="marks">${m.atts.length ? I.clip : ''}${m.pin ? `<span class="c-orange">${I.pin}</span>` : ''}${m.flag ? `<span class="c-red">${I.flag}</span>` : ''}</div>
      <div class="prev">${esc(m.text.slice(0,160))}</div><div><span class="dot" style="display:inline-block;background:${accOf(m.acc).color}" title="${esc(accOf(m.acc).email)}"></span></div>
      <div class="hov"><button data-a="arch" data-id="${m.id}" class="c-green" title="${t('arch')}">${I.archive}</button><button data-a="flag" data-id="${m.id}" class="c-red" title="${t('flag')}">${I.flag}</button><button data-a="del" data-id="${m.id}" class="c-red" title="${t('del')}">${I.trash}</button></div></div>`]);
  }
  const tabs = !S.q && S.folder === 'inbox'
    ? `<button class="tab ${S.tab === 'focused' ? 'on' : ''}" data-a="tab" data-v="focused">${t('focused')}</button><button class="tab ${S.tab === 'other' ? 'on' : ''}" data-a="tab" data-v="other">${t('other')}</button>` : '';
  return {items:items.length ? items : [['empty', `<div class="empty"><b>${t('noMsgs')}</b><br>${t('noMsgsSub')}</div>`]],
    head:`<div class="list-head"><h2>${heading}</h2><div class="tabs">${tabs}<div class="chips">
      ${['unread','files'].map(f => `<button class="chip ${S.filter === f ? 'on' : ''}" data-a="filter" data-v="${f}">${t(f)}</button>`).join('')}</div></div></div>`};
}
/* links in plain text; one pass, so no input can freeze the window */
function linkify(text){
  return String(text).split(/(https?:\/\/[^\s<>"']+)/).map((part, n) => {
    if (n % 2 === 0) return esc(part);
    let end = part.length;
    while (end && '.,;:!?)]'.includes(part[end-1])) end--;
    const url = part.slice(0, end);
    return `<a href="${esc(url)}" target="_blank">${esc(url)}</a>${esc(part.slice(end))}`;
  }).join('');
}
function readView(){
  if (!S.accounts.length) return `<div class="empty"><div class="art">${I.mail}</div><h2>${t('welcome')}</h2><p>${t('welcomeSub')}</p>${S.found?.length ? `
    <div class="note"><b>${t('tbFound')}</b><br>${S.found.map(esc).join('<br>')}<div class="row" style="justify-content:center"><button class="btn primary" data-a="tbStart">${t('tbMove')}</button></div></div>` : ''}
    <div class="row" style="justify-content:center"><button class="btn primary" data-a="addAccount">+ ${t('addAccount')}</button><button class="btn" data-a="dlgBackup">${t('impT')}</button><button class="btn" data-a="tbStart">${t('tbT')}</button></div></div>`;
  const m = msgOf(S.sel);
  if (!m || !accOf(m.acc)) return `<div class="empty"><div class="art">${I.mail}</div><b>${t('pick')}</b><br>${t('pickSub')}</div>`;
  const colors = {pdf:'#e11d48', xlsx:'#059669', png:'#8b5cf6'};
  const b = S.body?.id === m.id ? S.body : null;
  const content = !b ? `<div class="r-body">${t('loading')}</div>`
    : b.error ? `<div class="r-body">${esc(errText(b.error))}</div>`
    : b.security?.error ? ''
    : b.html ? `${b.blocked ? `<div class="imgbar"><span>${t('blocked')}</span><button class="btn" data-a="images">${t('loadImg')}</button></div>` : ''}<iframe class="r-frame" sandbox="allow-popups allow-popups-to-escape-sandbox" referrerpolicy="no-referrer" srcdoc="${esc(b.html)}" title="${esc(m.subject)}"></iframe>`
    : `<div class="r-body plain">${linkify(b.text)}</div>`;
  const atts = (b && !b.error ? b.atts : m.atts).map(([n,s], i) => { const ext = n.split('.').pop().toLowerCase(); return `<span class="att"><span class="ic" style="background:${colors[ext] || '#2563eb'}">${esc(ext.slice(0,4).toUpperCase())}</span><span><b>${esc(n)}</b><small>${esc(s)}</small></span>${isKeyFile(n) ? `<button class="btn" data-a="importAtt" data-v="${i}">${t('importKeyB')}</button>` : ''}<button class="btn" data-a="openAtt" data-v="${i}">${t('open')}</button><button class="btn" data-a="saveAtt" data-v="${i}">${t('saveAs')}</button></span>`; }).join('');
  return `<div class="r-head"><h1>${esc(m.subject || t('noSubject'))}</h1><div class="who">${avatar(m.from)}
      <div class="grow"><b>${esc(m.from)}</b> <span style="color:var(--muted)">&lt;${esc(m.addr)}&gt;</span>
      <small>${t('to')}: ${esc(m.to)}${m.cc ? ` · ${t('cc')}: ${esc(m.cc)}` : ''} · ${m.date.toLocaleString(locale(), {dateStyle:'medium', timeStyle:'short'})}</small></div>
      <button class="cbtn" data-a="reply" title="${t('reply')}">${I.reply}</button><button class="cbtn" data-a="forward" title="${t('forward')}">${I.forward}</button><button class="cbtn" data-a="printMenu" title="${t('printB')}">${I.print}</button></div></div>
    ${securityBar(b?.security)}${atts ? `<div class="atts">${atts}</div>` : ''}${content}`;
}
async function loadBody(id, images=false){
  if (!images && S.body?.id === id && !S.body.error && !S.body.security?.error) return;
  if (!images) S.body = null;
  let body;
  try { body = {id, images, ...await api('body', id, images)}; }
  catch (e) { body = {id, error:e, atts:[]}; }
  if (S.sel === id) { S.body = body; render(); }
}

/* prints what the reading pane shows: pictures only if they were loaded or are allowed for the mailbox */
function printMail(how){
  if (msgOf(S.sel) && !S.compose) guard(api('print_mail', S.sel, !!(S.body?.id === S.sel && S.body.images), how));
}

/* ---------- files dragged onto a message being written ---------- */
const MAX_DROP = 35_000_000;
const takesFiles = e => S.compose && !S.dlg && !$('#ask').firstChild && [...e.dataTransfer.types].includes('Files');
function dropFiles(list){
  const c = S.compose;
  // sending and saving wait for this, so that a file still being read is never left behind
  c.pending = (c.pending || Promise.resolve()).then(() => attachFiles(c, list)).catch(e => toast(errText(e)));
}
async function attachFiles(c, list){
  if (list.reduce((n, f) => n + f.size, 0) > MAX_DROP) return toast(t('e_toobig'));
  for (const file of list) {
    let data;
    try {
      data = await new Promise((done, fail) => { const r = new FileReader(); r.onload = () => done(r.result.slice(r.result.indexOf(',') + 1)); r.onerror = () => fail(r.error); r.readAsDataURL(file); });
    } catch { toast(`${t('dropFail')}: ${file.name}`); continue; }  // a folder, or a file that cannot be read
    const stored = await guard(api('add_data', file.name, data));
    if (!stored) continue;
    if (S.compose !== c) { api('drop_stash', stored.token); return; }  // the message was closed meanwhile
    c.files.push(stored);
    if ($('#files')) $('#files').innerHTML = fileChips();
  }
}

/* ---------- writing ---------- */
const via = key => { const a = accOf(identity(key)?.acc); return a ? `${t('via')} ${esc(a.outgoing.host)}` : ''; };
function composeView(){
  const c = S.compose, f = (k, label) => `<div class="field"><label>${label}</label><input data-c="${k}" dir="auto" value="${esc(c[k])}" autocomplete="off" spellcheck="false">${k === 'subject' ? '' : `<button class="btn pickbtn" data-a="pickContact" data-v="${k}" title="${t('pickContact')}">${I.people}<span>${t('people')}</span></button>`}</div>`;
  return `<div class="compose">
    <div style="display:flex;gap:8px"><button class="btn primary" data-a="send">${I.sent}${t('send')}</button><button class="btn" data-a="saveDraft">${t('saveDraft')}</button><button class="btn" data-a="attach">${I.clip}${t('attach')}</button><span style="flex:1"></span><button class="btn danger" data-a="discard">${I.trash}${t('discard')}</button></div>
    <div class="field from-field"><label>${t('from')}</label><select data-c="from">${S.accounts.map(a => `<optgroup label="${esc(a.label)}">${identities().filter(i => i.acc === a.id).map(i => `<option value="${esc(i.key)}" ${i.key === c.from ? 'selected' : ''}>${esc(fullAddr(i))}</option>`).join('')}</optgroup>`).join('')}</select><span class="via" id="via">${via(c.from)}</span></div>
    ${f('to', t('to'))}${f('cc', t('cc'))}${f('bcc', t('bcc'))}${f('subject', t('subject'))}
    <div class="atts" id="files" style="padding:0">${fileChips()}</div>
    ${cryptoRow()}
    ${toolbar()}
    <div class="editor" contenteditable="true" dir="auto" aria-label="${t('write')}"></div></div>`;
}
const fileChips = () => S.compose.files.map((f,i) => `<span class="att"><span class="ic" style="background:#2563eb">${I.clip}</span><span><b>${esc(f.name)}</b><small>${esc(f.size)}</small></span><button class="btn" data-a="removeFile" data-v="${i}" title="${t('removeAtt')}">${I.x}</button></span>`).join('');
let composeSeq = 0;
function showCompose(c){
  S.view = 'mail';
  S.compose = {cc:'', bcc:'', to:'', subject:'', html:'<p><br></p>', files:[], sign:false, encrypt:false, ...c, uid:++composeSeq};
  S.compose.method ||= defaultMethod(identity(S.compose.from)?.email);
  render();
  (S.compose.to ? $('.editor') : $('[data-c=to]'))?.focus();
}
function syncCompose(){ const ed = $('#read .editor'); if (S.compose && ed && $('#read')._key?.startsWith(`compose:${S.compose.uid}:`)) S.compose.html = ed.innerHTML; }
/* what the application needs to store or send */
function composeData(){ syncCompose(); const {uid, ...c} = S.compose; return c; }
async function startCompose(mode, to=''){
  const m = mode && msgOf(S.sel);
  const acc = accOf(m?.acc) || accOf(S.acc) || current();
  if (!acc) return openDlg('accounts', blankForm());
  if (S.compose && !(await keepDraft())) return;
  const c = {from:acc.id+'|'+acc.email, to};
  let secured = null;
  if (m) {
    const fwd = mode === 'forward', prefix = fwd ? 'Fwd: ' : 'Re: ';
    const body = await guard(api('body', m.id, false));
    if (!body) return;
    if (body.security?.error) return toast(t('cannotDecrypt'));
    secured = body.security;
    c.from = replyIdentity(m).key;
    c.subject = m.subject.toLowerCase().startsWith(prefix.toLowerCase()) ? m.subject : prefix + m.subject;
    if (!fwd) {
      c.reply = m.id;
      const mine = m.folder === 'sent', main = mine ? addrs(m.to) : [m.addr];
      const others = list => list.filter((e,n) => !isOwn(e) && !main.includes(e) && list.indexOf(e) === n);
      if (mode === 'replyAll') {
        c.to = [...main, ...(mine ? [] : others(addrs(m.to)))].join(', ');
        c.cc = others(addrs(m.cc)).join(', ');
      } else c.to = main.join(', ');
    } else if (body.atts.length) {
      c.files = await guard(api('forward_files', m.id));
      if (!c.files) return;
    }
    /* the quoted message is inserted as plain text so nothing from it can run here */
    c.quote = `<blockquote style="margin:12px 0 0;padding-left:12px;border-left:3px solid #8b8fb0;color:#555a75"><p>${esc(m.from)} &lt;${esc(m.addr)}&gt; ${t('wrote')}:</p><p>${esc(body.text.slice(0,100000)).replace(/\n/g,'<br>')}</p></blockquote>`;
  }
  /* quoting a decrypted message: encrypt by default so that it does not leave in readable form */
  if (m && secured?.encrypted) Object.assign(c, {secret:true, encrypt:true, method:secured.method});
  const who = identity(c.from);
  c.isReply = !!m;
  c.html = `<p><br></p>${wantsSignature(who, c.isReply) ? signatureBlock(who.signature) : ''}${c.quote || ''}`;
  delete c.quote;
  showCompose(c);
  if (c.secret) toast(t('secretReply'));
}
/* leaving an unfinished message saves it as a draft */
async function keepDraft(){
  const c = S.compose;
  if (!c) return true;
  await c.pending;
  if (S.compose !== c) return true;
  const data = composeData();
  const written = $('#read .editor')?.cloneNode(true); written?.querySelector('.ps-signature')?.remove();
  const empty = !c.draftId && !c.subject && !c.files.length && !written?.textContent.trim() && !c.to;
  S.compose = null;
  if (empty) return true;
  try { const r = await api('save_draft', data); setMessages(r.messages); toast(t('draftOk')); return true; }
  catch (e) { S.compose = c; render(); toast(errText(e)); return false; }
}
async function send(){
  const writing = S.compose;
  await writing?.pending;
  if (!writing || S.compose !== writing) return;
  const data = composeData(), who = identity(data.from), rcpt = [data.to, data.cc, data.bcc].flatMap(addrs);
  if (!rcpt.length || !rcpt.every(isMail)) return toast(t('e_recipients'));
  if (!who) return toast(t('e_sender'));
  if (data.secret && !data.encrypt) { if (!confirm(t('confirmLeak'))) return; data.plainOk = true; }
  const a = accOf(who.acc), kept = S.compose;
  const pop = progressPopup('send', t('sending'), [`${t('connecting')} ${a.outgoing.host}`, `${fullAddr(who)} → ${rcpt.join(', ')}`, `${t('savingCopy')}: ${a.label}`]);
  kept.html = data.html; S.sentDraft = data.draftId; S.compose = null; S.sel = null; render();
  try {
    const r = await api('send', data);
    setMessages(r.messages);
    pop.step(2, 'done');
    pop.finish(true, t('sentOk'), [rcpt.join(', ')]);
    if (r.warning) toast(t(r.warning));
  } catch (e) {
    pop.finish(false, errText(e));
    try { setMessages(await api('messages')); } catch {}
    /* bring the message back so nothing is lost */
    if (!S.compose) return showCompose({...kept, draftId:S.sentDraft});
  }
  render();
}

/* ---------- people ---------- */
function contacts(){
  const map = new Map();
  for (const m of live()) if (m.folder !== 'junk' && m.addr && !isOwn(m.addr) && !map.has(m.addr)) map.set(m.addr, {name:m.from, addr:m.addr});
  const known = new Set([...map.keys()].map(a => a.toLowerCase()));
  for (const p of S.contacts || []) if (!isOwn(p.addr) && !known.has(p.addr.toLowerCase())) map.set(p.addr, p);
  return [...map.values()].sort((a,b) => a.name.localeCompare(b.name, 'sk'));
}
function peopleView(){
  const q = S.q.toLowerCase();
  return `<h2>${t('people')}</h2><div class="people">${contacts().filter(p => (p.name+p.addr).toLowerCase().includes(q)).slice(0,500).map(p =>
    `<button class="person" data-a="mailTo" data-v="${esc(p.addr)}">${avatar(p.name)}<div><b>${esc(p.name)}</b><small>${esc(p.addr)}</small></div></button>`).join('')}</div>`;
}

/* address book opened on request, next to a recipient field */
function contactRows(query){
  const q = query.trim().toLowerCase();
  const found = contacts().filter(p => (p.name+' '+p.addr).toLowerCase().includes(q)).slice(0,100);
  return found.map(p => `<button data-a="addRecipient" data-v="${esc(p.addr)}">${avatar(p.name)}<span><b>${esc(p.name)}</b><small>${esc(p.addr)}</small></span></button>`).join('')
    || `<p class="none">${t('noContacts')}</p>`;
}
function openContacts(field, anchor){
  const m = $('#menu'), r = anchor.getBoundingClientRect();
  S.rcptField = field;
  m.innerHTML = `<div class="contacts"><input class="in" id="cq" placeholder="${t('search')}" autocomplete="off"><div id="clist">${contactRows('')}</div></div>`;
  m.style.left = Math.max(8, Math.min(r.right - 330, innerWidth - 340)) + 'px';
  m.style.top = Math.max(4, Math.min(r.bottom + 4, innerHeight - m.offsetHeight - 8)) + 'px';
  $('#cq').focus();
}

/* ---------- synchronisation ---------- */
async function sync(showPopup){
  if (S.syncing || !S.accounts.length) return;
  S.syncing = true; render();
  const pop = showPopup ? progressPopup('sync', t('syncing'), S.accounts.map(a => `${a.label} · ${a.protocol.toUpperCase()} · ${a.incoming.host}`)) : null;
  try {
    const r = await api('sync');
    if (!r.busy) {
      setMessages(r.messages); S.accounts = r.accounts;
      const errors = r.errors.map(e => `${e.account}: ${errText(e)}`);
      if (errors.length) pop ? pop.finish(false, t('syncErr'), errors) : toast(errors[0]);
      else pop?.finish(true, t('syncDone'), [r.new.length ? `${t('newMsgs')}: ${r.new.length}` : t('noNew')]);
      if (r.new.length) api('notify', `${t('newMsgs')}: ${r.new.length}`, r.new.slice(0,3).map(n => `${n.from}: ${n.subject}`).join('\n'));
    }
  } catch (e) { pop ? pop.finish(false, errText(e)) : toast(errText(e)); }
  S.syncing = false; render();
}
let timer;
function schedule(){
  clearInterval(timer);
  const min = Number(S.prefs.interval);
  if (min) timer = setInterval(() => sync(false), min * 60000);
}

/* ---------- message actions ---------- */
function selectNext(id){
  const list = visible(), i = list.findIndex(m => m.id === id);
  if (S.sel === id) { S.sel = list[i+1]?.id || list[i-1]?.id || null; if (S.sel) loadBody(S.sel); }
}
let menuPoint;
async function moveMsg(id, folder){
  const m = msgOf(id); if (!m || m.folder === folder) return;
  const from = m.folder;
  selectNext(m.id);
  m.folder = folder; render();
  const r = await guard(api('move', m.id, folder));
  if (!r) return;
  setMessages(r.messages); render();
  toast(`${t('moved')}: ${folderName(folder)}`, r.id && (async () => { const u = await guard(api('move', r.id, from)); if (u) { setMessages(u.messages); render(); } }));
}
async function deleteMsg(id){
  const m = msgOf(id); if (!m) return;
  if (m.folder !== 'trash') return moveMsg(id, 'trash');
  if (!confirm(t('confirmForever'))) return;
  selectNext(m.id);
  S.messages = S.messages.filter(x => x !== m); render();
  const list = await guard(api('delete_forever', m.id));
  if (list) { setMessages(list); render(); }
}
function setFlags(m, values){
  Object.assign(m, values); render();
  guard(api('set_flag', m.id, values.unread ?? null, values.flag ?? null));
}
async function openMsg(id){
  const m = msgOf(id); if (!m) return;
  if (S.compose && !(await keepDraft())) return;
  if (m.draft && m.folder === 'drafts') {
    const d = await guard(api('open_draft', m.id));
    if (d) { S.sel = m.id; showCompose(d); }
    return;
  }
  S.sel = m.id;
  if (m.unread) setFlags(m, {unread:false});
  render(); loadBody(m.id);
}
async function savePrefs(changes){
  Object.assign(S.prefs, changes); schedule(); render(); renderDlg();
  guard(api('save_prefs', S.prefs));
}

const ACTIONS = {
  view:async el => { if (!(await keepDraft())) return; S.view = el.dataset.v; S.q = ''; },
  folder:async el => { const {acc, v, where} = el.dataset; if (!(await keepDraft())) return; Object.assign(S, {view:'mail', acc, folder:v, where:where || 'account', q:'', sel:null, filter:null}); },
  pickAccount:async el => {
    const id = el.dataset.v, before = S.accounts.findIndex(a => a.id === current()?.id), after = S.accounts.findIndex(a => a.id === id);
    if (S.view !== 'mail') { if (!(await keepDraft())) return; S.view = 'mail'; }
    if (before === after) return;
    S.current = id; S.enter = after > before ? 1 : -1;
    savePanel();
  },
  pinFolder:el => {
    const {acc, v} = el.dataset;
    S.pins = pinned(acc, v) ? S.pins.filter(p => p.acc !== acc || p.folder !== v) : [...S.pins, {acc, folder:v}];
    if (S.where === 'favs' && !pinned(S.acc, S.folder)) S.where = S.acc === current()?.id ? 'account' : 'common';
    savePanel();
  },
  moreFolders:el => {
    const id = el.dataset.v;
    S.more[id] = !el.dataset.open;
    if (!S.more[id] && S.acc === id && S.where === 'account' && SYSTEM_MORE.includes(S.folder)) S.folder = 'inbox';
  },
  tab:el => { S.tab = el.dataset.v; S.sel = null; },
  filter:el => { S.filter = S.filter === el.dataset.v ? null : el.dataset.v; },
  open:el => openMsg(el.dataset.id),
  del:el => deleteMsg(el.dataset.id || S.sel),
  arch:el => moveMsg(el.dataset.id || S.sel, 'archive'),
  junkA:() => moveMsg(S.sel, 'junk'),
  move:el => moveMsg(S.sel, el.dataset.v),
  flag:el => { const m = msgOf(el.dataset.id || S.sel); if (m) setFlags(m, {flag:!m.flag}); },
  readA:() => { const m = msgOf(S.sel); if (m) setFlags(m, {unread:!m.unread}); },
  pin:() => { const m = msgOf(S.sel); if (m) { m.pin = !m.pin; guard(api('set_pin', m.id, m.pin)); } },
  moveMenu:el => { const m = msgOf(S.sel), r = el.moveAt || el.getBoundingClientRect(); if (m) showMenu(r.left, r.bottom + 4, [...[...FOLDERS.filter(f => f !== 'drafts'), ...customFolders(m.acc).map(n => '@'+n)].map(f => ['move', f, folderIcon(f), folderName(f)]), ['moveNew', '', I.check, t('newFolder') + '…']]); },
  moveHere:() => ACTIONS.moveMenu({moveAt:menuPoint}),
  moveNew:() => { const m = msgOf(S.sel); if (m) askFolder({acc:m.acc, onDone:folder => moveMsg(m.id, folder)}); },
  newFolder:el => askFolder({acc:el.dataset.v, onDone:(folder, acc) => { Object.assign(S, {view:'mail', acc, folder, where:'account', current:acc, sel:null, q:''}); savePanel(); render(); }}),
  delFolder:async el => {
    const {acc, v} = el.dataset;
    if (!confirm(t('confirmFolder'))) return;
    const st = await guard(api('delete_folder', acc, v));
    if (!st) return;
    setState(st);
    if (S.folder === v && S.acc === acc) Object.assign(S, {folder:'inbox', where:'account', sel:null});
  },
  sync:() => { sync(true); },
  images:() => loadBody(S.sel, true),
  openAtt:el => { guard(api('open_attachment', S.sel, Number(el.dataset.v))); },
  saveAtt:el => { guard(api('save_attachment', S.sel, Number(el.dataset.v))); },
  compose:() => startCompose(),
  printMenu:el => { const r = el.getBoundingClientRect(); showMenu(r.left, r.bottom + 4, [['printMail','print',I.print,t('printDo')],['printMail','pdf',I.archive,t('printPdf')]]); },
  printMail:el => printMail(el.dataset.v),
  reply:() => startCompose('reply'),
  replyAll:() => startCompose('replyAll'),
  forward:() => startCompose('forward'),
  mailTo:el => startCompose(null, el.dataset.v),
  pickContact:el => openContacts(el.dataset.v, el),
  addRecipient:el => {
    const input = $(`#read [data-c="${S.rcptField}"]`);
    if (!S.compose || !input) return;
    const list = addrs(input.value);
    if (!list.includes(el.dataset.v)) list.push(el.dataset.v);
    input.value = S.compose[S.rcptField] = list.join(', ');
    refreshSoon();
    input.focus();
  },
  send:() => { send(); },
  attach:async () => { const files = await guard(api('pick_files')); if (files && S.compose) { S.compose.files.push(...files); $('#files').innerHTML = fileChips(); } },
  removeFile:el => { S.compose.files.splice(Number(el.dataset.v), 1); $('#files').innerHTML = fileChips(); },
  saveDraft:async () => { const c = S.compose; await c?.pending; if (!c || S.compose !== c) return; const r = await guard(api('save_draft', composeData())); if (r) { setMessages(r.messages); if (S.compose) S.compose.draftId = r.draftId; toast(t('draftOk')); } },
  discard:async () => {
    if (!confirm(t('confirmDiscard'))) return;
    const data = composeData(); S.compose = null; S.sel = null;
    const list = await guard(api('discard_draft', data));
    if (list) setMessages(list);
  },
  fmt:el => applyFormat(el.dataset.v, el.dataset.arg),
  colorMenu:el => colorMenu(el.dataset.v, el),
  link:() => askLink(),
  about:() => showAbout(),
  saveSig:async () => { if (await saveSignature()) toast(t('sigSaved')); },
  lang:() => savePrefs({lang:S.prefs.lang === 'en' ? 'sk' : 'en'}),
  themeMenu:el => { const r = el.getBoundingClientRect(); showMenu(r.left, r.bottom + 6, THEMES.map(v => ['setTheme', v, v === S.prefs.theme ? I.check : v === 'light' ? I.sun : I.moon, t(v)])); },
  setTheme:el => savePrefs({theme:el.dataset.v}),
  settings:() => openDlg('accounts'),
  dlgBackup:() => openDlg('backup'),
  dlgTab:el => openDlg(el.dataset.v),
  closeDlg:() => closeDlg(),
  pref:el => savePrefs({[el.dataset.k]:el.dataset.v}),
  addAccount:() => openDlg('accounts', blankForm()),
  editAccount:el => { const a = structuredClone(accOf(el.dataset.id)); openDlg('accounts', {...a, provider:PRESETS[a.provider] ? a.provider : 'custom', pass:'', isNew:false, advanced:false}); },
  removeAccount:async el => {
    if (!confirm(t('confirmRemove'))) return;
    const st = await guard(api('remove_account', el.dataset.id));
    if (!st) return;
    setState(st);
    if (S.acc === el.dataset.id) Object.assign(S, {acc:'all', folder:'inbox', where:'common'});
    S.sel = null;
    /* an unfinished message from another account stays */
    if (S.compose?.from.startsWith(el.dataset.id + '|')) S.compose = null;
    else $('#read')._key = null;
    renderDlg();
  },
  addAlias:() => { S.form.aliases.push({name:'', email:''}); renderDlg(); $(`[data-f="aliases.${S.form.aliases.length-1}.name"]`).focus(); },
  removeAlias:el => { S.form.aliases.splice(Number(el.dataset.v), 1); renderDlg(); },
  advanced:() => { S.form.advanced = !S.form.advanced; renderDlg(); },
  cancelForm:() => { if (S.form.waiting) api('oauth_cancel'); openDlg('accounts'); },
  msSignIn:async () => {
    detectProvider();
    const f = S.form;
    if (!isMail(f.email)) return toast(t('fill'));
    const a = formAccount();
    f.waiting = true; renderDlg();
    try { await api('oauth_sign_in', a); f.signed = a.email.toLowerCase(); }
    catch (e) { toast(errText(e)); }
    finally { f.waiting = false; if (S.form === f) renderDlg(); }
  },
  msCancel:() => api('oauth_cancel'),
  accColour:el => { S.form.color = el.dataset.v || freeColor(S.form.id); renderDlg(); },
  openHelp:el => api('open_help', el.dataset.v),
  test:async () => {
    if (!aliasesValid()) return toast(t('badAlias'));
    const a = formAccount();
    const pop = progressPopup('test', t('testing'), [`${a.protocol.toUpperCase()} ${a.incoming.host}:${a.incoming.port}`, `SMTP ${a.outgoing.host}:${a.outgoing.port}`]);
    try {
      const results = await api('test_account', a, S.form.pass);
      const bad = results.map((e,i) => e && `${t(i ? 'smtpTest' : 'incTest')}: ${errText(e)}`).filter(Boolean);
      pop.finish(!bad.length, bad.length ? t('testFail') : t('testDone'), bad);
    } catch (e) { pop.finish(false, errText(e)); }
  },
  saveAccount:async () => {
    if (!aliasesValid()) return toast(t('badAlias'));
    const isNew = S.form.isNew;
    let st;
    const a = formAccount();
    try { st = await api('save_account', a, S.form.pass); }
    catch (e) { return toast(errText(e)); }
    setState(st);
    if (isNew) { S.current = a.id; savePanel(); }
    openDlg('accounts'); render();
    if (isNew) closeDlg();
    sync(true);
  },
  newRule:() => openRule(blankRule()),
  ruleFrom:() => { const m = msgOf(S.sel); if (m) openRule(blankRule(m.addr)); },
  editRule:el => openRule(structuredClone(S.rules[el.dataset.v])),
  removeRule:async el => { if (confirm(t('confirmRule'))) { S.rules.splice(Number(el.dataset.v), 1); await saveRules(); renderDlg(); } },
  toggleRule:async el => { S.rules[el.dataset.v].on = el.checked; await saveRules(); },
  ruleUp:async el => { const n = Number(el.dataset.v); [S.rules[n-1], S.rules[n]] = [S.rules[n], S.rules[n-1]]; await saveRules(); renderDlg(); },
  runRules:async () => { const r = await guard(api('run_rules')); if (r) { setMessages(r.messages); S.accounts = r.accounts; render(); toast(`${t('affected')}: ${r.count}`); } },
  addCond:() => { S.rule.conds.push({field:'from', op:'contains', value:''}); renderDlg(); },
  removeCond:el => { S.rule.conds.splice(Number(el.dataset.v), 1); renderDlg(); },
  cancelRule:() => openDlg('rules'),
  saveRule:async () => {
    const r = S.rule;
    const complete = r.conds.every(c => c.field === 'attach' || c.value.trim()), acts = Object.values(r.actions).some(Boolean);
    if (!complete || !acts) return toast(t('badRule'));
    const rule = {...r, id:r.id || 'r' + Date.now().toString(36), name:r.name.trim() || r.conds[0].value || t('rule')};
    delete rule.isNew;
    const i = S.rules.findIndex(x => x.id === rule.id);
    if (i >= 0) S.rules[i] = rule; else S.rules.push(rule);
    await saveRules(); openDlg('rules');
  },
  export:async () => {
    const enc = $('#enc').checked, pw = $('#withpw').checked, phrase = $('#phrase').value;
    if ((enc || pw) && phrase.length < 8) return toast(t('e_shortpass'));
    if (await guard(api('export_file', enc || pw ? phrase : '', pw))) toast(t('exported'));
  },
  tbStart:async () => { openDlg('backup'); await ACTIONS.tbScan(); },
  tbScan:async () => { const r = await guard(api('thunderbird_scan')); if (r) { S.tb = r; renderDlg(); $('#tb')?.scrollIntoView(); } },
  tbPick:async () => {
    const r = await guard(api('pick_thunderbird'));
    if (!r) return;
    S.tb = [...(S.tb || []).filter(p => !r.some(x => x.index === p.index)), ...r];
    renderDlg(); $('#tb')?.scrollIntoView();
  },
  tbImport:async el => {
    const box = el.closest('.tb'), what = {};
    for (const c of box.querySelectorAll('input[data-tb]')) what[c.dataset.tb] = c.checked;
    el.disabled = true; el.textContent = t('tbBusy');
    const r = await guard(api('thunderbird_import', Number(el.dataset.v), what, box.querySelector('select')?.value || ''));
    if (!r) return renderDlg();
    setState(r.state); S.tb = null; S.tbDone = r; schedule(); render(); renderDlg(); $('#tb')?.scrollIntoView();
  },
  import:async () => {
    const r = await guard(api('import_file', $('#phrase').value, S.importPath || ''));
    if (!r) return;
    if (r.needPass) { S.importPath = r.needPass; $('#phrase').focus(); return toast(t('needPass')); }
    S.importPath = '';
    setState(r.state); schedule(); render(); renderDlg();
    toast(`${t('imported')}: ${r.count}`);
    if (r.missing) toast(`${t('missingPw')}: ${r.missing}`);
    else sync(true);
  }
};

Object.assign(ACTIONS, CRYPTO_ACTIONS);

/* kept as numbers, so that address harvesters do not find it in the published source */
const feedbackAddress = () => String.fromCharCode(...[105,110,102,111,64,112,105,101,115,111,107,46,99,111,109]);
function showAbout(){
  const box = $('#ask'), a = S.about;
  box.innerHTML = `<div class="ask about" role="dialog" aria-modal="true" aria-label="${t('about')}">
    <img src="icon.svg" alt=""><h3>Piesok Mail</h3><p>${t('version')} <b>${esc(a.version)}</b></p>
    <p class="by">${t('author')}<br><b>${esc(a.author)}</b></p>
    <p class="by">${t('license')}<br><b>MIT</b> · © 2026 ${esc(a.author)}<small>${t('licenseText')}</small></p>
    <p class="by">${t('feedback')}<br><b class="addr">${esc(feedbackAddress())}</b></p>
    <div class="row"><button class="btn" data-fb>${I.pen}${t('writeUs')}</button><button class="btn primary" data-close>${t('close')}</button></div></div>`;
  box.cancel = () => box.replaceChildren();
  box.querySelector('[data-close]').onclick = box.cancel;
  box.querySelector('[data-fb]').onclick = () => { box.cancel(); startCompose(null, feedbackAddress()); };
  box.querySelector('[data-close]').focus();
}

function showMenu(x, y, items){
  const m = $('#menu');
  m.innerHTML = items.map(([a,v,icon,label]) => `<button data-a="${a}" data-v="${esc(v)}">${icon}${esc(label)}</button>`).join('');
  m.style.left = Math.min(x, innerWidth - 230) + 'px';
  m.style.top = Math.max(4, Math.min(y, innerHeight - m.offsetHeight - 8)) + 'px';
}

document.addEventListener('click', async e => {
  const el = e.target.closest('[data-a]');
  const openedBy = $('#menu').firstChild ? $('#menu').dataset.from : '';
  if (!e.target.closest('#menu') || el) $('#menu').innerHTML = '';
  if (!el || el.disabled) return;
  if (el.dataset.a === openedBy) return;  // the button that opened a menu also closes it
  if (!el.closest('#menu')) $('#menu').dataset.from = el.dataset.a;
  if (el.type === 'checkbox') return ACTIONS[el.dataset.a](el);
  syncCompose();
  await ACTIONS[el.dataset.a](el);
  render();
});
/* keep the selection in the editor when a formatting button is pressed */
document.addEventListener('mousedown', e => { if (e.target.closest('.fmt button, .swatches, #menu button[data-a=fmt]')) e.preventDefault(); });
document.addEventListener('contextmenu', e => {
  const row = e.target.closest('.msg'); if (!row || S.compose) return;
  e.preventDefault(); S.sel = row.dataset.id; render(); loadBody(S.sel);
  const m = msgOf(S.sel), away = m && !m.draft && m.folder !== 'inbox';
  menuPoint = {left:e.clientX, bottom:e.clientY};
  showMenu(e.clientX, e.clientY, [...(away ? [['move','inbox',I.inbox,t(m.folder === 'junk' ? 'notJunk' : 'toInbox')]] : []),['reply','',I.reply,t('reply')],['forward','',I.forward,t('forward')],['printMail','print',I.print,t('printDo')],['printMail','pdf',I.print,t('printPdf')],['readA','',I.open,t('readA')],['flag','',I.flag,t('flag')],['pin','',I.pin,t('pin')],['ruleFrom','',I.list,t('ruleFrom')],['arch','',I.archive,t('arch')],...(m?.folder === 'junk' ? [] : [['junkA','',I.junk,t('junkA')]]),...(m && !m.draft ? [['moveHere','',I.folder,t('move') + '…']] : []),['del','',I.trash,t('del')]]);
});
let searchTimer;
document.addEventListener('input', e => {
  const el = e.target;
  if (el.id === 'cq') { $('#clist').innerHTML = contactRows(el.value); return; }
  if (el.id === 'q') {
    S.q = el.value; S.hits = S.hits || new Set();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => { if (S.q.trim()) S.hits = new Set(await api('search', S.q.trim())); render(); }, 200);
  }
  else if (el.dataset.r && el.tagName !== 'SELECT') ruleInput(el);
  else if (el.dataset.c && S.compose) {
    S.compose[el.dataset.c] = el.type === 'checkbox' ? el.checked : el.value;
    if (['to','cc','bcc'].includes(el.dataset.c)) refreshSoon();
  }
  else if (el.dataset.f && el.tagName !== 'SELECT') formInput(el);
});
document.addEventListener('change', e => {
  const el = e.target;
  if (el.dataset.r && el.tagName === 'SELECT') ruleInput(el);
  else if (el.dataset.f === 'email') detectProvider();
  else if (el.type === 'color' && el.dataset.f) renderDlg();
  else if (el.dataset.c === 'from') { S.compose.from = el.value; $('#via').innerHTML = via(S.compose.from); placeSignature($('#read .editor'), identity(el.value), S.compose.isReply); refreshCrypto(); }
  else if (el.dataset.fmt) { applyFormat(el.dataset.fmt, el.value); el.selectedIndex = 0; }
  else if (['sign','encrypt','method'].includes(el.dataset.c) && S.compose) { S.compose[el.dataset.c] = el.type === 'checkbox' ? el.checked : el.value; refreshCrypto(); }
  else if (el.dataset.ck) guard(api('crypto_assign', el.dataset.mail, el.dataset.ck, el.value)).then(state => keysChanged(state));
  else if (el.dataset.img) guard(api('set_images', el.dataset.img, el.checked)).then(accounts => {
    if (!accounts) return renderDlg();
    S.accounts = accounts; S.body = null;
    if (msgOf(S.sel) && !S.compose) loadBody(S.sel);
  });
  else if (el.id === 'sigWho') { saveSignature(); S.sigKey = el.value; renderDlg(); }
  else if (el.dataset.f && el.tagName === 'SELECT') formInput(el);
});
/* keep pasted content as plain text */
document.addEventListener('paste', e => {
  if (!e.target.closest?.('.editor')) return;
  e.preventDefault(); document.execCommand('insertText', false, e.clipboardData.getData('text/plain'));
});
/* a message dragged from the list onto a folder of the same mailbox */
const MESSAGE = 'application/x-piesok-message';
let dragged = null;
document.addEventListener('dragstart', e => {
  const row = e.target.closest?.('.msg'); if (!row) return;
  dragged = row.dataset.id;
  e.dataTransfer.setData(MESSAGE, dragged); e.dataTransfer.effectAllowed = 'move';
});
function folderTarget(e){
  if (![...e.dataTransfer.types].includes(MESSAGE)) return null;
  const el = e.target.closest?.('.folder[data-a=folder]'), m = dragged && msgOf(dragged);
  if (!el || !m || m.draft) return null;
  const {acc, v} = el.dataset;
  return (acc === 'all' || acc === m.acc) && v !== 'drafts' && v !== 'flagged' && v !== m.folder ? el : null;
}
const markTarget = el => { for (const x of document.querySelectorAll('.folder.droptarget')) if (x !== el) x.classList.remove('droptarget'); el?.classList.add('droptarget'); };
document.addEventListener('dragenter', e => {
  const line = dragged && e.target.closest?.('.more');
  if (line && !line.dataset.open) { S.more[line.dataset.v] = true; render(); }
});
document.addEventListener('dragend', () => { dragged = null; markTarget(null); });
document.addEventListener('drop', e => {
  e.preventDefault();  // the window never opens what is dropped on it
  const folder = folderTarget(e);
  markTarget(null);
  if (folder) return void moveMsg(dragged, folder.dataset.v);
  $('.compose')?.classList.remove('dropping');
  if (takesFiles(e)) dropFiles([...e.dataTransfer.files]);
});
document.addEventListener('dragover', e => {
  e.preventDefault();
  const yes = takesFiles(e), folder = folderTarget(e);
  markTarget(folder);
  e.dataTransfer.dropEffect = folder ? 'move' : yes ? 'copy' : 'none';
  if (yes) $('.compose')?.classList.add('dropping');
});
document.addEventListener('dragleave', e => { if (!e.relatedTarget) $('.compose')?.classList.remove('dropping'); });
document.addEventListener('keydown', e => {
  if (e.ctrlKey && e.key.toLowerCase() === 'q') { e.preventDefault(); api('quit_request'); return; }
  if ($('#ask').firstChild) { if (e.key === 'Escape') $('#ask').cancel(); return; }
  if (e.key === 'Escape') { if (popupOpen()) return $('#popup').replaceChildren(); $('#menu').innerHTML = ''; if (S.dlg) closeDlg(); return; }
  if (popupOpen() || S.dlg || e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input,select,[contenteditable]')) return;
  if (e.key === 'Enter' && e.target.classList.contains('msg')) return e.target.click();
  const list = visible(), i = list.findIndex(m => m.id === S.sel);
  const go = n => { const m = list[Math.max(0, Math.min(list.length-1, n))]; if (m) openMsg(m.id).then(() => $('.msg.on')?.scrollIntoView({block:'nearest'})); };
  if (e.key === '/') { e.preventDefault(); $('#q').focus(); }
  else if (e.key === 'n') { e.preventDefault(); startCompose(); }
  else if (e.key === 'r' && S.sel && !S.compose) { e.preventDefault(); startCompose('reply'); }
  else if ((e.key === 'j' || e.key === 'ArrowDown') && !S.compose) { e.preventDefault(); go(i+1); }
  else if ((e.key === 'k' || e.key === 'ArrowUp') && !S.compose) { e.preventDefault(); go(i-1); }
  else if (e.key === 'Delete' && S.sel && !S.compose) deleteMsg(S.sel);
  else if (e.key === 'e' && S.sel && !S.compose) moveMsg(S.sel, 'archive');
  else if (e.key === 'F5') sync(true);
});
darkQ.addEventListener('change', () => render());
// a click into the message happens in its own frame: the window only notices that it lost the focus
window.addEventListener('blur', () => { $('#menu').innerHTML = ''; });

new QWebChannel(qt.webChannelTransport, async channel => {
  bridge = channel.objects.bridge;
  bridge.reply.connect(onReply);
  bridge.event.connect(onEvent);
  setState(await api('state'));
  render(); schedule();
  await api('ready');
  // first start: is there another mail program to take the settings from?
  if (!S.accounts.length) api('thunderbird_scan').then(found => {
    S.found = [...new Set(found.flatMap(p => p.accounts.map(a => a.email)))];
    render();
  }).catch(() => {});
  sync(false);
});
