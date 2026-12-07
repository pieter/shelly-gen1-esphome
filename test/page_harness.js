// Runs the built page's scripts against a stub DOM, as test_site_page.py asks. The input is spliced in below.
const INPUT = /*INPUT*/null;
const scripts = [...INPUT.html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const b64 = s => new Uint8Array(Buffer.from(s, 'base64'));
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.listeners = {}; this.value = ''; this.hidden = false;
    this._text = ''; this.className = ''; this.title = ''; this.classes = new Set();
    this.classList = { add: c => this.classes.add(c), remove: c => this.classes.delete(c) }; }
  appendChild(c) { this.children.push(c); return c; }
  set textContent(v) { this._text = v; if (v === '') this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = v; } removeAttribute(k) { delete this.attrs[k]; if (k === 'href') this.href = undefined; }
  addEventListener(t, f) { this.listeners[t] = f; }
}
const els = {};
global.self = global; global.window = global;
global.document = { getElementById: id => els[id] || (els[id] = new El(id)), createElement: t => new El(t),
                    createTextNode: t => { const e = new El('#text'); e._text = t; return e; } };
global.fetch = async url => INPUT.assets[url] ? { ok: true, arrayBuffer: async () => b64(INPUT.assets[url]) } : { ok: false };
const mod = { exports: {} };
new Function('module', 'exports', scripts[0] + '\nreturn module.exports;')(mod, mod.exports);   // restore.js, as a browser would run it
global.ShellyRestore = mod.exports;
const show = e => ({ tag: e.tag, cls: e.className, text: e.textContent, href: e.href ? String(e.href) : null, download: e.download || null });
(async () => {
  new Function(scripts[1] + '\nglobalThis.__page = {sel, ip, drop, picker, out, open_, status, cmd, zipsel};')();
  const P = global.__page, result = { rows: [], ips: [], steps: [], options: [] };
  const rowEls = [...els.compat.children], isDevice = r => r.children.length >= 3;
  for (const r of rowEls.filter(isDevice)) {
    const link = r.children[2].children[0];
    result.rows.push({ dev: r.children[0].textContent, pill: r.children[1].children[0].className + '|' + r.children[1].children[0].textContent,
                       href: link.href, title: link.title, hidden: !!r.hidden });
  }
  const moreRow = rowEls.find(r => !isDevice(r));
  if (moreRow) {   // the link that shows the assumed devices
    const b = moreRow.children[0].children[0], hiddenNow = () => rowEls.filter(r => isDevice(r) && r.hidden).length;
    result.more = { label: b.textContent, colSpan: moreRow.children[0].colSpan, hidden0: hiddenNow() };
    b.listeners.click(); result.more.hidden1 = hiddenNow(); result.more.label1 = b.textContent;
    b.listeners.click(); result.more.hidden2 = hiddenNow(); result.more.label2 = b.textContent;
  }
  result.options = P.sel.children.map(o => o.textContent);
  result.flatMenu = P.sel.children.every(c => c.tag === 'option');
  for (const [model, ip] of INPUT.ips) {
    P.sel.value = model; P.ip.value = ip; P.ip.listeners.input();
    result.ips.push({ model, ip, href: P.open_.href || null, status: P.status.textContent, disabled: P.open_.attrs['aria-disabled'] || null });
  }
  result.tested = [];   // what the page says about each model the moment it is picked
  for (const m of INPUT.testedModels || []) {
    P.sel.value = m; P.sel.listeners.change();
    const t = els.tested, link = t.children.find(c => c.tag === 'a');
    result.tested.push({ model: m, hidden: !!t.hidden, text: t.textContent, pill: t.children[0] ? t.children[0].className + '|' + t.children[0].textContent : null, link: link ? link.href : null });
  }
  P.sel.value = 'SHSW-25'; P.sel.listeners.change();
  result.zipLink = show(els.getzip.children.find(c => c.tag === 'a') || new El('none'));   // follows the model of step 2
  result.zipSelected = P.zipsel.value;
  P.zipsel.value = 'SHPLG-S'; P.zipsel.listeners.change();                                    // and can be changed on its own
  result.zipLink2 = show(els.getzip.children.find(c => c.tag === 'a') || new El('none'));
  result.zipOptions = P.zipsel.children.map(o => o.textContent);
  P.zipsel.value = ''; P.zipsel.listeners.change();
  result.zipLinkNone = els.getzip.children.length;
  for (const files of INPUT.steps) {
    const fl = files.map(f => ({ name: f.name, arrayBuffer: async () => b64(f.b64).buffer.slice(0) }));
    await P.drop.listeners.drop({ preventDefault() {}, dataTransfer: { files: fl } });
    const step = { out: P.out.children.map(show), image: null };
    const a = P.out.children.find(c => c.tag === 'a');
    if (a) step.image = Buffer.from(await require('buffer').resolveObjectURL(a.href).arrayBuffer()).toString('base64');
    result.steps.push(step);
  }
  console.log(JSON.stringify(result));
})().catch(e => { console.log(JSON.stringify({ error: String(e && e.stack || e) })); });
