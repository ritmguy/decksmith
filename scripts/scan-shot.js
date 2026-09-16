// End-to-end scanner check with NO PHONE and NO HANDS.
//
// Chrome takes a Y4M file as its camera (--use-file-for-fake-video-capture), so
// this drives the REAL page -- overlay, edge refinement, band warp, line
// finding, local contrast, OCR, /api/scan/resolve -- from a card image. That
// harness caught the overlay aspect bug, the sleeve line-finding failure and
// the foil failure before any of them needed a person holding a card.
//
// Build a camera file first (see scanner-probe/make-test-cards.sh):
//   ffmpeg -loop 1 -i card.jpg -vf "scale=900:-1,pad=1280:1920:(ow-iw)/2:\
//     (oh-ih)/2:color=0x6B5540,format=yuv420p" -t 8 -r 8 card.y4m
//
// Then, with the app up on :8811:
//   SESSION=$(.venv/bin/python scripts/session_cookie.py chris)
//   docker run --rm --network host -v "$PWD":/out -v /path/to/cam:/cam \
//     -w /usr/src/app -e NODE_PATH=/usr/src/app/node_modules \
//     -e CAM=/cam/fracture.y4m -e SESSION="$SESSION" --entrypoint node \
//     zenika/alpine-chrome:with-puppeteer /out/scripts/scan-shot.js
//
// Env: BASE (default http://localhost:8811), CAM (required), OUT, SCHEME,
//      SECONDS (default 30),
//      SESSION -- REQUIRED since the pages went behind a login (2026-09-15).
//      Without it /import is the sign-in page, there is no scan button, and
//      this exits 1 saying "NO SCAN BUTTON" -- which reads as a scanner fault.
const puppeteer = require('puppeteer');

const BASE = process.env.BASE || 'http://localhost:8811';
const CAM = process.env.CAM;
const OUT = process.env.OUT || '/out/shots/scan';
const SCHEME = process.env.SCHEME || 'light';
const SECONDS = Number(process.env.SECONDS || 30);
const SESSION = process.env.SESSION || '';
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const args = ['--no-sandbox', '--disable-dev-shm-usage',
                '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'];
  if (CAM) args.push(`--use-file-for-fake-video-capture=${CAM}`);
  const b = await puppeteer.launch({ args });
  const p = await b.newPage();
  if (SESSION) await p.setCookie({ name: 'ws_session', value: SESSION, url: BASE });
  else console.warn('  (no SESSION: /import will be the sign-in page)');
  p.on('console', m => { const t = m.text(); if (/error|fail/i.test(t)) console.log('  [console]', t.slice(0, 120)); });
  p.on('response', r => { if (r.status() >= 400) console.log('  [' + r.status() + ']', r.url().slice(-64)); });
  await p.setViewport({ width: 430, height: 932, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await p.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: SCHEME }]);

  // `?debug` since 2026-09-15: the scanner's diagnostic line (`.scanhud .why`,
  // the raw scores, the per-candidate score on each picker button) is what this
  // rig reads, and it renders only under that flag -- a player gets the plain
  // dialog. Without it every shot below is missing the numbers it exists for.
  await p.goto(`${BASE}/import?debug`, { waitUntil: 'networkidle2' });
  await sleep(400);
  const opened = await p.evaluate(() => {
    const btn = [...document.querySelectorAll('button.scanbtn')][0];
    if (!btn) return false;
    btn.click(); return true;
  });
  if (!opened) { console.log('  NO SCAN BUTTON -- is SESSION set, and is scan:true in /api/meta?'); await b.close(); process.exit(1); }

  let landed = null;
  for (let i = 0; i < SECONDS; i++) {
    await sleep(1000);
    const st = await p.evaluate(() => ({
      hud: document.querySelector('.scanhud .what')?.textContent?.trim(),
      why: document.querySelector('.scanhud .why')?.textContent?.trim(),
      got: [...document.querySelectorAll('.scanlist .cards .cname')].map(e => e.textContent.trim()),
      pick: [...document.querySelectorAll('.pickone .pickname')].map(e => e.textContent.trim()),
    }));
    if (i % 4 === 0 || st.got.length)
      console.log(`  t+${i}s  ${JSON.stringify(st.hud)}  ${JSON.stringify((st.why || '').slice(0, 78))}`);
    if (st.got.length) { landed = st.got; console.log('\n  ACCEPTED:', st.got.join(', ')); break; }
    if (st.pick.length) console.log('  PICKER:', st.pick.join(' | '));
  }
  await sleep(300);
  await p.screenshot({ path: `${OUT}.${SCHEME}.png` });
  console.log(`  -> ${OUT}.${SCHEME}.png`);
  await b.close();
  process.exit(landed ? 0 : 2);
})();
