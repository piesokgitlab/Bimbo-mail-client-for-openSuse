/* Rich text editor used for messages and signatures. */
const FONTS = [['', 'fDefault'], ['Arial, Helvetica, sans-serif', 'Arial'], ['Verdana, Geneva, sans-serif', 'Verdana'], ['Tahoma, Geneva, sans-serif', 'Tahoma'],
  ['"Trebuchet MS", Helvetica, sans-serif', 'Trebuchet MS'], ['Georgia, "Times New Roman", serif', 'Georgia'], ['"Times New Roman", Times, serif', 'Times New Roman'], ['"Courier New", Courier, monospace', 'Courier New']];
const SIZES = [['1','8'], ['2','10'], ['3','12'], ['4','14'], ['5','18'], ['6','24'], ['7','36']];
const BLOCKS = [['p','bPara'], ['h1','bH1'], ['h2','bH2'], ['h3','bH3'], ['blockquote','bQuote']];
const COLORS = ['#000000','#434343','#666666','#999999','#cccccc','#ffffff','#c00000','#ff0000','#ff6d00','#ffc000','#ffff00','#92d050',
  '#00a651','#00b0b9','#00b0f0','#0070c0','#002060','#7030a0','#e91e8c','#8d4a1f','#fce4ec','#fff3cd','#d9f2d9','#dbeafe'];

function toolbar(){
  const sel = (cmd, label, opts) => `<select class="fsel" data-fmt="${cmd}" title="${label}" aria-label="${label}"><option value="" selected disabled>${label}</option>${opts.map(([v,l]) => `<option value="${esc(v || 'inherit')}">${esc(STRINGS[l] ? t(l) : l)}</option>`).join('')}</select>`;
  const b = (cmd, icon, label) => `<button type="button" class="cbtn" data-a="fmt" data-v="${cmd}" title="${t(label)}" aria-label="${t(label)}">${icon}</button>`;
  return `<div class="fmt" role="toolbar">
    ${sel('formatBlock', t('style'), BLOCKS)}${sel('fontName', t('font'), FONTS)}${sel('fontSize', t('size'), SIZES)}<span class="sep"></span>
    ${b('bold','<b>B</b>','bold')}${b('italic','<i>I</i>','italic')}${b('underline','<u>U</u>','underline')}${b('strikeThrough','<s>S</s>','strike')}
    <button type="button" class="cbtn" data-a="colorMenu" data-v="foreColor" title="${t('textColor')}" aria-label="${t('textColor')}"><span class="tc">A</span></button>
    <button type="button" class="cbtn" data-a="colorMenu" data-v="hiliteColor" title="${t('highlight')}" aria-label="${t('highlight')}"><span class="hl">ab</span></button><span class="sep"></span>
    ${b('justifyLeft',I.alignL,'alignL')}${b('justifyCenter',I.alignC,'alignC')}${b('justifyRight',I.alignR,'alignR')}${b('justifyFull',I.alignJ,'alignJ')}<span class="sep"></span>
    ${b('insertUnorderedList',I.list,'bullets')}${b('insertOrderedList',I.numbers,'numbers')}${b('outdent',I.outdent,'outdent')}${b('indent',I.indent,'indent')}<span class="sep"></span>
    <button type="button" class="cbtn" data-a="link" title="${t('link')}" aria-label="${t('link')}">${I.link}</button>${b('insertHorizontalRule',I.rule,'hr')}${b('removeFormat',I.clear,'clearFmt')}${b('undo',I.reply,'undo')}${b('redo',I.forward,'redo')}
  </div>`;
}

/* lists and drop-downs take the focus: remember where the user was */
let edRange = null, edTarget = null;
document.addEventListener('selectionchange', () => {
  const s = getSelection();
  if (!s.rangeCount) return;
  const node = s.getRangeAt(0).commonAncestorContainer, ed = (node.nodeType === 1 ? node : node.parentElement)?.closest('.editor');
  if (ed) { edTarget = ed; edRange = s.getRangeAt(0).cloneRange(); }
});
function restoreSelection(){
  /* while a dialog is open, never format the message hidden behind it */
  const dialog = $('#overlay .editor');
  const ed = edTarget?.isConnected && (!dialog || edTarget === dialog) ? edTarget : dialog || $('#read .editor');
  if (!ed) return null;
  /* the editor still has the focus: the current selection is the right one */
  if (document.activeElement === ed && ed.contains(getSelection().anchorNode)) return ed;
  ed.focus();
  if (edRange && ed.contains(edRange.commonAncestorContainer)) { const s = getSelection(); s.removeAllRanges(); s.addRange(edRange); }
  return ed;
}
function applyFormat(cmd, arg){
  if (!restoreSelection()) return;
  document.execCommand('defaultParagraphSeparator', false, 'p');
  document.execCommand('styleWithCSS', false, true);
  document.execCommand(cmd, false, arg);
}
function colorMenu(cmd, anchor){
  const r = anchor.getBoundingClientRect(), m = $('#menu');
  m.innerHTML = `<div class="swatches">${COLORS.map(c => `<button data-a="fmt" data-v="${cmd}" data-arg="${c}" style="background:${c}" title="${c}" aria-label="${c}"></button>`).join('')}</div>
    <button data-a="fmt" data-v="${cmd}" data-arg="${cmd === 'foreColor' ? '#000000' : 'transparent'}">${I.clear}${t('noColor')}</button>`;
  m.style.left = Math.max(8, Math.min(r.left, innerWidth - 240)) + 'px';
  m.style.top = Math.min(r.bottom + 4, innerHeight - m.offsetHeight - 8) + 'px';
}
function askLink(){
  const box = $('#ask');
  box.innerHTML = `<form class="ask" novalidate><h3>${t('link')}</h3><label>${t('address')}<input class="in" name="u" placeholder="https://" autocomplete="off"></label>
    <p class="err" role="alert"></p><div class="row"><button class="btn primary">${t('insert')}</button><button type="button" class="btn">${t('cancel')}</button></div></form>`;
  const form = box.firstElementChild, range = edRange?.cloneRange(), target = edTarget;
  box.cancel = () => box.replaceChildren();
  form.querySelector('[type=button]').onclick = box.cancel;
  form.onsubmit = e => {
    e.preventDefault();
    let url = form.elements.u.value.trim();
    if (url && !/^[a-z]+:/i.test(url)) url = (isMail(url) ? 'mailto:' : 'https://') + url;
    if (!/^(https?:\/\/|mailto:)\S+$/i.test(url)) { form.querySelector('.err').textContent = t('badLink'); return; }
    box.replaceChildren(); edRange = range; edTarget = target;
    if (!restoreSelection()) return;
    if (getSelection().isCollapsed) document.execCommand('insertHTML', false, `<a href="${esc(url)}">${esc(url)}</a>`);
    else document.execCommand('createLink', false, url);
  };
  form.elements.u.focus();
}

/* ---------- signatures ---------- */
const signatureBlock = html => `<div class="ps-signature">${html}</div>`;
const wantsSignature = (who, reply) => !!who?.signature && (!reply || who.sigReply);
/* swap the signature when the sender changes */
function placeSignature(editor, who, reply){
  let block = editor.querySelector('.ps-signature');
  if (!wantsSignature(who, reply)) { block?.remove(); return; }
  if (!block) {
    block = document.createElement('div'); block.className = 'ps-signature';
    editor.insertBefore(block, editor.querySelector(':scope > blockquote'));
  }
  block.innerHTML = who.signature;
}
