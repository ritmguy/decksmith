// ui-sweep.js -- screenshot AND measure every page, for plans/ui-revamp.md.
//
// The revamp is judged by the same numbers before and after each stage, so
// this prints them instead of leaving "it reads better" to an impression. The
// 2026-11-04 baseline: on Command Zone 71% of the text sat under 4.5:1
// contrast and 93% under 14px; --ink-3, the most-used text colour (134 uses),
// is 3.0:1 on the light ground.
//
// Run in the puppeteer image, against a serve of the tree on DATA COPIES
// (mint the cookie against the copy -- scripts/session_cookie.py migrates):
//
//   docker run --rm --network host -v "$OUT":/out -v "$PWD/scripts":/s:ro \
//     -w /usr/src/app -e NODE_PATH=/usr/src/app/node_modules \
//     -e BASE=http://127.0.0.1:8814 -e SESSION="$SESSION" [-e BREW_CMD=<id>] \
//     --entrypoint node zenika/alpine-chrome:with-puppeteer /s/ui-sweep.js
//
// POSTs are aborted, so nothing is written and no paid call can start.
//
// Headless Chrome has no pointing device: it reports (hover: none) and
// neither (pointer: fine) nor (pointer: coarse). Since UI revamp Stage 2 the
// deck sheet's stepper and swap are split on exactly those queries (R4: hover
// on a computer, an Edit mode on a phone), so the desk viewports (d, k) are
// rendered AS A MOUSE -- `asMouse` rewrites each hover/pointer @media rule to
// what a desktop would evaluate -- and the phone viewport (p) gets touch
// emulation, which reports (pointer: coarse). Without this every 1600px shot
// showed the phone's Edit mode.
// Screens are taken by SCROLLING the window, not by a page-sized clip: a clip
// with captureBeyondViewport grows the viewport to the whole page, and the
// Brew workspace (panes sized to the viewport) then rendered its draft blank.
const puppeteer = require('puppeteer');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8814';
const SESSION = process.env.SESSION;
const OUT = process.env.OUT_DIR || '/out';
if (!SESSION) { console.error('SESSION is required'); process.exit(2); }

// [name, path, tab to click]. Deck 196: 100-card Commander; 194: Modern with
// a sideboard; 218: a Historic brew. Brew 218 is the longest conversation.
// brew-merge Stage B (2026-11-05): `build` went with the Build page (`/build`
// now rewrites to `/brew`). `deck196-ask` is Ask (the panel at 1600px, the
// tab on a phone); `sideboard-historic` is the tab with Your field and no
// published results. `brew-cmd` is a Commander brew, which a member's file
// may not hold: give its id as BREW_CMD (on a data copy, a FIXTURE brew made
// through the API), or the page is skipped.
const T = [
  ['decks', '/'], ['deck196', '/deck/196'], ['deck196-findings', '/deck/196', 'Findings'],
  ['deck196-ask', '/deck/196', 'Ask'],
  ['deck194', '/deck/194'], ['deck194-findings', '/deck/194', 'Findings'], ['deck218', '/deck/218'],
  ['brew', '/brew'], ['brew218', '/brew/218'],
  ...(process.env.BREW_CMD ? [['brew-cmd', `/brew/${process.env.BREW_CMD}`]] : []),
  ['compare', '/compare?a=217&b=218'],
  ['sideboard', '/sideboard'], ['sideboard-historic', '/sideboard?format=historic'],
  ['commandzone', '/command-zone'], ['corpus', '/corpus'],
  ['corpus-ramp', '/corpus/ramp'], ['guide', '/guide'], ['account', '/account'], ['admin', '/admin'],
];
// [tag, width, height, theme, screens to keep]
const V = [['d', 1600, 1000, 'light', 4], ['k', 1600, 1000, 'dark', 1], ['p', 390, 844, 'light', 2]];

// Runs in the page. Counts characters of visible text by what they look like.
const measure = () => {
  // `color-mix()` computes to `color(srgb r g b / a)` with 0-1 channels, not
  // `rgb()`; read as 0-255 every heat-table cell measured near-black, and the
  // ink on it "faint" (UI revamp Stage 3, light theme 0% -> 7% on Sideboard).
  const rgb = c => { const m = c.match(/\d*\.?\d+(e-?\d+)?/g).map(Number);
    if (/^color\(srgb/.test(c)) return [m[0] * 255, m[1] * 255, m[2] * 255, m[3] ?? 1];
    return [m[0], m[1], m[2], m[3] ?? 1]; };
  const lum = ([r, g, b]) => { const f = v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const bgOf = el => { while (el) { const c = rgb(getComputedStyle(el).backgroundColor); if (c[3] > .5) return c; el = el.parentElement; } return rgb(getComputedStyle(document.body).backgroundColor); };
  let chars = 0, mono = 0, colored = 0, low = 0, small = 0, fold = 0;
  const styles = new Set(), hues = new Set(), sizes = {};
  for (const el of document.querySelectorAll('body *')) {
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').replace(/\s+/g, ' ').trim();
    if (!own) continue;
    const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || +cs.opacity === 0) continue;
    const n = own.length; chars += n;
    const fam = cs.fontFamily.split(',')[0].replace(/"/g, '');
    if (/Mono/.test(fam)) mono += n;
    const size = parseFloat(cs.fontSize); if (size < 14) small += n;
    sizes[Math.round(size)] = (sizes[Math.round(size)] || 0) + n;
    styles.add(fam.split(' ')[0] + ' ' + Math.round(size) + ' ' + cs.fontWeight + (cs.textTransform === 'uppercase' ? ' caps' : ''));
    const c = rgb(cs.color);
    if (Math.max(c[0], c[1], c[2]) - Math.min(c[0], c[1], c[2]) >= 30) { colored += n; hues.add(cs.color); }
    const L1 = lum(c), L2 = lum(bgOf(el));
    if ((Math.max(L1, L2) + .05) / (Math.min(L1, L2) + .05) < 4.5) low += n;
    if (r.top + scrollY < innerHeight) fold += n;
  }
  const pct = x => Math.round(100 * x / (chars || 1));
  return { screens: +(document.documentElement.scrollHeight / innerHeight).toFixed(1), chars, foldChars: fold,
    pctUnderAA: pct(low), pctUnder14px: pct(small), pctMono: pct(mono), pctColored: pct(colored),
    styles: styles.size, hues: hues.size, sizes, overflow: document.documentElement.scrollWidth > innerWidth };
};

// Runs in the page: hover/pointer media rules as a desktop with a mouse reads
// them -- `(hover: hover)` / `(pointer: fine)` true, `(hover: none)` /
// `(pointer: coarse)` false.
const asMouse = () => {
  const walk = rules => { for (const r of rules) {
    if (r.media && r.cssRules) {
      const t = r.media.mediaText;
      if (/hover:\s*none|pointer:\s*coarse/.test(t)) r.media.mediaText = 'not all';
      else if (/hover:\s*hover|pointer:\s*fine/.test(t)) r.media.mediaText = 'all';
      walk(r.cssRules);
    } } };
  for (const s of document.styleSheets) { try { walk(s.cssRules); } catch (e) { /* cross-origin */ } }
};

(async () => {
  const b = await puppeteer.launch({ args: ['--no-sandbox'] });
  const out = {};
  for (const [name, path, tab] of T) for (const [v, w, h, theme, keep] of V) {
    const p = await b.newPage();
    await p.setViewport({ width: w, height: h });
    await p.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: theme }]);
    if (v === 'p') await (await p.target().createCDPSession()).send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
    await p.setRequestInterception(true);
    p.on('request', r => (r.method() === 'GET' ? r.continue() : r.abort()));
    const errs = []; p.on('pageerror', e => errs.push(String(e).slice(0, 120)));
    await p.setCookie({ name: 'ws_session', value: SESSION, url: BASE });
    try { await p.goto(BASE + path, { waitUntil: 'networkidle0', timeout: 45000 }); } catch (e) { errs.push('goto ' + e.message.slice(0, 80)); }
    if (v !== 'p') await p.evaluate(asMouse);
    if (tab) {
      await p.evaluate(t => [...document.querySelectorAll('button.tab')].find(x => x.textContent.trim().startsWith(t))?.click(), tab);
      await new Promise(r => setTimeout(r, 1500));
    }
    await new Promise(r => setTimeout(r, 700));
    const m = await p.evaluate(measure); m.errors = errs; out[`${name}-${v}`] = m;
    const H = await p.evaluate(() => document.documentElement.scrollHeight);
    for (let i = 0; i < keep && i * h < H; i++) {
      await p.evaluate(y => window.scrollTo(0, y), i * h);
      await new Promise(r => setTimeout(r, 250));
      await p.screenshot({ path: `${OUT}/${name}-${v}${i}.png` });
    }
    await p.close();
  }
  fs.writeFileSync(`${OUT}/metrics.json`, JSON.stringify(out, null, 1));
  const cols = ['screens', 'chars', 'foldChars', 'pctUnderAA', 'pctUnder14px', 'pctMono', 'pctColored', 'styles', 'hues'];
  console.log('page'.padEnd(22) + cols.map(c => c.slice(0, 10).padStart(11)).join(''));
  for (const [k, m] of Object.entries(out)) if (k.endsWith('-d'))
    console.log(k.padEnd(22) + cols.map(c => String(m[c]).padStart(11)).join('') + (m.errors.length ? '  ERR ' + m.errors.join('; ') : ''));
  await b.close();
})();
