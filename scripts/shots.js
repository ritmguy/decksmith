// Screenshot sweep for UI verification. Run INSIDE zenika/alpine-chrome:with-puppeteer
// (see plans/ui-ux-5b.md for the docker invocation); the app must be up on :8811.
//
//   node /out/scripts/shots.js            15 surfaces x desk-light / desk-dark / phone -> /out/shots/
//   node /out/scripts/shots.js --states   loading + API-failure on 5 pages           -> /out/shots/states/
//
// Env: BASE (default http://localhost:8811), OUT (default /out/shots), ROLE (default anthem),
//      SESSION -- REQUIRED since the pages went behind a login (2026-09-15). Without it
//      every shot is the sign-in page: SESSION=$(.venv/bin/python scripts/session_cookie.py chris)
// Deck 196 is the 100-card Commander deck, 194 the Modern 60+15 -- the only non-Commander deck.
// Tabs on the deck page are local $state, not routes: click `button.tab` by its text.
const puppeteer = require('puppeteer');
const fs = require('fs');

const BASE = process.env.BASE || 'http://localhost:8811';
const OUT = process.env.OUT || '/out/shots';
const ROLE = process.env.ROLE || 'anthem';
const STATES = process.argv.includes('--states');
const SESSION = process.env.SESSION || '';
// ONLY=regex narrows the sweep by surface name: ONLY='^d196' shoots one deck.
const ONLY = process.env.ONLY ? new RegExp(process.env.ONLY) : null;

async function signedInPage(browser, anon = false) {
  // A cookie set on one page is set for the whole browser context, so the
  // signed-out shot needs a context of its own -- a bare `newPage()` came up
  // signed in as whoever the previous surface was shot as (2026-09-16).
  if (anon) return (await browser.createBrowserContext()).newPage();
  const p = await browser.newPage();
  if (SESSION) await p.setCookie({ name: 'ws_session', value: SESSION, url: BASE });
  else console.warn('  (no SESSION: every page will be the sign-in page)');
  return p;
}

const SURFACES = [
  ['decks', '/'],
  ['import', '/import'],
  ['commandzone', '/command-zone'],
  ['sideboard', '/sideboard'],
  ['corpus', '/corpus'],
  ['corpusrole', `/corpus/${ROLE}`],
  ['notfound', '/no/such/page'],
  ['build', '/build'],
  ['guide', '/guide'],
  ['account', '/account'],
  ['admin', '/admin'],
  ['login', '/login'],
  ['d196-cards', '/deck/196', 'Cards'],
  ['d196-findings', '/deck/196', 'Findings'],
  ['d196-upgrades', '/deck/196', 'Upgrades'],
  ['d196-ask', '/deck/196', 'Ask'],
  ['d194-cards', '/deck/194', 'Cards'],
  ['d194-findings', '/deck/194', 'Findings'],
  ['d194-upgrades', '/deck/194', 'Upgrades'],
  ['d194-ask', '/deck/194', 'Ask'],
  ['d211-cards', '/deck/211', 'Cards'],
  ['d211-findings', '/deck/211', 'Findings'],
];

const VIEWPORTS = {
  'desk.light': { vp: { width: 1440, height: 900, deviceScaleFactor: 2 }, scheme: 'light' },
  'desk.dark':  { vp: { width: 1440, height: 900, deviceScaleFactor: 2 }, scheme: 'dark' },
  'phone.light': { vp: { width: 390, height: 844, deviceScaleFactor: 3, isMobile: true, hasTouch: true }, scheme: 'light' },
};

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function clickTab(p, text) {
  const hit = await p.evaluate(t => {
    const b = [...document.querySelectorAll('button.tab')].find(x => x.textContent.trim().startsWith(t));
    if (b) { b.click(); return true; }
    return false;
  }, text);
  if (!hit) console.warn(`  (no tab "${text}")`);
  await sleep(text === 'Upgrades' ? 2500 : 900);   // upgrades fetches its own payload
}

async function sweep(browser) {
  fs.mkdirSync(OUT, { recursive: true });
  for (const [name, path, tab] of SURFACES) {
    if (ONLY && !ONLY.test(name)) continue;
    for (const [mode, cfg] of Object.entries(VIEWPORTS)) {
      // The sign-in page is the one surface shot WITHOUT the cookie: with it,
      // /login is a signed-in member's view and says nothing about the door.
      const p = await signedInPage(browser, name === 'login');
      await p.setViewport(cfg.vp);
      await p.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: cfg.scheme }]);
      await p.goto(BASE + path, { waitUntil: 'networkidle0', timeout: 60000 });
      await sleep(1200);
      if (tab) await clickTab(p, tab);
      const file = `${OUT}/${name}.${mode}.png`;
      await p.screenshot({ path: file, fullPage: true });
      console.log(file);
      await p.close();
    }
  }
}

// Loading and failure are pixel-identical today (5a finding 15). `loading`
// holds every /api/ response for 20s and shoots at 2s; `apifail` aborts them.
async function states(browser) {
  const dir = `${OUT}/states`;
  fs.mkdirSync(dir, { recursive: true });
  const pages = [['decks', '/'], ['deck196', '/deck/196'], ['commandzone', '/command-zone'],
                 ['sideboard', '/sideboard'], ['corpus', '/corpus']];
  for (const [name, path] of pages) {
    for (const kind of ['loading', 'apifail']) {
      const p = await signedInPage(browser);
      await p.setViewport(VIEWPORTS['desk.light'].vp);
      await p.setRequestInterception(true);
      p.on('request', r => {
        if (!r.url().includes('/api/')) return r.continue();
        if (kind === 'apifail') return r.abort('failed');
        setTimeout(() => r.continue(), 20000);
      });
      p.goto(BASE + path, { waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {});
      await sleep(2000);
      const file = `${dir}/${name}.${kind}.png`;
      await p.screenshot({ path: file, fullPage: true });
      console.log(file);
      await p.close();
    }
  }
}

(async () => {
  const b = await puppeteer.launch({ args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    if (STATES) await states(b); else await sweep(b);
  } finally {
    await b.close();
  }
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
