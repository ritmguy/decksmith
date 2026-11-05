// ui-variants.js -- before/after shots of a CSS/JS proposal on the REAL app,
// for decision pages (plans/ui-revamp/pages/*.html). Made for H1, the heading
// colours (2026-11-05): the same page shot as it is, then with each option's
// CSS injected, so the choice is made on real data rather than a drawing.
//
// Mount a folder at /out holding the variant files; shots land in /out/img.
//   JOBS     [{name, path, tab?, at?: section heading text, off?: px above it}]
//   VARIANTS [{tag, css?: file in /out, js?: file in /out}]  ({"tag":"now"} = as is)
//   VP       [[theme, width, height]]   DSF  device scale (default 1.5)
//
//   docker run --rm --network host -v "$DIR":/out -v "$PWD/scripts":/s:ro \
//     -w /usr/src/app -e NODE_PATH=/usr/src/app/node_modules \
//     -e BASE=http://127.0.0.1:8814 -e SESSION="$SESSION" -e JOBS='[...]' \
//     -e VARIANTS='[...]' --entrypoint node zenika/alpine-chrome:with-puppeteer /s/ui-variants.js
//
// No hover/pointer rewrite (see ui-sweep.js `asMouse`): fine for heads and
// tiles, wrong for the deck sheet's card rows. H1's inputs are kept in
// plans/ui-revamp/heads-2026-11-05/ (opt-a.css, opt-b.css, kinds.js).
const puppeteer = require('puppeteer');
const fs = require('fs');
const BASE = process.env.BASE, SESSION = process.env.SESSION;
const JOBS = JSON.parse(process.env.JOBS);
const VARIANTS = JSON.parse(process.env.VARIANTS || '[{"tag":"now"}]');
const VP = JSON.parse(process.env.VP || '[["light",1400,1000]]');
const DSF = +(process.env.DSF || 1.5);
const read = f => (f ? fs.readFileSync('/out/' + f, 'utf8') : '');
(async () => {
  const b = await puppeteer.launch({ args: ['--no-sandbox'] });
  for (const [theme, w, h] of VP) {
    const p = await b.newPage();
    await p.setViewport({ width: w, height: h, deviceScaleFactor: DSF });
    await p.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: theme }]);
    await p.setCookie({ name: 'ws_session', value: SESSION, url: BASE });
    for (const j of JOBS) {
      for (const v of VARIANTS) {
        await p.goto(BASE + j.path, { waitUntil: 'networkidle0' });
        if (j.tab) {
          for (const x of await p.$$('button.tab'))
            if ((await x.evaluate(e => e.textContent)).includes(j.tab)) await x.click();
          await new Promise(r => setTimeout(r, 700));
        }
        if (v.css) await p.addStyleTag({ content: read(v.css) });
        if (v.js) await p.evaluate(read(v.js));
        if (j.at) {
          const ok = await p.evaluate((t, off) => {
            const hs = [...document.querySelectorAll('.layerhead h2, .fmthead h2')];
            const el = hs.find(e => e.textContent.trim() === t);
            if (!el) return false;
            window.scrollTo(0, el.getBoundingClientRect().top + scrollY - off);
            return true;
          }, j.at, j.off ?? 90);
          if (!ok) console.log('MISSING heading', j.name, j.at);
        }
        await new Promise(r => setTimeout(r, 250));
        const out = `/out/img/${j.name}-${v.tag}-${theme}${w < 600 ? '-phone' : ''}.webp`;
        await p.screenshot({ path: out, type: 'webp', quality: 80 });
      }
    }
    await p.close();
  }
  await b.close();
})();
