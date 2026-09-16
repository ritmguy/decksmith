<!--
  Scanner -- the phone camera as a decklist input (plan: card-scanner.md).

  It reads the NAME, not the art. Perceptual hashing was measured and killed:
  a handheld photo lands 84 bits from its own card while the nearest DIFFERENT
  card sits 62 away, so a hash matcher returns wrong cards confidently. An OCR
  string is matched into the closed set of 37,471 real names instead, where
  being 40% wrong is recoverable.

  **The server decides whether a read is good.** This component never applies
  a quality gate of its own. It did once -- a "focus" threshold, invented from
  a measurement of the raw frame and then reused on the rectified card -- and
  it refused to OCR a perfectly legible Scalding Tarn. Deleted rather than
  retuned: a blurry frame costs one wasted OCR pass, not a wrong answer.

  Props
    commander  does this format have a command zone? Only controls whether a
               scanned card can be MARKED as the commander; the component
               still does not know where the names end up.
    onDone     (names, commander) => void -- D2's whole point: two entry
               points, one scanner. It emits names; the caller decides whether
               they become a new deck or join the open one.
    onClose    () => void

  Live video, not a single photo: many attempts a second means the reject
  threshold stops being a failure mode and becomes the operating mechanism --
  silent until sure, then it buzzes.
-->
<script lang="ts">
  import { post } from '../lib/api'
  import * as S from '../lib/scan'
  import State from './State.svelte'

  let { commander = false, onDone, onClose }: {
    commander?: boolean
    onDone: (names: string[], cmdr: string | null) => void
    onClose: () => void
  } = $props()

  type Hit = { score: number; oracle_id: string; name: string }
  type Got = Hit & { raw: string; manual: boolean; at: number }

  // Same name N frames running before it counts. The threshold already refuses
  // garbage; this only stops one lucky frame off a half-turned card.
  const AGREE = 2
  const HZ = 6                 // detection passes per second
  const OCR_EVERY = 700        // ms between OCR passes -- the expensive part
  // Offer a choice below this, never auto-accept. An INTERACTION threshold, not
  // a correctness one -- `SCAN_MAX_SCORE` is the engine's and lives there.
  // Measured on the hardest set: for a rejected read that produced any text,
  // the right card is in the top 3 for 6 of 26, so about a quarter of
  // old-frame failures become one tap.
  const PICK_MAX = 0.60

  // The reader's working -- where it found the title line, how sharp it was,
  // the raw OCR string and the match scores -- only with `?debug` in the
  // address (S19). It is what caught the sleeve, the foil ramp and the sliced
  // serifs, so it stays one word away for whoever tunes this; but a pod
  // member holding a card up saw `line 12–31% · sharp 804 · 0.41 · "Sol
  // Rinq"` under every read, which is the engine talking to itself.
  const debug = new URLSearchParams(location.search).has('debug')

  let dialog = $state<HTMLDialogElement | null>(null)
  let video = $state<HTMLVideoElement | null>(null)
  let overlay = $state<HTMLCanvasElement | null>(null)
  let preview = $state<HTMLCanvasElement | null>(null)
  let stage = $state<HTMLDivElement | null>(null)

  let phase = $state<'starting' | 'live' | 'insecure' | 'blocked'>('starting')
  let problem = $state('')
  let hud = $state('Starting the camera…')
  let detail = $state('')
  let lock = $state<'idle' | 'near' | 'ok'>('idle')
  let ocrState = $state<'loading' | 'ready' | 'failed'>('loading')

  let got = $state<Got[]>([])
  let cmdr = $state<string | null>(null)
  let picks = $state<Hit[] | null>(null)
  let paused = $state(false)
  let landing = $state(false)

  const names = $derived(got.map(g => g.name))

  // ------------------------------------------------------------- canvases
  // Detect at 640px for speed; SAMPLE at up to 1600px. The warp must not read
  // the downscale -- an Alpha Counterspell's serif had ~340 real pixels across
  // the whole band and no upscaling invents more.
  const work = document.createElement('canvas')
  const wctx = work.getContext('2d', { willReadFrequently: true })!
  const hires = document.createElement('canvas')
  const hctx = hires.getContext('2d', { willReadFrequently: true })!
  const tc = document.createElement('canvas')
  const tg = tc.getContext('2d', { willReadFrequently: true })!
  const lc = document.createElement('canvas')
  const lg = lc.getContext('2d', { willReadFrequently: true })!

  let stream: MediaStream | null = null
  let raf = 0
  let busy = false, lastTick = 0, lastOcr = 0
  let streak: string[] = []
  let nearStreak = 0, nearName: string | null = null

  // ------------------------------------------------------------- lifecycle
  // `live` is per-RUN, not per-component: an effect can re-run, and a single
  // component-wide "dead" flag would then stop the camera it had just been
  // asked to start.
  $effect(() => {
    const d = dialog
    if (!d) return
    d.showModal()
    // The bench harness drives the SHIPPING pipeline through this, not a copy
    // of it: `scripts/scan-bench.js` feeds 150 corpus card images in and reads
    // the OCR string back out. A copy would drift, and the whole value of the
    // 150-card bench is that it measures what actually runs.
    ;(window as any).__scanBench = {
      band: (src: string, b?: S.Band) => S.bandFromImage(src, tc, tg, lc, lg, b),
      setBand: S.setBand,
      bands: { BAND: S.BAND, BAND_RETRY: S.BAND_RETRY },
      read: async (src: string) => {
        for (const band of [S.BAND, S.BAND_RETRY]) {
          const [a, b] = await S.bandFromImage(src, tc, tg, lc, lg, band)
          showPreview()
          for (const img of [a, b]) {
            const r = await resolve(img)
            if (r?.accepted) return r
          }
        }
        return null
      },
    }
    let live = true
    start(() => live)
    return () => {
      live = false
      cancelAnimationFrame(raf)
      stream?.getTracks().forEach(t => t.stop())
      stream = null
    }
  })

  async function start(live: () => boolean = () => true) {
    // The BROWSER half of Decision B. `getUserMedia` needs a secure context,
    // and the app is normally reached at http://100.91.187.87:8811 where the
    // camera API does not exist at all. A button that silently does nothing is
    // the one outcome to avoid -- it reads as broken rather than unavailable.
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      phase = 'insecure'
      return
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' },
                 width: { ideal: 1920 }, height: { ideal: 1080 } },
        audio: false,
      })
      if (!live()) { stream.getTracks().forEach(t => t.stop()); stream = null; return }
      if (video) {
        video.srcObject = stream
        video.addEventListener('loadedmetadata', () => {
          // The stage takes the VIDEO's aspect ratio. `object-fit: cover` on a
          // fixed 3/4 box cropped the frame and drew a 0.716 card guide that
          // rendered square, so the overlay lied about where to put the card.
          if (stage) stage.style.aspectRatio = `${video!.videoWidth} / ${video!.videoHeight}`
        }, { once: true })
      }
      phase = 'live'
      hud = 'Put a card in the box'
      S.ocrWorker().then(() => { ocrState = 'ready' })
                   .catch(e => { ocrState = 'failed'; problem = String(e.message ?? e) })
      raf = requestAnimationFrame(tick)
    } catch (e: any) {
      phase = 'blocked'
      problem = String(e.message ?? e)
    }
  }

  // ------------------------------------------------------------- overlay
  /** Where the frame really lands inside the canvas, so the guide is drawn on
      the card and not near it. */
  function videoRect(ov: HTMLCanvasElement) {
    const va = work.width / work.height, ba = ov.width / ov.height
    let dw: number, dh: number
    if (va > ba) { dw = ov.width; dh = dw / va } else { dh = ov.height; dw = dh * va }
    return { ox: (ov.width - dw) / 2, oy: (ov.height - dh) / 2,
             sx: dw / work.width, sy: dh / work.height }
  }

  function draw(quad: S.Quad | null) {
    const ov = overlay
    if (!ov) return
    ov.width = ov.clientWidth; ov.height = ov.clientHeight
    const ctx = ov.getContext('2d')!
    const { ox, oy, sx, sy } = videoRect(ov)
    const trace = (q: S.Quad) => {
      ctx.beginPath()
      q.forEach((p, i) => i ? ctx.lineTo(ox + p[0] * sx, oy + p[1] * sy)
                            : ctx.moveTo(ox + p[0] * sx, oy + p[1] * sy))
      ctx.closePath(); ctx.stroke()
    }
    ctx.clearRect(0, 0, ov.width, ov.height)
    ctx.lineWidth = 2
    ctx.setLineDash([10, 8])
    ctx.strokeStyle = 'rgba(255,255,255,.5)'
    trace(S.guideQuad(work.width, work.height))
    if (quad) {
      ctx.setLineDash([])
      ctx.lineWidth = 3
      ctx.strokeStyle = lock === 'ok' ? '#5FBF7F' : '#D8A657'
      trace(quad)
    }
  }

  // ------------------------------------------------------------- the read
  async function resolve(img: string) {
    const w = await S.ocrWorker()
    const { data } = await w.recognize(img)
    const raw = (data.text || '').trim().replace(/\s+/g, ' ')
    if (!raw) return null
    const r = await post('/api/scan/resolve', { text: raw })
    return { raw, ...r } as { raw: string; hits: Hit[]; accepted: boolean }
  }

  /** Read the title out of the frame: tight band first, wider band as a retry,
      and within each, one polarity before paying for the second.

      Every "only if the first did not land" here is a frame-budget decision --
      on a phone the OCR pass is the expensive part, and a card being lined up
      produces many frames that will never read. Worst case is four passes,
      which is what it was before the retry band replaced a fixed top-slice
      fallback that had no measurement behind it. */
  async function readName(quad: S.Quad, hi: ImageData, scale: number) {
    let best: { raw: string; hits: Hit[]; accepted: boolean } | null = null
    for (const [band, tag] of [[S.BAND, ''], [S.BAND_RETRY, ' (retry)']] as const) {
      tc.width = S.BW; tc.height = S.bandHeight(band)
      S.warpBand(hi, quad, scale, tg, band)
      const [a, b, info] = S.titleCrops(tc, tg, lc, lg)
      showPreview()
      // The HUD must follow the preview onto whichever strip is on screen: a
      // line position describing a crop other than the visible one is the
      // misleading kind of diagnostic that produced the focus gate.
      detail = `line ${info.top}–${info.bottom}%${tag} · sharp ${info.sharp}`
      for (const img of [a, b]) {
        const r = await resolve(img)
        if (!r) continue
        if (!best || (r.hits[0]?.score ?? 1) < (best.hits[0]?.score ?? 1)) best = r
        if (r.accepted) return r
      }
    }
    return best
  }

  /** The OCR input, on screen, at the size it is read at.

      Not a debug leftover: inferring why OCR failed from a card-sized picture
      is exactly what produced the focus gate. Seeing the strip is what caught
      the sleeve, the foil ramp and the sliced serifs. */
  function showPreview() {
    if (!preview) return
    preview.width = lc.width; preview.height = lc.height
    preview.getContext('2d')!.drawImage(lc, 0, 0)
  }

  // ------------------------------------------------------------- the loop
  async function tick() {
    raf = requestAnimationFrame(tick)
    const v = video
    if (paused || picks || !v || v.readyState < 2) return
    const now = performance.now()
    if (now - lastTick < 1000 / HZ || busy) return
    lastTick = now

    const W = 640, H = Math.round(640 * v.videoHeight / v.videoWidth)
    if (!W || !H) return
    if (work.width !== W) { work.width = W; work.height = H }
    wctx.drawImage(v, 0, 0, W, H)
    const HW = Math.min(1600, v.videoWidth)
    const HH = Math.round(HW * v.videoHeight / v.videoWidth)
    if (hires.width !== HW) { hires.width = HW; hires.height = HH }
    hctx.drawImage(v, 0, 0, HW, HH)

    const d = wctx.getImageData(0, 0, W, H).data
    const guide = S.guideQuad(W, H)
    const quad = S.refineEdges(d, W, H, guide, Math.round(H * 0.06))
    if (!quad) {
      lock = 'idle'; draw(null); hud = 'Put a card in the box'
      detail = 'no edges found'; return
    }
    const bad = S.validateQuad(quad, guide)
    if (bad) {
      lock = 'idle'; draw(null); hud = 'That is not a card'; detail = bad; return
    }
    lock = 'near'; draw(quad)

    if (ocrState !== 'ready') {
      hud = ocrState === 'failed'
        ? "The card reader didn't load — check your connection and try again"
        : 'Card found — getting the card reader ready…'
      return
    }
    if (now - lastOcr < OCR_EVERY) return
    lastOcr = now; busy = true
    let r: Awaited<ReturnType<typeof readName>> = null
    try {
      r = await readName(quad, hctx.getImageData(0, 0, hires.width, hires.height),
                         hires.width / work.width)
    } catch (e: any) {
      hud = 'Could not read that'; detail = String(e.message ?? e)
      busy = false; return
    }
    busy = false
    if (!r || !r.hits.length) {
      streak = []; lock = 'near'; hud = 'Card found — no text read'; return
    }
    const top = r.hits[0]
    hud = `${top.name}`
    detail = `${top.score} · ${JSON.stringify(r.raw)} · ${detail}`
    if (r.accepted) {
      lock = 'ok'; draw(quad)
      streak.push(top.name)
      if (streak.length >= AGREE && streak.slice(-AGREE).every(n => n === top.name)) {
        accept(top, r.raw, false); streak = []
      }
    } else {
      streak = []
      // Ask only once the same guess has PERSISTED, so the scanner does not
      // interrupt on every wobble of a card being lined up.
      if (top.score <= PICK_MAX) {
        nearStreak = nearName === top.name ? nearStreak + 1 : 1
        nearName = top.name
        if (nearStreak >= 3) { picks = r.hits.slice(0, 3); paused = true }
      } else { nearStreak = 0; nearName = null }
    }
  }

  function accept(hit: Hit, raw: string, manual: boolean) {
    const last = got[got.length - 1]
    // The same card at 6Hz is one card, not eight. A deliberate second copy is
    // still possible -- 2.5s is longer than a re-read and shorter than moving
    // to the next card.
    if (!manual && last && last.name === hit.name && performance.now() - last.at < 2500) return
    got = [...got, { ...hit, raw, manual, at: performance.now() }]
    navigator.vibrate?.(40)
  }

  function pick(h: Hit | null) {
    if (h) accept(h, '', true)
    picks = null; paused = false; nearStreak = 0; nearName = null
  }

  function undo() {
    const last = got[got.length - 1]
    if (last && last.name === cmdr) cmdr = null
    got = got.slice(0, -1)
  }

  function done() {
    landing = true
    onDone(names, cmdr)
  }
</script>

<dialog bind:this={dialog} class="scanmodal" aria-labelledby="scantitle"
        onclose={onClose}
        oncancel={(e) => { e.preventDefault(); onClose() }}>
  <div class="scanpanel">
    <header class="scanhead">
      <h2 class="scantitle" id="scantitle">Scan cards</h2>
      <button class="btn cmx" type="button" onclick={onClose} aria-label="Close">×</button>
    </header>

    {#if phase === 'insecure'}
      <!-- Decision B: `scan` was true, so the assets are there; the CAMERA is
           what is out of reach, and only the browser knows that. Naming the
           scheme rather than a host, because the https address is this
           machine's and the page cannot read it. -->
      <div class="scanbody">
        <State kind="empty" text="The camera needs a secure connection.">
          <p class="note">This page is on <b>http</b>, where browsers do not expose
            the camera at all. Open Whetstone over <b>https</b> and the scanner
            works — same app, same decks.</p>
        </State>
      </div>
    {:else if phase === 'blocked'}
      <div class="scanbody">
        <State kind="failed" text="The camera didn’t open."
               action={{ label: 'Try again', onclick: () => { phase = 'starting'; start() } }}>
          <!-- Not a dead end: the commonest cause is a permission prompt that
               was dismissed, and the retry re-asks. -->
          <p class="note">{problem}</p>
        </State>
      </div>
    {:else}
      <div class="scanstage" bind:this={stage}>
        <!-- svelte-ignore a11y_media_has_caption -->
        <video bind:this={video} playsinline muted autoplay></video>
        <canvas class="scanov" bind:this={overlay}></canvas>
        <canvas class="scanstrip" bind:this={preview}
                aria-label="what the reader is looking at"></canvas>
      </div>

      <p class="scanhud" class:ok={lock === 'ok'} aria-live="polite">
        <span class="what">{hud}</span>
        {#if debug}<span class="why">{detail}</span>{/if}
      </p>

      {#if picks}
        <div class="scanpick">
          <p class="picklead">Not sure — is it one of these?</p>
          <!-- Keyed by NAME: `resolve_name` dedupes by name, so it is the
               field guaranteed unique across the three hits. -->
          {#each picks as h (h.name)}
            <button class="btn pickone" type="button" onclick={() => pick(h)}>
              <span class="pickname">{h.name}</span>
              {#if debug}<span class="pickscore">{h.score}</span>{/if}
            </button>
          {/each}
          <button class="btn pickone skip" type="button" onclick={() => pick(null)}>
            None of these — keep scanning</button>
        </div>
      {/if}

      <div class="scanlist">
        <p class="eyebrow"><span>{got.length ? `${got.length} scanned` : 'nothing scanned yet'}</span></p>
        {#if got.length}
          <ul class="cards">
            {#each [...got].reverse() as g, i (got.length - 1 - i)}
              <li>
                <span class="cname">{g.name}
                  {#if g.name === cmdr}<span class="detail">commander</span>
                  {:else if g.manual}<span class="detail">picked</span>{/if}
                </span>
                {#if commander}
                  <button class="btn add" type="button"
                          onclick={() => (cmdr = cmdr === g.name ? null : g.name)}>
                    {cmdr === g.name ? 'Not the commander' : 'Commander'}</button>
                {/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="note">Hold a card inside the box. It buzzes when it reads one —
            and stays quiet rather than guessing.</p>
        {/if}
      </div>

      <footer class="scanfoot">
        <!-- Disabled while the picker is up: the loop is already stopped, and
             a "Resume" that resumes nothing is a lie about the state. -->
        <button class="btn" type="button" disabled={!!picks}
                onclick={() => (paused = !paused)}>
          {paused ? 'Resume' : 'Pause'}</button>
        <button class="btn" type="button" onclick={undo} disabled={!got.length}>Undo last</button>
        <button class="btn primary" type="button" onclick={done}
                disabled={!got.length || landing}>
          {landing ? 'Adding…' : `Add ${got.length} card${got.length === 1 ? '' : 's'}`}</button>
      </footer>
    {/if}
  </div>
</dialog>
