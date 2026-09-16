// The scanner's 150-card bench, driving the SHIPPING pipeline.
//
// `tests/fixtures/scanner_bench.json` names 30 cards from each of five frame
// eras with a Scryfall image for each. This feeds every one of them through
// `window.__scanBench.band` -- the same `scan.ts` code the camera path uses,
// not a copy that would drift -- OCRs the result, resolves it against
// /api/scan/resolve, and reports accepted / correct / WRONG per era.
//
// Zero wrong answers is the contract. Acceptance is the secondary number:
// old frames accept ~40% and every failure refuses rather than guessing.
//
// Images are downloaded HERE and passed in as data URLs on purpose: a
// cross-origin <img> taints the canvas and `toDataURL()` then throws.
//
//   SESSION=$(.venv/bin/python scripts/session_cookie.py chris)
//   docker run --rm --network host -v "$PWD":/out -v /some/cache:/cache \
//     -w /usr/src/app -e NODE_PATH=/usr/src/app/node_modules \
//     -e CACHE=/cache -e SESSION="$SESSION" --entrypoint node \
//     zenika/alpine-chrome:with-puppeteer /out/scripts/scan-bench.js
//
// Env: BASE, CACHE (image cache dir, default /cache), PSM (comma-separated
//      page-seg modes to compare, default the shipping one), LIMIT,
//      SESSION -- REQUIRED since the pages went behind a login (2026-09-15):
//      unsigned, /import is the sign-in page and /api/scan/resolve answers
//      401, so every card would score as refused rather than as a failure.
const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');
const https = require('https');

const BASE = process.env.BASE || 'http://localhost:8811';
const CACHE = process.env.CACHE || '/cache';
const PSMS = (process.env.PSM || '7').split(',');
// OCR engine mode. 1 is LSTM-only, which is what the page ships; 3 is
// tesseract's default (legacy + LSTM). Comparable only by measuring.
const OEMS = (process.env.OEM || '1').split(',').map(Number);
const LIMIT = Number(process.env.LIMIT || 0);
// Bands to sweep, as "y0:y1" pairs. How tall the title SEARCH region should be
// is the single biggest lever on this bench -- too generous and the line
// finder picks artwork, too tight and it cannot reach a name a sleeve moved.
const BANDS = (process.env.BANDS || '').split(',').filter(Boolean);
// Default: measure exactly what the page does -- BAND, then BAND_RETRY when it
// yields nothing. Set BANDS to sweep candidate bands independently instead.
const SHIPPING = !BANDS.length;
const SESSION = process.env.SESSION || '';
const UA = 'decksmith/0.1 (personal deck analysis tool; contact via github)';
const sleep = ms => new Promise(r => setTimeout(r, ms));

function fetchImage(url) {
  return new Promise((ok, no) => {
    https.get(url, { headers: { 'User-Agent': UA } }, res => {
      if (res.statusCode !== 200) return no(new Error(`${res.statusCode} ${url}`));
      const bits = [];
      res.on('data', d => bits.push(d));
      res.on('end', () => ok(Buffer.concat(bits)));
    }).on('error', no);
  });
}

(async () => {
  // Refused up front, before 150 image downloads: an unsigned bench does not
  // fail, it quietly measures the sign-in page.
  if (!SESSION) { console.error('  no SESSION: every page is the sign-in page -- see the header'); process.exit(1); }
  let rows = JSON.parse(fs.readFileSync('/out/tests/fixtures/scanner_bench.json'));
  if (LIMIT) rows = rows.slice(0, LIMIT);
  fs.mkdirSync(CACHE, { recursive: true });

  // Cached, and rate-limited when not: Scryfall asks for 50-100ms between
  // requests and this is 150 of them.
  for (const r of rows) {
    r.file = path.join(CACHE, r.img.split('/').pop().split('?')[0]);
    if (!fs.existsSync(r.file)) {
      fs.writeFileSync(r.file, await fetchImage(r.img));
      await sleep(100);
    }
  }
  console.log(`  ${rows.length} card images ready in ${CACHE}`);

  const b = await puppeteer.launch({ args: ['--no-sandbox', '--disable-dev-shm-usage',
    '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
  const p = await b.newPage();
  await p.setCookie({ name: 'ws_session', value: SESSION, url: BASE });
  p.on('pageerror', e => console.log('  [pageerror]', String(e).slice(0, 160)));
  await p.setViewport({ width: 430, height: 932, deviceScaleFactor: 2 });
  await p.goto(`${BASE}/import`, { waitUntil: 'networkidle2' });
  await sleep(400);
  await p.evaluate(() => document.querySelector('button.scanbtn').click());
  await p.waitForFunction(() => !!window.__scanBench && !!window.Tesseract, { timeout: 30000 });

  await p.evaluate(async (oems) => {
    window.__ws = {};
    for (const oem of oems)
      window.__ws[oem] = await window.Tesseract.createWorker('eng', oem, {
        workerPath: '/scan/worker.min.js', corePath: '/scan/', langPath: '/scan/', gzip: true });
  }, OEMS);

  const out = [];
  for (const [i, r] of rows.entries()) {
    const src = 'data:image/jpeg;base64,' + fs.readFileSync(r.file).toString('base64');
    const res = await p.evaluate(async (src, psms, oems, bands) => {
      const got = {};
      let info = null;
      const B = window.__scanBench.bands;
      // Either the shipping order (both bands, second only if the first
      // yields nothing) or one pass per swept band.
      const passes = bands.length
        ? bands.map(spec => { const [y0, y1] = spec.split(':').map(Number);
                              return { label: spec, band: { ...B.BAND, y0, y1 } }; })
        : [{ label: 'shipping', band: B.BAND }, { label: 'shipping', band: B.BAND_RETRY }];
      for (const psm of psms) for (const oem of oems) {
        const w = window.__ws[oem];
        await w.setParameters({ tessedit_pageseg_mode: psm,
          tessedit_char_whitelist: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'-,. " });
        for (const pass of passes) {
          const key = `band${pass.label}.psm${psm}.oem${oem}`;
          // The shipping path stops at the first band that lands, exactly as
          // `readName` does; a sweep scores each band on its own.
          if (got[key] && got[key].accepted) continue;
          const [a, bb, bi] = await window.__scanBench.band(src, pass.band);
          info = bi;
          let best = got[key] || null;
          for (const img of [a, bb]) {
            const t = (await w.recognize(img)).data.text.trim().replace(/\s+/g, ' ');
            if (!t) continue;
            const j = await (await fetch('/api/scan/resolve', { method: 'POST',
              headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text: t }) })).json();
            const cand = { raw: t, ...j };
            if (!best || (j.hits[0]?.score ?? 1) < (best.hits[0]?.score ?? 1)) best = cand;
            if (j.accepted) break;
          }
          got[key] = best;
        }
      }
      return { info, got };
    }, src, PSMS, OEMS, BANDS);
    out.push({ ...r, ...res });
    if ((i + 1) % 25 === 0) console.log(`  ${i + 1}/${rows.length}`);
  }
  await b.close();

  for (const psm of Object.keys(out[0].got)) {
    const per = {};
    let acc = 0, cor = 0, wrong = 0;
    for (const r of out) {
      const g = r.got[psm];
      const ok = !!g && g.accepted;
      const right = ok && g.hits[0].name === r.name;
      const s = (per[r.frame] ??= { n: 0, a: 0, c: 0, w: 0 });
      s.n++;
      if (ok) { acc++; s.a++; if (right) { cor++; s.c++; } else { wrong++; s.w++;
        console.log(`  WRONG psm${psm}: ${JSON.stringify(g.raw)} -> ${g.hits[0].name} (truth ${r.name})`); } }
    }
    console.log(`\n  psm ${psm}:  accepted ${acc}  correct ${cor}  WRONG ${wrong}  of ${out.length}`);
    for (const f of Object.keys(per).sort())
      console.log(`     ${f}: n=${per[f].n} accepted=${per[f].a} correct=${per[f].c} wrong=${per[f].w}`);
  }
  fs.writeFileSync('/out/shots/scan-bench-results.json', JSON.stringify(out, null, 1));
  console.log('\n  -> shots/scan-bench-results.json');
})();
