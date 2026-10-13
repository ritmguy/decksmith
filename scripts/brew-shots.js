// Brew round 2 screenshots (plans/brew-polish.md items 11-13): the pinned
// status bar and its panels, linked card names and the card viewer, the
// "Nothing was pencilled" line, and Compare from the deck page. Run INSIDE
// zenika/alpine-chrome:with-puppeteer, exactly as CLAUDE.md's recipe:
//
//   docker run --rm --network host -v "$PWD":/out -w /usr/src/app \
//     -e NODE_PATH=/usr/src/app/node_modules -e SESSION -e BASE -e OUT \
//     --entrypoint node zenika/alpine-chrome:with-puppeteer /out/scripts/brew-shots.js
//
// Env: BASE (default http://localhost:8811), OUT (default /out/shots/brew),
//      SESSION (required: `scripts/session_cookie.py chris`), ONLY=regex.
//      BREW (default 218, Chris's Bo1 deck start), BO3 (default 216),
//      DECK (default 196, a plain Commander deck), SEED (default 217).
//
// VIEWPORT captures, never full-page: a full-page capture lays the sticky bar
// and the sticky draft pane out at their unscrolled places, which is exactly
// what these shots exist to check.
const puppeteer = require('puppeteer');
const fs = require('fs');

const BASE = process.env.BASE || 'http://localhost:8811';
const OUT = process.env.OUT || '/out/shots/brew';
const SESSION = process.env.SESSION || '';
const ONLY = process.env.ONLY ? new RegExp(process.env.ONLY) : null;
const BREW = process.env.BREW || '218';
const BO3 = process.env.BO3 || '216';
const DECK = process.env.DECK || '196';
const SEED = process.env.SEED || '217';

const DESK = { width: 1400, height: 900, deviceScaleFactor: 1 };
const PHONE = { width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true };
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function page(browser, vp, scheme) {
  const p = await browser.newPage();
  if (SESSION) await p.setCookie({ name: 'ws_session', value: SESSION, url: BASE });
  else console.warn('  (no SESSION: every page will be the sign-in page)');
  await p.setViewport(vp);
  await p.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: scheme }]);
  return p;
}

async function open(p, path) {
  await p.goto(BASE + path, { waitUntil: 'networkidle0', timeout: 60000 });
  await sleep(600);
}

const click = (p, sel, text) => p.evaluate((s, t) => {
  const el = [...document.querySelectorAll(s)].find(x => !t || x.textContent.trim().startsWith(t));
  if (el) { el.scrollIntoView({ block: 'center' }); el.click(); return true }
  return false
}, sel, text || '');

// Scroll the window so the first element matching `sel` (containing `text`)
// sits just under the pinned bar.
const reach = (p, sel, text) => p.evaluate((s, t) => {
  const el = [...document.querySelectorAll(s)].find(x => !t || x.textContent.includes(t));
  if (!el) return false;
  const bar = document.querySelector('.brewbar');
  const top = el.getBoundingClientRect().top + window.scrollY - (bar ? bar.offsetHeight : 0) - 16;
  window.scrollTo(0, top);
  return true;
}, sel, text || '');

// What the 55% rule (item 11) measures on a phone: the share of the screen
// left between the pinned bar and the pinned composer.
const room = p => p.evaluate(() => {
  const bar = document.querySelector('.brewbar')?.getBoundingClientRect();
  const box = document.querySelector('.brewcomposer')?.getBoundingClientRect();
  if (!bar || !box) return null;
  return { bar: Math.round(bar.height), composer: Math.round(window.innerHeight - box.top),
           free: Math.round((box.top - bar.bottom) / window.innerHeight * 100) };
});

const SHOTS = [
  // -- item 11: the bar
  ['bar-desk-light', DESK, 'light', async p => { await open(p, `/brew/${BREW}`) }],
  ['bar-desk-dark', DESK, 'dark', async p => { await open(p, `/brew/${BREW}`) }],
  ['bar-desk-size-open', DESK, 'light', async p => {
    await open(p, `/brew/${BREW}`); await click(p, 'button.brewgchip', ''); await sleep(300) }],
  ['bar-desk-drift-open-dark', DESK, 'dark', async p => {
    await open(p, `/brew/${BREW}`); await click(p, 'button.brewgchip', ''); await sleep(100)
    await p.evaluate(() => [...document.querySelectorAll('button.brewgchip')]
      .find(b => b.textContent.includes('changed since'))?.click()); await sleep(300) }],
  ['bar-desk-wincons-open', DESK, 'light', async p => {
    await open(p, `/brew/${BREW}`); await p.evaluate(() => [...document.querySelectorAll('button.brewgchip')]
      .find(b => b.textContent.includes('win con'))?.click()); await sleep(300) }],
  ['bar-desk-scrolled', DESK, 'light', async p => {
    await open(p, `/brew/${BREW}`); await p.evaluate(() => window.scrollTo(0, 2400)); await sleep(400) }],
  ['bar-desk-bo3', DESK, 'light', async p => { await open(p, `/brew/${BO3}`) }],
  ['bar-desk-bo3-size-open-dark', DESK, 'dark', async p => {
    await open(p, `/brew/${BO3}`); await click(p, 'button.brewgchip', ''); await sleep(300) }],
  ['bar-phone-light', PHONE, 'light', async p => { await open(p, `/brew/${BREW}`) }],
  ['bar-phone-dark', PHONE, 'dark', async p => { await open(p, `/brew/${BREW}`) }],
  ['bar-phone-top', PHONE, 'light', async p => { await open(p, `/brew/${BREW}`); await p.evaluate(() => window.scrollTo(0, 0)); await sleep(300) }],
  ['bar-phone-size-open', PHONE, 'light', async p => {
    await open(p, `/brew/${BREW}`); await p.evaluate(() => document.querySelector('button.brewgchip')?.click()); await sleep(300) }],
  ['bar-phone-draft-tab', PHONE, 'dark', async p => {
    await open(p, `/brew/${BREW}`); await click(p, 'button.tab', 'Draft'); await sleep(400) }],
  ['bar-phone-seebatch', PHONE, 'light', async p => {
    await open(p, `/brew/${BREW}`)
    await p.evaluate(() => [...document.querySelectorAll('button.brewgchip')].find(b => b.textContent.includes('waiting'))?.click())
    await sleep(200); await click(p, '.brewgpanel button.archbtn', 'see it'); await sleep(1200) }],
  // -- item 12: links and the viewer
  ['links-desk-light', DESK, 'light', async p => { await open(p, `/brew/${BREW}`); await reach(p, '.brewmsg.assistant', 'Retrofitter Foundry earns') }],
  ['links-desk-dark', DESK, 'dark', async p => { await open(p, `/brew/${BREW}`); await reach(p, '.brewmsg.assistant', 'Retrofitter Foundry earns') }],
  ['unwritten-desk', DESK, 'light', async p => { await open(p, `/brew/${BREW}`); await reach(p, '.brewunwritten'); await p.evaluate(() => window.scrollBy(0, -380)) }],
  ['modal-from-chat-desk', DESK, 'light', async p => {
    await open(p, `/brew/${BREW}`); await reach(p, '.brewmsg.assistant', 'Retrofitter Foundry earns')
    await p.evaluate(() => [...document.querySelectorAll('.brewmsg.assistant')].find(m => m.textContent.includes('Retrofitter Foundry earns'))?.querySelector('button.cardref')?.click())
    await sleep(1500) }],
  ['modal-from-draft-desk-dark', DESK, 'dark', async p => {
    await open(p, `/brew/${BREW}`); await click(p, 'button.brewcname', 'Retrofitter Foundry'); await sleep(1500) }],
  ['modal-from-draft-ghost', DESK, 'light', async p => {
    await open(p, `/brew/${BREW}`); await click(p, 'button.brewcname', 'Spell Pierce'); await sleep(1500) }],
  ['links-phone', PHONE, 'light', async p => { await open(p, `/brew/${BREW}`); await reach(p, '.brewmsg.assistant', 'Retrofitter Foundry earns') }],
  ['modal-phone', PHONE, 'dark', async p => {
    await open(p, `/brew/${BREW}`); await reach(p, '.brewmsg.assistant', 'Retrofitter Foundry earns')
    await p.evaluate(() => [...document.querySelectorAll('.brewmsg.assistant')].find(m => m.textContent.includes('Retrofitter Foundry earns'))?.querySelector('button.cardref')?.click())
    await sleep(1500) }],
  ['modal-phone-draft', PHONE, 'light', async p => {
    await open(p, `/brew/${BREW}`); await click(p, 'button.tab', 'Draft'); await sleep(300)
    await click(p, 'button.brewcname', 'Ornithopter'); await sleep(1500) }],
  // -- item 13: Compare from the deck page
  ['compare-btn-seed-desk', DESK, 'light', async p => { await open(p, `/deck/${SEED}`); await p.evaluate(() => document.querySelector('.tabacts')?.scrollIntoView({ block: 'center' })) }],
  ['compare-btn-phone', PHONE, 'light', async p => { await open(p, `/deck/${DECK}`); await p.evaluate(() => document.querySelector('.tabacts')?.scrollIntoView({ block: 'center' })) }],
  ['compare-btn-phone-dark', PHONE, 'dark', async p => { await open(p, `/deck/${SEED}`); await p.evaluate(() => document.querySelector('.tabacts')?.scrollIntoView({ block: 'center' })) }],
  ['compare-from-seed', DESK, 'light', async p => { await open(p, `/deck/${SEED}`); await click(p, '.tabacts button.btn', 'Compare'); await sleep(2500) }],
  ['compare-from-brew', DESK, 'dark', async p => { await open(p, `/deck/${BREW}`); await click(p, '.tabacts button.btn', 'Compare'); await sleep(2500) }],
  ['compare-preset-picker', DESK, 'light', async p => { await open(p, `/deck/${DECK}`); await click(p, '.tabacts button.btn', 'Compare'); await sleep(1500) }],
  ['compare-preset-picker-phone', PHONE, 'light', async p => { await open(p, `/deck/${DECK}`); await click(p, '.tabacts button.btn', 'Compare'); await sleep(1500) }],
];

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await puppeteer.launch({ args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  for (const [name, vp, scheme, act] of SHOTS) {
    if (ONLY && !ONLY.test(name)) continue;
    const p = await page(browser, vp, scheme);
    const errs = [];
    p.on('pageerror', e => errs.push(String(e)));
    p.on('console', m => { if (m.type() === 'error') errs.push(m.text()) });
    try {
      await act(p);
      const r = vp === PHONE && name.startsWith('bar-phone') ? await room(p) : null;
      // captureBeyondViewport off: on, Chrome re-lays the page out at its
      // full height for the capture, which is not what a reader sees.
      await p.screenshot({ path: `${OUT}/${name}.png`, captureBeyondViewport: false });
      console.log(`${name}${r ? `  bar ${r.bar}px, composer ${r.composer}px, conversation ${r.free}%` : ''}${errs.length ? `  ERRORS: ${errs.join(' | ')}` : ''}`);
    } catch (e) {
      console.log(`${name}  FAILED: ${e}`);
    }
    await p.close();
  }
  await browser.close();
})();
