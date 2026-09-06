/*
  The scanner's imaging pipeline, ported from the probe rig that Chris read
  real cards off his phone with. Framework-free on purpose: every function here
  was tuned by LOOKING at what it produced, and the `bandFromImage` hook at the
  bottom is what lets a 150-card benchmark drive the shipping code rather than
  a copy of it that would drift.

  The order is load-bearing, and each step exists because the one before it was
  measured and found wanting:

    detect at 640px  ->  refine the overlay's edges into a real quad
                     ->  warp DIRECTLY into the title band from a 1600px copy
                     ->  FIND the title line inside that band
                     ->  local contrast sized to the line
                     ->  OCR both polarities

  Nothing here decides whether a read is good. That is the server's job, and a
  client-side gate got it wrong once already: a "focus" threshold invented from
  a measurement of the raw frame, then reused on the rectified card, refused to
  OCR a perfectly legible Scalding Tarn. **The engine decides; the client must
  not pre-judge.**
*/

/** A Magic card is 63mm x 88mm. Everything below is fractions of that. */
export const ASPECT = 63 / 88
/** Canonical card space, so band fractions mean the same thing everywhere. */
export const CW = 1000
export const CH = Math.round(1000 / ASPECT)

/* A SEARCH region, not the title itself: the line is found inside it, because
   a fixed band broke on a sleeved card (the detector finds the SLEEVE, which
   shifts every card-relative fraction) and on expedition frames (the name sits
   lower).

   **How tall it should be is a measured trade-off, and it needs TWO answers.**
   Swept over the 150-card bench (accepted / correct / wrong):

       0.034-0.104   111 / 111 / 0      <- BAND, tried first
       0.026-0.125   110 / 109 / 1
       0.020-0.145   108 / 108 / 0      <- BAND_RETRY, tried when the first
       0.010-0.190   101 / 101 / 0         yields nothing
       0.034-0.104 then 0.020-0.145      115 / 115 / 0

   A generous band gives the line finder whole illustrations to be confused by,
   and cards that read cleanly come back as art ("S Forest Bear" ->
   "a WY l Y f NY jl n py"). A tight one cannot reach a name that a sleeve or a
   showcase frame has moved -- which the bench CANNOT see, because it feeds
   unsleeved renders, and which is the case the wider band was introduced for
   in the first place. Trying the tight one and falling back to the wider one
   answers both, and measures four cards better than either alone. */
export const BAND = { x0: 0.055, x1: 0.86, y0: 0.034, y1: 0.104 }
export const BAND_RETRY = { x0: 0.055, x1: 0.86, y0: 0.020, y1: 0.145 }
export type Band = typeof BAND

/** Bench-only: re-aim the search region so a sweep needs no rebuild. */
export function setBand(b: Partial<Band>) { Object.assign(BAND, b) }

export type Quad = [number, number][]

// ------------------------------------------------------------------ geometry

function solve(A: number[][], b: number[]): number[] {
  const n = b.length
  for (let i = 0; i < n; i++) {
    let p = i
    for (let r = i + 1; r < n; r++) if (Math.abs(A[r][i]) > Math.abs(A[p][i])) p = r
    ;[A[i], A[p]] = [A[p], A[i]]
    ;[b[i], b[p]] = [b[p], b[i]]
    for (let r = 0; r < n; r++) {
      if (r === i || Math.abs(A[i][i]) < 1e-12) continue
      const f = A[r][i] / A[i][i]
      for (let c = i; c < n; c++) A[r][c] -= f * A[i][c]
      b[r] -= f * b[i]
    }
  }
  return b.map((x, i) => x / A[i][i])
}

/** Maps canonical card space onto the frame. */
export function homography(src: Quad, dst: Quad) {
  const A: number[][] = [], b: number[] = []
  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i], [u, w] = dst[i]
    A.push([x, y, 1, 0, 0, 0, -x * u, -y * u]); b.push(u)
    A.push([0, 0, 0, x, y, 1, -x * w, -y * w]); b.push(w)
  }
  const h = solve(A, b)
  return (x: number, y: number): [number, number] => {
    const w = h[6] * x + h[7] * y + 1
    return [(h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w]
  }
}

/** Bilinear sample, clamped. */
export function sample(d: Uint8ClampedArray, W: number, H: number,
                       x: number, y: number): [number, number, number] {
  x = Math.max(0, Math.min(W - 1.001, x))
  y = Math.max(0, Math.min(H - 1.001, y))
  const x0 = x | 0, y0 = y | 0, fx = x - x0, fy = y - y0
  const at = (a: number, b: number): number[] => {
    const i = (b * W + a) * 4
    return [d[i], d[i + 1], d[i + 2]]
  }
  const a = at(x0, y0), b2 = at(x0 + 1, y0), c = at(x0, y0 + 1), e = at(x0 + 1, y0 + 1)
  return [0, 1, 2].map(k =>
    (a[k] * (1 - fx) + b2[k] * fx) * (1 - fy) + (c[k] * (1 - fx) + e[k] * fx) * fy
  ) as [number, number, number]
}

const lum = (p: number[]) => 0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2]

// ---------------------------------------------------------- edge refinement

/**
 * The overlay is the INITIALISATION, not the alignment.
 *
 * Because the box already says roughly where the card is, each edge only has
 * to be found in a narrow band around where it is expected: walk outward, take
 * the first solid brightness step, fit a line, intersect for corners. ~60
 * lines, no dependency. Simulated against a deliberately sloppy overlay
 * (+/-5%, the best a human does): **23.5px of corner error becomes 2.3px**.
 */
export function refineEdges(d: Uint8ClampedArray, W: number, H: number,
                            quad: Quad, band: number): Quad | null {
  const gray = (x: number, y: number) => lum(sample(d, W, H, x, y))
  const lines: number[][] = []
  for (let e = 0; e < 4; e++) {
    const [ax, ay] = quad[e], [bx, by] = quad[(e + 1) % 4]
    let nx = by - ay, ny = -(bx - ax)
    const L = Math.hypot(nx, ny); nx /= L; ny /= L
    const pts: [number, number][] = []
    for (let t = 0.12; t <= 0.88; t += 0.03) {
      const px = ax + (bx - ax) * t, py = ay + (by - ay) * t
      let best = -1, off: number | null = null
      for (let o = band; o >= -band; o -= 1) {
        const g = Math.abs(gray(px + nx * (o + 1.5), py + ny * (o + 1.5)) -
                           gray(px + nx * (o - 1.5), py + ny * (o - 1.5)))
        if (g > best) { best = g; off = o }
        if (best > 30 && g < best * 0.5) break
      }
      if (best > 12 && off !== null) pts.push([px + nx * off, py + ny * off])
    }
    if (pts.length < 8) return null
    let mx = 0, my = 0
    for (const p of pts) { mx += p[0]; my += p[1] }
    mx /= pts.length; my /= pts.length
    let sxx = 0, syy = 0, sxy = 0
    for (const p of pts) {
      const dx = p[0] - mx, dy = p[1] - my
      sxx += dx * dx; syy += dy * dy; sxy += dx * dy
    }
    const th = 0.5 * Math.atan2(2 * sxy, sxx - syy)
    lines.push([Math.cos(th), Math.sin(th), mx, my])
  }
  const cor: Quad = [] as unknown as Quad
  for (let e = 0; e < 4; e++) {
    const [d1x, d1y, x1, y1] = lines[(e + 3) % 4], [d2x, d2y, x2, y2] = lines[e]
    const den = d1x * d2y - d1y * d2x
    if (Math.abs(den) < 1e-9) return null
    const t = ((x2 - x1) * d2y - (y2 - y1) * d2x) / den
    cor.push([x1 + d1x * t, y1 + d1y * t])
  }
  return cor
}

function area(q: Quad): number {
  let a = 0
  for (let i = 0; i < 4; i++) a += q[i][0] * q[(i + 1) % 4][1] - q[(i + 1) % 4][0] * q[i][1]
  return Math.abs(a / 2)
}

/**
 * Why the quad has to be validated, in one sentence: without this it locks
 * onto furniture and reports a confident rectangle on an empty desk. Returns
 * the reason it is not a card, or null when it is one -- the reason goes on
 * screen, because "no card" and "that is your table" are different problems.
 */
export function validateQuad(q: Quad, guide: Quad): string | null {
  const cross = (o: number[], a: number[], b: number[]) =>
    (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
  let sign = 0
  for (let i = 0; i < 4; i++) {
    const c = cross(q[i], q[(i + 1) % 4], q[(i + 2) % 4])
    if (sign === 0) sign = Math.sign(c)
    else if (Math.sign(c) !== sign) return 'not a rectangle'
  }
  const dist = (a: number[], b: number[]) => Math.hypot(a[0] - b[0], a[1] - b[1])
  const top = dist(q[0], q[1]), bot = dist(q[3], q[2])
  const lft = dist(q[0], q[3]), rgt = dist(q[1], q[2])
  const ar = ((top + bot) / 2) / ((lft + rgt) / 2)
  if (ar < 0.52 || ar > 0.95) return 'wrong shape for a card'
  if (Math.min(top, bot) / Math.max(top, bot) < 0.75) return 'too angled'
  if (Math.min(lft, rgt) / Math.max(lft, rgt) < 0.75) return 'too angled'
  const a = area(q), ga = area(guide)
  if (a < ga * 0.35) return 'too far away'
  if (a > ga * 2.2) return 'too close'
  return null
}

/** The dashed box: a card-shaped guide at 62% of the frame height. */
export function guideQuad(W: number, H: number): Quad {
  const h = H * 0.62, w = h * ASPECT
  const x = (W - w) / 2, y = (H - h) / 2
  return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
}

// ------------------------------------------------------------- the band

/** How wide the warped title band is rendered, in pixels. */
export const BW = 1100
/** Its height, at the band's own aspect ratio. A function, not a constant,
    because there are two bands and the bench sweeps a third. */
export const bandHeight = (b: Band = BAND) => Math.max(40, Math.round(
  BW * ((b.y1 - b.y0) * CH) / ((b.x1 - b.x0) * CW)))

/**
 * Warp straight into the title band from the HI-RES frame.
 *
 * Detection runs at 640px for speed and the warp must not read from that copy:
 * an Alpha Counterspell's thin serif had ~340 real pixels across the whole
 * band, and no amount of upscaling afterwards invents more. Sampling a 1600px
 * frame and rectifying ONLY the band buys ~3x the linear resolution on the one
 * piece of text that gets read, for the same per-pixel budget. Measured:
 * sharpness 208/304/95 -> 804/1087/324, and every modern frame went to 0.00.
 */
export function warpBand(hi: ImageData, quad: Quad, scale: number,
                         out: CanvasRenderingContext2D, b: Band = BAND) {
  const map = homography([[0, 0], [CW, 0], [CW, CH], [0, CH]],
                         quad.map(([x, y]) => [x * scale, y * scale]) as Quad)
  const BH = bandHeight(b)
  const band = out.createImageData(BW, BH)
  for (let y = 0; y < BH; y++) {
    for (let x = 0; x < BW; x++) {
      const cx = (b.x0 + (x / BW) * (b.x1 - b.x0)) * CW
      const cy = (b.y0 + (y / BH) * (b.y1 - b.y0)) * CH
      const [sx, sy] = map(cx, cy)
      const o = (y * BW + x) * 4
      const px = sample(hi.data, hi.width, hi.height, sx, sy)
      band.data[o] = px[0]; band.data[o + 1] = px[1]
      band.data[o + 2] = px[2]; band.data[o + 3] = 255
    }
  }
  out.putImageData(band, 0, 0)
}

/** Where in the band the title line was found, for the HUD. */
export type LineInfo = { top: number; bottom: number; sharp: number; fallback: boolean }

/**
 * LOCAL contrast, on the LINE, with the window sized to the LINE.
 *
 * A foil lays a brightness RAMP across the title -- blown out at one end, dark
 * at the other -- and marbled 1993 card stock is the same problem in a
 * different shape. No global stretch can undo a gradient: it maps one range
 * onto the whole strip and clips whichever end is brighter. Subtracting a
 * local mean (O(1) per pixel from an integral image) removes any smooth
 * illumination change and leaves glyph edges alone.
 *
 * Sizing the window off the whole BAND (~220px against ~70px glyphs) is not
 * local at all and left marbled stock sitting behind the letters -- which is
 * the same class of mistake as the focus gate: one constant standing in for
 * something that varies.
 */
function normaliseLine(lg: CanvasRenderingContext2D, lc: HTMLCanvasElement,
                       Wd: number, lh: number): [string, string, number] {
  const ld = lg.getImageData(0, 0, Wd, lh), lp = ld.data
  const I = new Float64Array((Wd + 1) * (lh + 1))
  for (let y = 0; y < lh; y++) {
    let run = 0
    for (let x = 0; x < Wd; x++) {
      const i = (y * Wd + x) * 4
      run += 0.299 * lp[i] + 0.587 * lp[i + 1] + 0.114 * lp[i + 2]
      I[(y + 1) * (Wd + 1) + (x + 1)] = I[y * (Wd + 1) + (x + 1)] + run
    }
  }
  const rw = Math.max(6, Math.round(lh * 0.75)), rh = Math.max(4, Math.round(lh * 0.45))
  const mean = (x: number, y: number) => {
    const x0 = Math.max(0, x - rw), y0 = Math.max(0, y - rh)
    const x1 = Math.min(Wd, x + rw), y1 = Math.min(lh, y + rh)
    return (I[y1 * (Wd + 1) + x1] - I[y0 * (Wd + 1) + x1] -
            I[y1 * (Wd + 1) + x0] + I[y0 * (Wd + 1) + x0]) /
           Math.max(1, (x1 - x0) * (y1 - y0))
  }
  const outv = new Float32Array(Wd * lh)
  let mn = 255, mx = 0
  for (let y = 0; y < lh; y++) for (let x = 0; x < Wd; x++) {
    const i = (y * Wd + x) * 4
    const v = 0.299 * lp[i] + 0.587 * lp[i + 1] + 0.114 * lp[i + 2]
    const o = 128 + (v - mean(x, y)) * 2.1
    outv[y * Wd + x] = o
    if (o < mn) mn = o
    if (o > mx) mx = o
  }
  const span = Math.max(24, mx - mn)
  for (let y = 0; y < lh; y++) for (let x = 0; x < Wd; x++) {
    const i = (y * Wd + x) * 4
    const v = Math.max(0, Math.min(255, (outv[y * Wd + x] - mn) * 255 / span))
    lp[i] = lp[i + 1] = lp[i + 2] = v; lp[i + 3] = 255
  }
  lg.putImageData(ld, 0, 0)
  // Variance of the Laplacian. Reported, never acted on -- see the header.
  let n2 = 0, s1 = 0, s2 = 0
  for (let y = 2; y < lh - 2; y += 2) for (let x = 2; x < Wd - 2; x += 2) {
    const at = (a: number, b: number) => lp[(b * Wd + a) * 4]
    const l = 4 * at(x, y) - at(x - 2, y) - at(x + 2, y) - at(x, y - 2) - at(x, y + 2)
    n2++; s1 += l; s2 += l * l
  }
  const sharp = n2 ? Math.round(s2 / n2 - (s1 / n2) ** 2) : 0

  const normal = lc.toDataURL('image/png')
  const inv = lg.createImageData(ld)
  for (let i = 0; i < lp.length; i += 4) {
    inv.data[i] = inv.data[i + 1] = inv.data[i + 2] = 255 - lp[i]
    inv.data[i + 3] = 255
  }
  lg.putImageData(inv, 0, 0)
  const inverted = lc.toDataURL('image/png')
  lg.putImageData(ld, 0, 0)
  // BOTH polarities, because a 1993 bar is light ink on dark parchment and a
  // 2015 bar is the reverse. Guessing gets one whole era backwards.
  return [normal, inverted, sharp]
}

/**
 * Find the title line inside the band and return it as two OCR-ready images.
 *
 * **Row energy from the HORIZONTAL gradient.** A border is a horizontal edge
 * and contributes almost nothing to a left-right difference; glyphs contribute
 * a great deal. So the peak row is the name wherever the frame puts it, and
 * nothing is measured from the card boundary -- which matters because the
 * detector finds the sleeve when there is one. Verified on UNSLEEVED renders,
 * where the finder still put the line at four different heights on four cards:
 * a fixed band could not have been right for all of them.
 *
 * A windowed search scored by mean energy was tried first and was WORSE: art
 * has more gradient energy per row than a title line, so it confidently picked
 * the illustration.
 */
export function titleCrops(tc: HTMLCanvasElement, tg: CanvasRenderingContext2D,
                           lc: HTMLCanvasElement, lg: CanvasRenderingContext2D
                           ): [string, string, LineInfo] {
  const Wd = tc.width, Hd = tc.height
  const raw = tg.getImageData(0, 0, Wd, Hd).data
  const energy = new Float64Array(Hd)
  for (let y = 0; y < Hd; y++) {
    let e = 0
    for (let x = 2; x < Wd - 2; x += 2) {
      const l = (a: number) => 0.299 * raw[(y * Wd + a) * 4] +
        0.587 * raw[(y * Wd + a) * 4 + 1] + 0.114 * raw[(y * Wd + a) * 4 + 2]
      e += Math.abs(l(x + 2) - l(x - 2))
    }
    energy[y] = e
  }
  const sm = new Float64Array(Hd)
  for (let y = 0; y < Hd; y++) {
    let acc = 0, n = 0
    for (let k = -3; k <= 3; k++) {
      const t = y + k
      if (t >= 0 && t < Hd) { acc += energy[t]; n++ }
    }
    sm[y] = acc / n
  }
  const grow = (from: number, lo: number, hi: number): [number, number] => {
    let t = from, b = from
    const floor = sm[from] * 0.30
    while (t > lo && sm[t - 1] > floor) t--
    while (b < hi - 1 && sm[b + 1] > floor) b++
    return [t, b]
  }
  const peakIn = (lo: number, hi: number) => {
    let p = lo
    for (let y = lo; y < hi; y++) if (sm[y] > sm[p]) p = y
    return p
  }
  // CAPPED. On a retro frame the textured border and busy art never fall off,
  // and the unbounded version reported `line 10-99%` -- the title plus the
  // whole illustration, which single-line OCR cannot read.
  const CAP = Math.round(Hd * 0.55)
  let peak = peakIn(0, Hd)
  let [t0, b0] = grow(peak, 0, Hd)
  if (b0 - t0 > CAP) {
    const lim = Math.round(Hd * 0.62)
    peak = peakIn(0, lim)
    ;[t0, b0] = grow(peak, 0, lim)
    const half = Math.round(Hd * 0.19)
    if (b0 - t0 > CAP) { t0 = Math.max(0, peak - half); b0 = Math.min(Hd - 1, peak + half) }
  }
  // Generous padding: an Alpha Counterspell came back with the tops of its
  // letters sliced off, because the faint upper half of a thin serif falls
  // below the growth threshold before the glyph actually ends.
  const pad = Math.round(Hd * 0.055)
  const top = Math.max(0, t0 - pad), bot = Math.min(Hd - 1, b0 + pad)
  const lh = Math.max(10, bot - top + 1)
  lc.width = Wd; lc.height = lh
  lg.drawImage(tc, 0, top, Wd, lh, 0, 0, Wd, lh)
  const [a, b, sharp] = normaliseLine(lg, lc, Wd, lh)
  return [a, b, { top: Math.round(100 * top / Hd), bottom: Math.round(100 * bot / Hd),
                  sharp, fallback: false }]
}

/**
 * Draw a whole card image into the band, as if the detector had rectified it.
 *
 * This is the BENCH hook, and it is the reason a preprocessing or scoring
 * change can be re-measured in minutes: `scripts/scan-bench.js` drives THIS
 * function -- the shipping preprocessing -- over 150 corpus cards rather than
 * a copy of it that would drift. It is also the fastest way to ask "is the
 * imaging wrong, or is the camera?", which is a question this pipeline has
 * raised four times.
 */
export async function bandFromImage(src: string, tc: HTMLCanvasElement,
                                    tg: CanvasRenderingContext2D,
                                    lc: HTMLCanvasElement,
                                    lg: CanvasRenderingContext2D,
                                    b: Band = BAND) {
  const img = new Image()
  img.src = src
  await img.decode()
  tc.width = BW; tc.height = bandHeight(b)
  tg.imageSmoothingQuality = 'high'
  tg.drawImage(img, b.x0 * img.naturalWidth, b.y0 * img.naturalHeight,
               (b.x1 - b.x0) * img.naturalWidth,
               (b.y1 - b.y0) * img.naturalHeight, 0, 0, BW, tc.height)
  return titleCrops(tc, tg, lc, lg)
}

// ------------------------------------------------------------------ tesseract

/**
 * tesseract.js, its WASM core and the English model, all from THIS host.
 *
 * The app makes zero external requests by design and the scanner must not be
 * the first thing to break that rule, so there is no CDN and no npm
 * dependency: 9.5MB of never-changing blob is served off the data mount
 * (Decision A/D1) and loaded with a script tag. `assets_ready()` on the server
 * is the gate that stops this being attempted when the files are not there.
 */
let _worker: Promise<any> | null = null

export function ocrWorker(): Promise<any> {
  return (_worker ??= (async () => {
    const T = (window as any).Tesseract ?? await new Promise((ok, no) => {
      const s = document.createElement('script')
      s.src = '/scan/tesseract.min.js'
      s.onload = () => ok((window as any).Tesseract)
      s.onerror = () => no(new Error('the OCR engine could not be loaded'))
      document.head.appendChild(s)
    })
    const w = await T.createWorker('eng', 1, {
      workerPath: '/scan/worker.min.js',
      corePath: '/scan/',
      langPath: '/scan/',
      gzip: true,
    })
    await w.setParameters({
      tessedit_pageseg_mode: '7',        // one text line
      tessedit_char_whitelist:
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'-,. ",
    })
    return w
  })().catch(e => { _worker = null; throw e }))
}
