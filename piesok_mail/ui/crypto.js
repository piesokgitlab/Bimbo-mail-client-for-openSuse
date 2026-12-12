/* OpenPGP and S/MIME: switches of a message being written, marks of received mail, keys. */
const METHODS = [['pgp','OpenPGP'], ['smime','S/MIME']];
const methodName = m => m === 'smime' ? 'S/MIME' : 'OpenPGP';
const fpr = id => String(id || '').match(/.{1,4}/g)?.join(' ') || '';
const myAddresses = () => [...new Set(identities().map(i => i.email.toLowerCase()))];
const defaultMethod = email => { const k = S.cryptoAssigned?.[String(email).toLowerCase()]; return k?.smime && !k?.pgp ? 'smime' : 'pgp'; };

/* a small dialog; resolves with the form when confirmed, with null when cancelled */
function askDialog(html, okLabel, check){
  return new Promise(resolve => {
    const box = $('#ask');
    box.innerHTML = `<form class="ask keys" novalidate>${html}<p class="err" role="alert"></p>
      <div class="row">${okLabel ? `<button class="btn primary">${okLabel}</button>` : ''}<button type="button" class="btn" data-cancel>${t(okLabel ? 'cancel' : 'close')}</button></div></form>`;
    const form = box.firstElementChild, done = value => { box.replaceChildren(); resolve(value); };
    box.cancel = () => done(null);
    form.querySelector('[data-cancel]').onclick = box.cancel;
    form.onsubmit = e => {
      e.preventDefault();
      const wrong = check?.(form);
      if (wrong) form.querySelector('.err').textContent = wrong; else done(form);
    };
    (form.querySelector('input:not([type=checkbox])') || form.querySelector('button')).focus();
  });
}

/* ---------- writing ---------- */
function cryptoRow(){
  const c = S.compose, box = (k, icon) => `<label class="check"><input type="checkbox" data-c="${k}" ${c[k] ? 'checked' : ''}>${icon}<span>${t(k === 'sign' ? 'signIt' : 'encryptIt')}</span></label>`;
  return `<div class="crypto">${box('sign', I.pen)}${box('encrypt', I.lock)}
      <select class="fsel" data-c="method" aria-label="${t('encryption')}">${METHODS.map(([v,l]) => `<option value="${v}" ${c.method === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <button type="button" class="btn pickbtn" data-a="attachKey">${I.clip}<span>${t('attachMyKey')}</span></button></div>
    <div id="cstate" role="status"></div>`;
}
let cryptoSeq = 0, cryptoTimer;
const refreshSoon = () => { clearTimeout(cryptoTimer); cryptoTimer = setTimeout(refreshCrypto, 400); };
async function refreshCrypto(){
  const box = $('#cstate'), c = S.compose, seq = ++cryptoSeq;
  if (!box || !c) return;
  const warn = c.secret && !c.encrypt ? `<div class="note warn">${t('confirmLeak')}</div>` : '';
  if (!c.sign && !c.encrypt) { box.innerHTML = warn; return; }
  let r;
  try { r = await api('crypto_recipients', c.method, c.from, {to:c.to, cc:c.cc, bcc:c.bcc}); }
  catch (e) { box.textContent = errText(e); return; }
  if (seq !== cryptoSeq || c !== S.compose) return;
  let html = warn;
  if (!r.ownKey) html += `<div class="note warn">${t('noOwnKey')} (${methodName(c.method)}) <button type="button" class="btn" data-a="cryptoSettings">${t('keysB')}</button></div>`;
  if (c.encrypt) {
    html += r.missing.map(m => `<div class="note warn"><b>${esc(m.email)}</b>: ${m.candidates.length ? t('confirmKey') : t('noTheirKey')}
      ${m.candidates.map(k => `<button type="button" class="btn" data-a="useKey" data-v="${esc(m.email)}" data-id="${k.id}" data-name="${esc(k.name)}">${esc(k.name)} · ${fpr(k.id).slice(-9)}</button>`).join('')}
      <button type="button" class="btn" data-a="importKey">${t('importKeyB')}</button></div>`).join('');
    html += `<div class="note">${r.missing.length ? '' : t('keysReady') + ' '}${t('subjectOpen')}</div>`;
  }
  box.innerHTML = html;
}

async function confirmKey(email, method, id, name){
  const ok = await askDialog(`<h3>${t('trustKey')}</h3><p><b>${esc(email)}</b><br>${esc(name)} · ${methodName(method)}</p>
    <p class="fp">${fpr(id)}</p><p>${t('compareFp')}</p>`, t('trustB'));
  if (!ok) return false;
  return !!(await guard(api('crypto_trust', email, method, id)));
}

/* ---------- reading ---------- */
function securityBar(sec){
  if (!sec) return '';
  const bar = (cls, icon, text, extra = '') => `<div class="secbar ${cls}">${icon}<span>${text}</span>${extra}</div>`;
  if (sec.error) return bar('bad', I.lock, t(sec.encrypted ? 'cannotDecrypt' : 'damaged'), `<button class="btn" data-a="retryBody">${t('retry')}</button>`);
  let out = sec.encrypted ? bar('good', I.lock, `${t('encrypted')} (${methodName(sec.method)})`) : '';
  const s = sec.signature;
  if (!s) return out;
  const [cls, key] = {valid:['good','sigValid'], unverified:['warn','sigUnverified'], unknown:['warn','sigUnknown'], expired:['warn','sigExpired'],
    mismatch:['bad','sigMismatch'], bad:['bad','sigBad']}[s.status] || ['bad','sigBad'];
  return out + bar(cls, I.pen, `${t(key)}${s.name ? ` · ${esc(s.name)}` : ''}${s.id ? `<small class="fp">${fpr(s.id)}</small>` : ''}`,
    s.status === 'unverified' ? `<button class="btn" data-a="trustSigner">${t('trustB')}</button>` : '');
}
const isKeyFile = name => /\.(asc|pgp|gpg|cer|crt|pem|der)$/i.test(name) && !/^(signature|encrypted)\.asc$/i.test(name);

/* ---------- importing and keys ---------- */
async function importFlow(token, password = ''){
  let info;
  try { info = await api('crypto_inspect', token, password); }
  catch (e) {
    if (e.code !== 'needpass' && e.code !== 'badpass') { api('drop_stash', token); return toast(errText(e)); }
    const form = await askDialog(`<h3>${t('importKeyB')}</h3><label>${t('filePass')}<input class="in" type="password" name="p" autocomplete="off"></label>${e.code === 'badpass' ? `<p class="err">${t('e_badpass')}</p>` : ''}`, t('insert'));
    return form ? importFlow(token, form.elements.p.value) : api('drop_stash', token);
  }
  const mine = myAddresses();
  const entries = info.entries.map((e, n) => {
    const others = e.emails.filter(a => !mine.includes(a));
    return `<div class="keycard"><b>${esc(e.name)}</b><small>${esc(e.emails.join(', '))}${e.expires ? ` · ${t('expires')} ${esc(e.expires)}` : ''}</small><small class="fp">${e.fingerprint}</small>
      ${e.secret ? `<div class="note warn">${t('isPrivate')}</div>` : ''}
      ${e.replaces.length ? `<div class="note warn">${t('replacesKey')} ${esc(e.replaces.join(', '))}</div>` : ''}
      ${!e.secret && others.length ? `<label class="check"><input type="checkbox" name="t${n}"><span>${t('useFor')} ${esc(others.join(', '))}</span></label>` : ''}</div>`;
  }).join('');
  const form = await askDialog(`<h3>${t('importKeyB')} (${methodName(info.method)})</h3>${entries}<p>${info.secret ? '' : t('compareFp')}</p>`, t('impKeyOk'));
  if (!form) return api('drop_stash', token);
  const confirmed = {};
  info.entries.forEach((e, n) => { if (form.elements['t'+n]?.checked) confirmed[e.id] = e.emails; });
  const r = await guard(api('crypto_import', token, password, confirmed));
  if (r) { toast(`${t('keysImported')}: ${r.count}`); await keysChanged(r.state); }
}
async function keysChanged(state){
  S.ck = state || await guard(api('crypto_state'));
  if (!S.ck) return;  // rendering again would only ask again
  S.cryptoAssigned = S.ck.assigned;
  if (S.dlg === 'encryption') renderDlg();
  refreshCrypto();
}

function dlgCrypto(){
  const k = S.ck;
  if (!k) { keysChanged(); return title(t('encryption')) + `<p>${t('loading')}</p>`; }
  const pick = (email, method) => {
    const current = k.assigned[email]?.[method] || '';
    return `<label>${methodName(method)}<select class="in" data-ck="${method}" data-mail="${esc(email)}"><option value="">${t('noKey')}</option>
      ${k.own[method].map(x => `<option value="${x.id}" ${x.id === current ? 'selected' : ''}>${esc(x.name)} · ${fpr(x.id).slice(-9)}</option>`).join('')}</select></label>`;
  };
  const card = (method, x) => `<div class="acc-card"><div class="grow"><b>${esc(x.name)}</b> <span class="proto">${methodName(method)}</span>
      <small>${esc(x.emails.join(', '))}${x.expires ? ` · ${t('expires')} ${esc(x.expires)}` : ''}</small><small class="fp">${fpr(x.id)}</small></div>
      <button class="btn" data-a="exportKey" data-v="${method}" data-id="${x.id}">${t('exportPub')}</button>
      <button class="btn" data-a="backupKey" data-v="${method}" data-id="${x.id}">${t('backupKey')}</button></div>`;
  const trusted = Object.entries(k.trusted).flatMap(([email, keys]) => Object.entries(keys).map(([method, id]) =>
    `<div class="acc-card"><div class="grow"><b>${esc(email)}</b> <span class="proto">${methodName(method)}</span><small class="fp">${fpr(id)}</small></div>
     <button class="btn danger" data-a="distrust" data-v="${esc(email)}" data-id="${method}">${t('distrust')}</button></div>`)).join('');
  return title(t('encryption'), `<button class="btn" data-a="importKey">${t('importKeyB')}</button>`) +
    `<p class="al-d">${t('cryptoD')}</p>
    ${myAddresses().map(email => `<h4 class="al-h">${esc(email)}</h4><div class="form">${pick(email, 'pgp')}${pick(email, 'smime')}</div>`).join('') || `<p>${t('noAccounts')}</p>`}
    <div class="row"><button class="btn primary" data-a="newKey" data-v="pgp">${t('newPgp')}</button><button class="btn" data-a="newKey" data-v="smime">${t('newSmime')}</button></div>
    <h4 class="al-h">${t('myKeys')}</h4>${[...k.own.pgp.map(x => card('pgp', x)), ...k.own.smime.map(x => card('smime', x))].join('') || `<p>${t('noKey')}</p>`}
    <h4 class="al-h">${t('theirKeys')}</h4>${trusted || `<p>${t('noneYet')}</p>`}
    <div class="note">${t('keysNote')}</div>`;
}

async function newKey(method){
  const mine = myAddresses();
  if (!mine.length) return toast(t('noAccounts'));
  const form = await askDialog(`<h3>${t(method === 'pgp' ? 'newPgp' : 'newSmime')}</h3><label>${t('name')}<input class="in" name="n" value="${esc(S.accounts[0].name)}"></label>
    <p>${t('keyFor')}</p>${mine.map((e, i) => `<label class="check"><input type="checkbox" name="e" value="${esc(e)}" ${i ? '' : 'checked'}><span>${esc(e)}</span></label>`).join('')}
    ${method === 'pgp' ? `<label>${t('algo')}<select class="in" name="a"><option value="modern">Ed25519 (${t('recommended')})</option><option value="rsa">RSA 3072</option></select></label><p>${t('passWindow')}</p>` : `<p>${t('selfSigned')}</p>`}`,
    t('create'), f => f.querySelector('[name=e]:checked') ? '' : t('pickAddress'));
  if (!form) return;
  const emails = [...form.querySelectorAll('[name=e]:checked')].map(x => x.value);
  toast(t('creatingKey'));
  const state = await guard(api('crypto_generate', method, form.elements.n.value, emails, form.elements.a?.value || 'modern'));
  if (state) { await keysChanged(state); toast(t('keyCreated')); }
}
async function saveKey(method, id, secret){
  let password = '';
  if (secret && method === 'smime') {
    const form = await askDialog(`<h3>${t('backupKey')}</h3><label>${t('phrase')}<input class="in" type="password" name="p" autocomplete="new-password"></label><label>${t('phraseAgain')}<input class="in" type="password" name="q" autocomplete="new-password"></label>`,
      t('save'), f => f.elements.p.value.length < 8 ? t('e_shortpass') : f.elements.p.value !== f.elements.q.value ? t('noMatch') : '');
    if (!form) return;
    password = form.elements.p.value;
  }
  const file = await guard(api('crypto_export', method, id, secret, password));
  if (file && await guard(api('save_key_file', file.token))) toast(t('keySaved'));
}

const CRYPTO_ACTIONS = {
  cryptoSettings:async () => { if (await keepDraft()) { render(); openDlg('encryption'); } },
  importKey:async () => { const token = await guard(api('pick_key_file')); if (token) await importFlow(token); },
  importAtt:async el => { const token = await guard(api('crypto_from_attachment', S.sel, Number(el.dataset.v))); if (token) await importFlow(token); },
  useKey:async el => { if (await confirmKey(el.dataset.v, S.compose.method, el.dataset.id, el.dataset.name)) await keysChanged(); },
  attachKey:async () => {
    const c = S.compose, file = await guard(api('crypto_attach_key', c.method, c.from));
    if (file && S.compose === c) { c.files.push(file); $('#files').innerHTML = fileChips(); }
  },
  trustSigner:async () => {
    const m = msgOf(S.sel), sec = S.body?.security;
    if (m && sec?.signature && await confirmKey(m.addr.toLowerCase(), sec.method, sec.signature.id, sec.signature.name)) { S.body = null; loadBody(m.id); }
  },
  retryBody:() => { const id = S.sel; S.body = null; loadBody(id); },
  newKey:el => newKey(el.dataset.v),
  exportKey:el => saveKey(el.dataset.v, el.dataset.id, false),
  backupKey:el => saveKey(el.dataset.v, el.dataset.id, true),
  distrust:async el => { const state = await guard(api('crypto_trust', el.dataset.v, el.dataset.id, '')); if (state) await keysChanged(state); },
};
