/* Settings dialog: accounts, rules, appearance, language, export/import, folders. */
const secName = s => s === 'ssl' ? 'SSL/TLS' : s === 'starttls' ? 'STARTTLS' : '⚠';
function openDlg(tab, form=null){ if (tab === 'encryption') S.ck = null; S.dlg = tab; S.form = form; S.rule = null; $('#menu').innerHTML = ''; renderDlg(); }
function closeDlg(){ if (S.form?.waiting) api('oauth_cancel'); S.dlg = S.form = S.rule = S.tb = S.tbDone = null; $('#overlay').innerHTML = ''; }
function renderDlg(){
  if (!S.dlg) return;
  const nav = [['accounts',I.mail,'accounts'],['signatures',I.pen,'signatures'],['images',I.image,'images'],['encryption',I.lock,'encryption'],['rules',I.list,'rules'],['appearance',I.sun,'appearance'],['language',I.people,'language'],['backup',I.archive,'backup']];
  const body = S.form ? accountForm() : S.rule ? ruleForm() : {accounts:dlgAccounts, signatures:dlgSignatures, images:dlgImages, encryption:dlgCrypto, rules:dlgRules, appearance:dlgLook, language:dlgLang, backup:dlgBackup}[S.dlg]();
  const top = $('.d-main')?.scrollTop;
  $('#overlay').innerHTML = `<div class="dialog" role="dialog" aria-modal="true"><div class="d-nav"><h3>${t('settings')}</h3>
    ${nav.map(([k,i,l]) => `<button class="folder ${S.dlg === k ? 'on' : ''}" data-a="dlgTab" data-v="${k}">${i}<span>${t(l)}</span></button>`).join('')}</div>
    <div class="d-main">${body}</div></div>`;
  if (top) $('.d-main').scrollTop = top;
  if (S.dlg === 'signatures' && $('#sig')) $('#sig').innerHTML = identity(S.sigKey).signature;
}
const title = (text, extra='') => `<div class="d-title"><h2>${text}</h2><div style="display:flex;gap:8px">${extra}<button class="btn" data-a="closeDlg" aria-label="close">${I.x}</button></div></div>`;

const dlgAccounts = () => title(t('accounts'), `<button class="btn primary" data-a="addAccount">+ ${t('addAccount')}</button>`) + S.accounts.map(a =>
  `<div class="acc-card">${avatar(a.label)}<div class="grow"><b>${esc(a.label)}</b> <span class="proto">${a.protocol.toUpperCase()}</span><small>${esc(a.email)}</small>
   ${a.aliases.map(x => `<small>↳ ${t('alias')}: ${esc(x.name)} &lt;${esc(x.email)}&gt;</small>`).join('')}
   <small>${esc(a.incoming.host)}:${a.incoming.port} ${secName(a.incoming.security)} · ${esc(a.outgoing.host)}:${a.outgoing.port} ${secName(a.outgoing.security)}</small></div>
   <button class="btn" data-a="editAccount" data-id="${a.id}">${t('edit')}</button><button class="btn danger" data-a="removeAccount" data-id="${a.id}" title="${t('remove')}">${I.trash}</button></div>`).join('');
const seg = (key, opts) => `<div class="seg">${opts.map(([v,l]) => `<button class="${S.prefs[key] === v ? 'on' : ''}" data-a="pref" data-k="${key}" data-v="${v}">${l}</button>`).join('')}</div>`;
const PALS = {aurora:'#4f46e5,#ec4899', ocean:'#0369e3,#06c3b0', sunset:'#e0325c,#f7a81b', emerald:'#047857,#65b815', berry:'#be185d,#7c3aed'};
const dlgLook = () => title(t('appearance')) +
  `<div class="opt"><b>${t('theme')}</b>${seg('theme', THEMES.map(v => [v, t(v)]))}</div>
   <div class="opt"><b>${t('colors')}</b><div style="display:flex;gap:12px">${Object.entries(PALS).map(([k,g]) => `<button class="swatch ${S.prefs.palette === k ? 'on' : ''}" style="--grad-own:linear-gradient(135deg,${g});background:linear-gradient(135deg,${g})" data-a="pref" data-k="palette" data-v="${k}" title="${k}"></button>`).join('')}</div></div>
   <div class="opt"><b>${t('density')}</b>${seg('density', [['comfy',t('comfy')],['compact',t('compact')]])}</div>
   <div class="opt"><b>${t('pane')}</b>${seg('pane', [['right',t('right')],['bottom',t('bottom')]])}</div>
   <div class="opt"><b>${t('onclose')}</b>${seg('onclose', [['tray',t('toTray')],['quit',t('toQuit')]])}</div>
   <div class="opt"><b>${t('interval')}</b>${seg('interval', [['0',t('never')],['1','1 '+t('min')],['5','5 '+t('min')],['15','15 '+t('min')]])}</div>`;
const dlgLang = () => title(t('language')) + seg('lang', [['en','English'],['sk','Slovenčina']]);
const dlgBackup = () => title(t('backup')) +
  `<h3>${t('expT')}</h3><p>${t('expD')}</p><label class="check"><input type="checkbox" id="enc">${t('encrypt')}</label>
   <input class="in" type="password" id="phrase" placeholder="${t('phrase')}" autocomplete="new-password" style="max-width:340px">
   <label class="check"><input type="checkbox" id="withpw">${t('withPw')}</label>
   <div class="note">${t('noPw')}</div><button class="btn primary" data-a="export">${t('expB')}</button>
   <h3 style="margin-top:28px">${t('impT')}</h3><p>${t('impD')}</p><div class="row"><button class="btn" data-a="import">${t('impB')}</button></div>` + tbSection();

/* ---------- import from Thunderbird ---------- */
function tbSection(){
  const check = (key, label, count) => `<label class="check"><input type="checkbox" data-tb="${key}" ${count ? 'checked' : 'disabled'}>${label}</label>`;
  const profile = p => {
    const fresh = p.accounts.filter(a => !a.exists).length;
    const own = [...new Set([...S.accounts, ...p.accounts].map(a => a.email))];
    return `<div class="acc-card tb"><div class="grow"><b>${esc(p.name)}</b>
      ${p.accounts.map(a => `<small>${esc(a.email)} · ${a.protocol.toUpperCase()}${a.exists ? ' · ' + t('tbExists') : ''}${a.oauth ? ' · ' + t('tbOauth') : ''}</small>`).join('')}
      ${check('accounts', `${t('tbAccounts')} (${fresh})`, fresh)}
      ${check('contacts', `${t('people')} (${p.contacts})`, p.contacts)}
      ${check('filters', `${t('rules')} (${p.filters})`, p.filters)}
      ${check('mail', `${t('tbMail')} (${p.folders} · ${esc(p.localSize)})`, p.folders)}
      ${p.folders && own.length ? `<label class="check"><span>${t('tbLocalTo')}</span><select class="in">${own.map(e => `<option>${esc(e)}</option>`).join('')}</select></label>` : ''}
      ${p.maildir ? `<small>${t('tbMaildir')}</small>` : ''}
      <div class="row"><button class="btn primary" data-a="tbImport" data-v="${p.index}">${t('tbImportB')}</button></div></div></div>`;
  };
  const r = S.tbDone, lines = !r ? [] : [
    `${t('imported')}: ${r.accounts}`, `${t('tbContactsDone')}: ${r.contacts}`, `${t('tbRulesDone')}: ${r.rules}`, `${t('tbMailDone')}: ${r.messages}`,
    r.accounts > r.signin.length ? t('tbPasswords') : '', r.signin.length ? `${t(S.msReady ? 'tbSignin' : 'msNotReady')}: ${r.signin.join(', ')}` : '', r.oauth.length ? `${t('tbOauthDone')}: ${r.oauth.join(', ')}` : '',
    r.smtpUser.length ? `${t('tbSmtpUser')}: ${r.smtpUser.join(', ')}` : '', r.skippedRules ? `${t('tbSkipped')}: ${r.skippedRules}` : '',
    r.older ? `${t('tbOlder')}: ${r.older}` : '', r.failed ? `${t('tbFailed')}: ${r.failed}` : '', r.noAccount ? t('tbNoAccount') : ''];
  return `<h3 style="margin-top:28px" id="tb">${t('tbT')}</h3><p>${t('tbD')}</p>
    <div class="row"><button class="btn" data-a="tbScan">${t('tbFind')}</button><button class="btn" data-a="tbPick">${t('tbFolder')}</button></div>
    ${S.tb ? S.tb.map(profile).join('') || `<p>${t('tbNone')}</p>` : ''}
    ${lines.length ? `<div class="note">${lines.filter(Boolean).map(esc).join('<br>')}</div>` : ''}`;
}

/* ---------- signatures ---------- */
function dlgSignatures(){
  const all = identities();
  if (!all.length) return title(t('signatures')) + `<p>${t('noAccounts')}</p>`;
  if (!identity(S.sigKey)) S.sigKey = all[0].key;
  return title(t('signatures')) + `<p class="al-d">${t('sigD')}</p>
    <label class="check"><span>${t('from')}</span><select class="in" id="sigWho">${all.map(i => `<option value="${esc(i.key)}" ${i.key === S.sigKey ? 'selected' : ''}>${esc(fullAddr(i))}</option>`).join('')}</select></label>
    ${toolbar()}<div class="editor sig" id="sig" contenteditable="true" dir="auto" aria-label="${t('signatures')}"></div>
    <label class="check"><input type="checkbox" id="sigReply" ${identity(S.sigKey).sigReply ? 'checked' : ''}>${t('sigReplies')}</label>
    <div class="row"><button class="btn primary" data-a="saveSig">${t('save')}</button></div>`;
}
async function saveSignature(){
  const box = $('#sig');
  if (!box || !identity(S.sigKey)) return false;
  const html = box.textContent.trim() || box.querySelector('hr,img') ? box.innerHTML : '';
  const accounts = await guard(api('set_signature', S.sigKey, html, $('#sigReply').checked));
  if (!accounts) return false;
  S.accounts = accounts;
  return true;
}

/* ---------- remote images, one switch per mailbox (its aliases follow) ---------- */
const dlgImages = () => title(t('images')) + `<p class="al-d">${t('imagesD')}</p>` +
  (S.accounts.map(a => `<label class="acc-card"><input type="checkbox" class="sw" data-img="${a.id}" ${a.autoImages ? 'checked' : ''}>
    <div class="grow"><b>${esc(a.label)}</b><small>${esc(a.email)}</small>${a.aliases.map(x => `<small>↳ ${t('alias')}: ${esc(x.email)}</small>`).join('')}</div></label>`).join('')
    || `<p>${t('noAccounts')}</p>`) + `<div class="note">${t('imagesNote')}</div>`;

/* ---------- account form ---------- */
/* the first colour no other mailbox has */
const freeColor = own => PALETTE.find(c => !S.accounts.some(a => a.id !== own && a.color.toLowerCase() === c)) || PALETTE[S.accounts.length % PALETTE.length];
const colorRow = f => `<div class="wide colour-row"><span>${t('accColour')}</span><div class="acolours">
  ${PALETTE.map(c => `<button type="button" class="${f.color.toLowerCase() === c ? 'on' : ''}" style="background:${c}" data-a="accColour" data-v="${c}" title="${c}" aria-label="${c}"></button>`).join('')}
  <input type="color" data-f="color" value="${esc(f.color)}" title="${t('colourOwn')}" aria-label="${t('colourOwn')}">
  <button type="button" class="btn" data-a="accColour" data-v="">${t('colourAuto')}</button></div></div>`;
function blankForm(provider='websupport', keep={}){
  const p = PRESETS[provider], protocol = p[keep.protocol] ? keep.protocol : 'imap', srv = a => ({host:a[0], security:a[1], port:a[2]});
  return Object.assign({id:'', provider, email:'', label:p.name, name:'', user:'', protocol, color:freeColor(), aliases:[], folders:[],
    incoming:srv(p[protocol]), outgoing:srv(p.smtp), signature:'', sigReply:false, pass:'', isNew:true, advanced:false}, keep);
}
function setProvider(k){
  const f = S.form;
  const keep = {id:f.id, color:f.color, isNew:f.isNew, name:f.name, email:f.email, user:f.user, protocol:f.protocol, aliases:f.aliases, folders:f.folders, signature:f.signature, sigReply:f.sigReply, pass:f.pass, advanced:f.advanced};
  if (f.label && f.label !== PRESETS[f.provider]?.name) keep.label = f.label;
  if (k === 'icloud' && keep.user === keep.email && !/@(icloud|me|mac)\.com$/i.test(keep.email)) keep.user = '';
  S.form = blankForm(k, keep); S.form.protocol = PRESETS[k][keep.protocol] ? keep.protocol : 'imap'; renderDlg();
}
const MS_HOME = /@(outlook|hotmail|live|msn)\.[a-z.]+$/i;  // personal addresses; companies send through another server
const msUnsupported = f => !S.msReady && (f.provider === 'microsoft' || MS_HOME.test(f.email));
// offered only when sign-in can work, or for a mailbox which already is of this kind
const providers = f => Object.entries(PRESETS).filter(([k]) => k !== 'microsoft' || S.msReady || f.provider === 'microsoft');
function detectProvider(){
  const f = S.form;
  if (f.isNew && f.provider !== 'icloud' && /@(icloud|me|mac)\.com$/i.test(f.email)) { setProvider('icloud'); $('[data-f=pass]')?.focus(); }
  if (S.msReady && f.isNew && f.provider !== 'microsoft' && MS_HOME.test(f.email)) setProvider('microsoft');
  // without an application ID there is no sign-in: say so as soon as such an address is typed
  const note = $('#msNote'); if (note) note.hidden = !msUnsupported(S.form);
  if (S.form.provider === 'microsoft' && /^(smtp-mail\.outlook|smtp\.office365)\.com$/.test(S.form.outgoing.host)) {
    const host = MS_HOME.test(S.form.email) ? 'smtp-mail.outlook.com' : 'smtp.office365.com';
    if (S.form.outgoing.host !== host) { S.form.outgoing.host = host; renderDlg(); }
  }
  if (f.isNew && f.provider !== 'gmail' && /@(gmail|googlemail)\.com$/i.test(f.email)) { setProvider('gmail'); $('[data-f=pass]')?.focus(); }
}
function accountForm(){
  const f = S.form, p = PRESETS[f.provider] || PRESETS.custom, open = f.advanced || f.provider === 'custom';
  const val = path => path.split('.').reduce((o,k) => o[k], f) ?? '';
  const inp = (path, label, type='text', cls='', ph='') => `<label class="${cls}">${label}<input class="in" type="${type}" data-f="${path}" value="${esc(val(path))}" placeholder="${ph}" autocomplete="${type === 'password' ? 'new-password' : 'off'}"></label>`;
  const sel = (path, opts) => `<select class="in" data-f="${path}">${opts.map(([v,l]) => `<option value="${v}" ${val(path) === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  const srv = k => `<div class="srv"><label>${t('server')}<input class="in" data-f="${k}.host" value="${esc(f[k].host)}"></label><label>${t('security')}${sel(k+'.security', [['ssl','SSL/TLS'],['starttls','STARTTLS'],['none',t('none')]])}</label><label>${t('port')}<input class="in" type="number" min="1" max="65535" data-f="${k}.port" value="${esc(f[k].port)}"></label></div>`;
  const line = (k, proto) => `${proto} ${esc(f[k].host)}:${f[k].port} ${secName(f[k].security)}`;
  return title(f.isNew ? t('addAccount') : esc(f.label)) +
    `<div class="form">
      <label class="wide">${t('provider')}<span class="pick"><i style="background:${esc(f.color)}"></i>${sel('provider', providers(f).map(([k,v]) => [k, v.name || t('manual')]))}</span></label>
      <div class="note warn wide" id="msNote" ${msUnsupported(f) ? '' : 'hidden'}>${t('msNotReady')}</div>
      ${p.hint && (f.provider !== 'microsoft' || S.msReady) ? `<div class="note wide">${t(p.hint)}</div>` : ''}${appPasswordGuide(f)}
      ${inp('email',t(f.provider === 'icloud' ? 'icEmail' : 'login'),'email')}${f.provider === 'microsoft' ? signInBox() : inp('pass', ['gmail','icloud'].includes(f.provider) ? t('appPass') : t('pass'), 'password', '', f.isNew ? '' : t('passKeep'))}
      ${f.provider === 'icloud' ? inp('user', t('icUser'), 'email', 'wide', 'meno@icloud.com') : ''}
      ${f.provider === 'icloud' && f.user && !/@(icloud|me|mac)\.com$/i.test(f.user) ? `<div class="note warn wide">${t('icWrong')}</div>` : ''}
      ${inp('name',t('name'))}${inp('label',t('label'))}
      ${colorRow(f)}
    </div>
    ${f.provider === 'custom' ? '' : `<div class="auto">${I.check}<div><b>${t('autoSet')}</b><small>${line('incoming', f.protocol.toUpperCase())}<br>${line('outgoing', 'SMTP')}</small></div>
      <button class="btn" data-a="advanced">${open ? t('hideAdv') : t('showAdv')}</button></div>`}
    ${open ? `<div class="form">
      <label class="wide">${t('protocol')}${sel('protocol', f.provider === 'icloud' ? [['imap','IMAP']] : [['imap','IMAP'],['pop3','POP3']])}</label>
      <h4>${t('incoming')}</h4>${srv('incoming')}<h4>${t('outgoing')}</h4>${srv('outgoing')}
      ${f.provider === 'icloud' ? '' : inp('user',t('user'),'text','wide')}</div>` : ''}
    <h4 class="al-h">${t('aliases')}</h4><p class="al-d">${t('aliasD')}</p>
    ${f.aliases.map((x,n) => `<div class="al-row">${inp(`aliases.${n}.name`,t('aliasName'))}${inp(`aliases.${n}.email`,t('email'),'email')}<button class="btn danger" data-a="removeAlias" data-v="${n}" title="${t('remove')}">${I.trash}</button></div>`).join('')}
    <button class="btn" data-a="addAlias">+ ${t('addAlias')}</button>
    ${f.provider === 'gmail' && f.aliases.length ? `<div class="note warn">${t('aliasGM')}</div>` : ''}
    ${[f.incoming, f.outgoing].some(s => s.security === 'none') ? `<div class="note warn">${t('plainWarn')}</div>` : ''}
    <div class="note">${t('passStore')}</div>
    <div class="row"><button class="btn primary" data-a="saveAccount">${t('save')}</button><button class="btn" data-a="test">${t('test')}</button><button class="btn" data-a="cancelForm">${t('cancel')}</button></div>`;
}
/* how to get the password Gmail and iCloud want instead of the usual one */
function appPasswordGuide(f){
  const steps = {gmail:['gm1','gm2','gm3','gm4'], icloud:['ic1','ic2','ic3','ic4','ic5','ic6','ic7']}[f.provider];
  if (!steps) return '';
  return `<details class="guide wide" ${f.isNew ? 'open' : ''}><summary>${t(f.provider === 'gmail' ? 'gmGuide' : 'icGuide')}</summary>
    <ol>${steps.map(k => `<li>${t(k)}</li>`).join('')}</ol>
    <button type="button" class="btn" data-a="openHelp" data-v="${f.provider}">${t(f.provider === 'gmail' ? 'gmOpen' : 'icOpen')}</button></details>`;
}
function signInBox(){
  const f = S.form;
  if (!S.msReady) return '';  // the note above says why
  const done = f.signed && f.signed === f.email.toLowerCase();
  return `<div class="wide"><div class="row">${f.waiting
    ? `<span>${t('msWaiting')}</span><button class="btn" data-a="msCancel">${t('cancel')}</button>`
    : `<button class="btn primary" data-a="msSignIn">${t(done || !f.isNew ? 'msAgain' : 'msSignIn')}</button>${done ? `<b>${I.check} ${t('msDone')}</b>` : ''}`}</div></div>`;
}
function formInput(el){
  const f = S.form, path = el.dataset.f.split('.'), key = path.pop(), obj = path.reduce((o,k) => o[k], f);
  if (el.dataset.f === 'provider') return setProvider(el.value);
  const before = f.email;
  obj[key] = el.value;
  if (el.dataset.f === 'email' && (f.user === before || !f.user) && (f.provider !== 'icloud' || /@(icloud|me|mac)\.com$/i.test(el.value))) { f.user = el.value; const u = $('[data-f=user]'); if (u) u.value = el.value; }
  if (el.tagName !== 'SELECT') return;
  if (key === 'security') obj.port = PORTS[path[0] === 'outgoing' ? 'smtp' : f.protocol][el.value];
  if (key === 'protocol') { const [host, security, port] = PRESETS[f.provider][el.value]; f.incoming = {host:host || f.incoming.host, security, port}; }
  renderDlg();
}
/* what gets sent to the application: the form without the password and UI flags */
function formAccount(){
  const {pass, isNew, advanced, signed, waiting, ...a} = S.form;
  a.auth = a.provider === 'microsoft' ? 'microsoft' : 'password';
  a.aliases = a.aliases.filter(x => x.name || x.email);
  if (!a.id) a.id = S.form.id = 'a' + Math.random().toString(16).slice(2,14);
  if (!a.user) a.user = a.email;
  return a;
}
const aliasesValid = () => S.form.aliases.every(x => (!x.name && !x.email) || isMail(x.email));

/* ---------- rules ---------- */
const R_FIELDS = ['from','to','subject','body','attach'];
const R_OPS = ['contains','notContains','equals'];
const fieldName = f => t({from:'from', to:'to', subject:'subject', body:'bodyF', attach:'hasAtt'}[f]);
const ruleSummary = r => {
  const a = r.actions;
  const when = r.conds.map(c => c.field === 'attach' ? fieldName(c.field) : `${fieldName(c.field)} ${t(c.op)} „${c.value}“`).join(r.match === 'any' ? ` ${t('or')} ` : ` ${t('and')} `);
  const then = [a.move && `${t('move')}: ${folderName(a.move)}`, a.tag && `${t('tagA')}: ${a.tag}`, a.read && t('markRead'), a.flag && t('flag'), a.pin && t('pin')].filter(Boolean).join(', ');
  return `${when} → ${then}`;
};
function dlgRules(){
  return title(t('rules'), `<button class="btn primary" data-a="newRule">+ ${t('newRule')}</button>`) + `<p class="al-d">${t('rulesD')}</p>` +
    S.rules.map((r,n) => `<div class="acc-card"><input type="checkbox" class="sw" data-a="toggleRule" data-v="${n}" ${r.on ? 'checked' : ''} aria-label="${esc(r.name)}">
      <div class="grow"><b>${esc(r.name)}</b><small>${esc(accOf(r.acc)?.label || t('allAccounts'))} · ${esc(ruleSummary(r))}</small></div>
      <button class="btn" data-a="ruleUp" data-v="${n}" ${n ? '' : 'disabled'} title="${t('moveUp')}">↑</button>
      <button class="btn" data-a="editRule" data-v="${n}">${t('edit')}</button><button class="btn danger" data-a="removeRule" data-v="${n}" title="${t('remove')}">${I.trash}</button></div>`).join('') +
    (S.rules.length ? `<div class="row"><button class="btn" data-a="runRules">${t('runNow')}</button></div>` : `<p>${t('noRules')}</p>`);
}
function ruleForm(){
  const r = S.rule, val = p => p.split('.').reduce((o,k) => o[k], r);
  const sel = (path, opts) => `<select class="in" data-r="${path}">${opts.map(([v,l]) => `<option value="${esc(v)}" ${val(path) === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  const text = (path, ph='') => `<input class="in" data-r="${path}" value="${esc(val(path))}" placeholder="${ph}" autocomplete="off">`;
  const box = (path, label) => `<label class="check"><input type="checkbox" data-r="${path}" ${val(path) ? 'checked' : ''}>${label}</label>`;
  const custom = [...new Set([...customFolders(r.acc), ...(isCustom(r.actions.move) ? [r.actions.move.slice(1)] : [])])];
  return title(r.isNew ? t('newRule') : esc(r.name)) +
    `<div class="form"><label>${t('ruleName')}${text('name')}</label><label>${t('appliesTo')}${sel('acc', [['all',t('allAccounts')], ...S.accounts.map(a => [a.id, `${a.label} · ${a.email}`])])}</label>
      <label class="wide">${t('matchWhen')}${sel('match', [['all',t('matchAll')],['any',t('matchAny')]])}</label></div>
    <h4 class="al-h">${t('conditions')}</h4>
    ${r.conds.map((c,n) => `<div class="cond">${sel(`conds.${n}.field`, R_FIELDS.map(f => [f, fieldName(f)]))}${c.field === 'attach' ? '<span></span><span></span>' : sel(`conds.${n}.op`, R_OPS.map(o => [o, t(o)])) + text(`conds.${n}.value`, t('value'))}<button class="btn danger" data-a="removeCond" data-v="${n}" ${r.conds.length > 1 ? '' : 'disabled'} title="${t('remove')}">${I.trash}</button></div>`).join('')}
    <button class="btn" data-a="addCond">+ ${t('addCond')}</button>
    <h4 class="al-h">${t('actionsH')}</h4>
    <div class="form"><label>${t('move')}${sel('actions.move', [['',t('dontMove')], ...['archive','junk','trash'].map(f => [f, t(f)]), ...custom.map(n => ['@'+n, n]), ['__new', '+ ' + t('newFolder') + '…']])}</label>
      <label>${t('tagA')}${text('actions.tag', t('tagPh'))}</label></div>
    ${box('actions.read', t('markRead'))}${box('actions.flag', t('flag'))}${box('actions.pin', t('pin'))}${box('stop', t('stopR'))}
    <div class="row"><button class="btn primary" data-a="saveRule">${t('save')}</button><button class="btn" data-a="cancelRule">${t('cancel')}</button></div>`;
}
const blankRule = (from='') => ({id:'', isNew:true, name:from, on:true, acc:'all', match:'all', stop:false, conds:[{field:from ? 'from' : 'subject', op:'contains', value:from}], actions:{move:'', read:false, flag:false, pin:false, tag:''}});
function ruleInput(el){
  const path = el.dataset.r.split('.'), key = path.pop();
  if (el.value === '__new') {
    const rule = S.rule;
    return askFolder({acc:rule.acc, allowAll:rule.acc === 'all', onDone:id => { rule.actions.move = id; renderDlg(); }, onCancel:renderDlg});
  }
  path.reduce((o,k) => o[k], S.rule)[key] = el.type === 'checkbox' ? el.checked : el.value;
  if (el.tagName === 'SELECT') renderDlg();
}
function openRule(rule){ openDlg('rules'); S.rule = rule; renderDlg(); }
async function saveRules(){ S.rules = await api('save_rules', S.rules); }

/* ---------- folders ---------- */
const isCustom = f => typeof f === 'string' && f[0] === '@';
const folderName = f => isCustom(f) ? f.slice(1) : t(f);
const folderIcon = f => isCustom(f) ? I.folder : I[f];
const customFolders = acc => [...new Set((acc === 'all' ? S.accounts : [accOf(acc)].filter(Boolean)).flatMap(a => a.folders))];
function askFolder({acc, allowAll=false, onDone, onCancel}){
  const box = $('#ask');
  box.innerHTML = `<form class="ask" novalidate><h3>${t('newFolder')}</h3>
    <label>${t('folderName')}<input class="in" name="n" maxlength="60" autocomplete="off"></label>
    <label>${t('appliesTo')}<select class="in" name="a">${allowAll ? `<option value="all">${t('allAccounts')}</option>` : ''}${S.accounts.map(a => `<option value="${a.id}" ${a.id === acc ? 'selected' : ''}>${esc(a.label)} · ${esc(a.email)}</option>`).join('')}</select></label>
    <p class="err" role="alert"></p>
    <div class="row"><button class="btn primary">${t('create')}</button><button type="button" class="btn">${t('cancel')}</button></div></form>`;
  const form = box.firstElementChild;
  const close = () => box.replaceChildren();
  box.cancel = () => { close(); onCancel?.(); };
  form.querySelector('[type=button]').onclick = box.cancel;
  form.onsubmit = async e => {
    e.preventDefault();
    const name = form.elements.n.value.trim(), target = form.elements.a.value, btn = form.querySelector('.primary');
    if (!name) return;
    btn.disabled = true;
    try {
      let folder;
      for (const a of target === 'all' ? S.accounts : [accOf(target)]) {
        const r = await api('create_folder', a.id, name);
        folder = r.folder; S.accounts = r.accounts;
      }
      close(); render(); onDone(folder, target);
    } catch (err) { btn.disabled = false; form.querySelector('.err').textContent = errText(err); }
  };
  form.elements.n.focus();
}
