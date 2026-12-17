# NetCheck motion system

Three files, no dependencies: the tokens and the reduced-motion policy live in `netcheck/static/design-tokens.css` with the rest of
the theme; `netcheck/static/motion.css` holds the primitives' styles and `netcheck/static/motion.js` is `NC.motion`.
`motion.js` loads right after `nav.js`. Everything uses CSS, the Web Animations API, Pointer Events, `requestAnimationFrame` and
`ResizeObserver`/`MutationObserver`. Colours come only from the existing semantic tokens (`--accent`, `--good`, `--critical`, `--surface`…),
so System, Light and Dark all work without extra palettes.

## Architecture

```
motion.css  tokens ─ reduced-motion policy ─ one block per primitive
motion.js   scope() ─ once() registry ─ announce() ─ the ten primitives ─ attachStatic()
```

* **Tokens** (CSS custom properties on `:root`): durations `--mo-d1..d5` = 80/140/220/320/450 ms; easings `--mo-ease` (standard),
  `--mo-ease-enter`, `--mo-ease-exit`, `--mo-ease-elastic`; distances `--mo-dist-1..4` = 2/4/8/12 px; `--mo-press`. JS reads them back
  with `NC.motion.dur("d3")`, `.ease("ease")`, `.dist("dist-2")`, so CSS and JS never disagree.
* **Reduced motion** (`prefers-reduced-motion: reduce`): distances become 0, press scale 1, the elastic easing becomes the standard one,
  long durations become 120 ms. What carries information stays: colour, a progress fill, check/cross glyphs, the hold fill, the state ring,
  fades. What only decorates stops: travel, squash, magnetic lean, glide sliding, looping sheen and shimmer. `NC.motion.reduced()` is
  read live, not once.
* **Lifecycle**: `NC.motion.scope()` gives one `AbortController` plus tracked frames and timeouts and cleanup callbacks;
  `dispose()` removes all of it. Each primitive attaches at most once per element (`once()` registry), so calling it twice never doubles a
  listener. The only document-level listeners are the shared ones (toggle pop, tilt, a hold's `visibilitychange`, a menu's outside press).
* **Performance rules**: transform and opacity; polling intervals are untouched. The pill glide animates `width`/`height` of one
  absolutely positioned decoration, nothing else depends on it.
* **Telemetry**: live numbers are never tweened or counted up, and live charts are never animated. A new reading replaces the old one
  at once; `changed()` may colour it for 400 ms to say it changed. New chart points are appended without redrawing the chart's entrance.
* **Idle cost**: a page nobody touches should do almost no work. Loops that only decorate run on the compositor (transform, opacity),
  never on `box-shadow`, filters or gradient positions. Code that observes the DOM ignores its own writes, and writes nothing when the
  value is unchanged (`classList` and attribute writes queue mutation records even then). A `:has()` on `body` or `:root` uses child
  combinators (`body:has(> #ipWindow…) > header`): a descendant `:has()` there restyles the whole page on every DOM change.

## The ten primitives

| # | API | Notes |
|---|-----|-------|
| 1 | `input.sw` (CSS) + `toggle.pending/settle/save` | The switch stays a native checkbox and flips on the click. Press squashes and stretches the thumb (`translate` + `scale`), release springs. `data-mo-sw` = `pending` / `ok` / `fail` draws a ring in `::after`. `save(el, fn)` reverts `checked` if `fn` rejects. Pages that redraw after saving call `settle("#id", ok)` on the new element. |
| 2 | `hold(btn, {duration})`, `NC.confirm({hold: true, holdMs})` | Pointer Events + `performance.now()`. Runs the action once; early release, pointer leave, `pointercancel`, window blur, tab hidden and dialog close all cancel and rewind. Keyboard/AT alternative: a click with no pointer (Enter, Space, "activate") confirms at once, as deliberate as the dialog (focus starts on Cancel). Pointer clicks are blocked, so a tap never confirms. The existing dialog is kept; backends still verify. |
| 3 | `magnetic(el, {max})` | Moves an inner `.mo-in` wrapper 3–6 px; the button, which is the hit area, never moves. Fine pointers only, off under reduced motion, one rAF loop that stops at rest. |
| 4 | `glide(container, {variant})` | Sliding indicator for tabs, pills and segmented controls. Follows `aria-pressed`, `aria-current`, `aria-selected`, `.on`. Survives `innerHTML` re-renders, retargets from its visible position, tracks resize and font load, lives inside the scroll content of a horizontally scrolling strip. Does not touch the items' ARIA. |
| 5 | `skeleton.watch/begin/error/empty` | Skeleton appears only after 160 ms (CSS delay), shimmers 6 times then rests, says "Still loading…" after 12 s instead of looping. Hosts reserve the height their content had last time (a `<style data-mo-reserve>` written in `<head>` before first paint), fade the content in on handoff, carry `aria-busy`. Background refreshes never bring the skeleton back. |
| 6 | `progress(btn, {labels, guard})` | States `idle → pressed → queued → running → completed / failed / cancelled`. All labels share one grid cell, so the size is fixed. `set(state, {progress, detail, label})`: `progress` is a real 0..1 or omitted for an indeterminate sheen; nothing is ever invented. Uses `aria-disabled` + `aria-busy` (focus is kept), blocks double submits, announces real changes through `ariaNotify`/`#ncLive`. |
| 7 | `menu.create`, `menu.adopt`, `menu.origin/enter` | `create`: fixed-position menu that flips at viewport edges, grows from its trigger (`--mo-ox/--mo-oy`), Escape / outside press / Tab / arrow keys / Home / End, focus back to the trigger; not clipped by cards or tables. `adopt`: gives an existing panel (the phone "More" sheet) its origin, entrance and arrow keys. |
| 8 | `searchExpand(box, {onQuery})` | Icon that opens into the input, focuses it, stays open while there is a query, Escape clears then closes. `onQuery(q, {signal})` is debounced and each new query aborts the previous signal. |
| 9 | `tilt.attach(el, {max})` | Velocity (not position) driven, smoothed, 1–3°, one shared `pointermove` listener, mouse only, off under reduced motion. **Not enabled anywhere.** |
| 10 | `liquid.mount(el).set(p)` | SVG wave level driven by `--mo-p`. **Not enabled anywhere.** |
| 11 | `changed(container, {item, key, value, skip})` | Call after re-rendering a strip of figures. Compares each item's value text (keyed by its label) with the last render and sets `data-mo-changed` on the ones that differ: the figure starts in `--down-text` and settles to the text colour in 400 ms. Colour only, so it stays under reduced motion. Never on the first render, for a missing value (`–`), for keys matching `skip`, or while the container is out of sight. Key it on an element that survives re-renders. |

## Where each is used

| Primitive | Wired into |
|---|---|
| Toggle | Settings: Start with Windows, Phone view, Use Qwen (`agent.js`), every notification switch (`reliability.js`) |
| Hold to confirm | Router reboot (header and Optimize), Block internet for a device, Quit NetCheck |
| Magnetic | Run check, Run speed test, Download PDF (weekly audit) |
| Glide | Internet / Reports / all grouped tab strips, Traffic range, Devices filter, Outages filter, live-monitor range, usage share, notification filter |
| Skeleton | Home (hero, today, attention, summary), Router health, Control card, Outages tiles and AI list, Audit body |
| Progress | Run check, Run speed test, Analyze (Optimize), Cancel/stage button of an Interpreter investigation |
| Menu | Phone "More" sheet (adopt), search results list (origin), notification popover (origin via CSS) |
| Search expand | Devices search, phone widths only |
| Changed reading | Home (the verdict's four figures, the day's four tiles), Internet strips (Connection, Mobile signal, Optimize), Traffic › Right now except the streaming "… now" rates |

## Ambient and AI surfaces

* **Header dot.** While the verdict is good, the dot's ring (a `::after`) grows and fades every 2.8 s: transform and opacity only,
  off under reduced motion. It used to animate `box-shadow`, which repainted the bar on every frame of every page.
* **Home's ambient light** (`.nc-ambient` in index.html) is static: two faint radial pools of `--accent` and `--accent-edge` on the
  canvas, shown when `:root[data-page="home"]` (set by nav.js) and faded in or out between pages. The grain on it is grey noise centred
  on 50% and blended with `overlay`, so it dithers the gradients without shifting the canvas colour. No drift was added: the header
  dot is the one idle movement. It is hidden under `prefers-reduced-transparency`, `prefers-contrast: more` and forced colours.
* **Investigations** (interpreter.js `paintJob`): checks are listed only once the backend reports them, joined by a violet rail. A
  newly reported check draws the rail down to it, then its dot and row, once (`ip-link`, `ip-new`); re-renders do not replay it.
  Evidence cards enter with `--mo-d3` and `--mo-dist-1`.

## Why some are not used everywhere

* **Tilt** is shipped opt-in. Every Home card shows live readings, and tilting reading surfaces fits a game dashboard better than a diagnostic one; alerts, charts, tables, router controls and evidence are excluded by rule. Enable with `NC.motion.tilt.attach(card)`.
* **Liquid fill** is shipped opt-in. NetCheck's stateful controls already have purpose-built feedback (the switch ring, the reboot countdown ring, the progress button); a liquid level adds nothing real to them.
* **Hold to confirm** is not on "clear history" or "reset config": NetCheck has no such actions. The complaint pack has no button; it is produced by the Analyst, which this work does not touch.
* **Header search** stays an always-open box; only the Devices filter collapses, and only on phone widths.
* **Exports** (CSV/PDF) are plain downloads with no backend state, so there is nothing real for a progress button to show.

## Adding to a new page

```js
const pb = NC.motion.progress(btn, {labels: {running: "Exporting…"}});
pb.set("running", {detail: "Writing the file"});            // no progress number: indeterminate
pb.set("running", {progress: written / total});               // only if the backend really reports it
pb.set("completed");  // or "failed" / "cancelled"
NC.motion.glide(document.getElementById("myRange"));
NC.confirm({title, body, okLabel, tone: "danger", hold: true});
```
