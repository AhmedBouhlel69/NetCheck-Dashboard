# NetCheck visual upgrade: depth and atmosphere

Give NetCheck more depth and a little atmosphere without changing what it is: a calm diagnostic tool that answers *Is my connection working? What explains that? What can I do next?* ([DESIGN_LANGUAGE.md](DESIGN_LANGUAGE.md)).

Most of the foundations already exist. This work is mainly about **using them consistently**, then adding a small number of effects to Home, measuring them, and only then extending them to other pages.

Desktop only. Phone-width layouts are out of scope.

## Decisions already made

Treat these as fixed. If one of them blocks the work, stop and ask instead of working around it.

1. **Keep the warm neutral palette.** The canvas, surfaces and text keep their current hues in [design-tokens.css](../netcheck/static/design-tokens.css). Depth comes from lightness steps, borders and shadows, not from moving to a blue-slate or graphite palette.
2. **Keep the colour meanings.** Blue means actions and measured data (download), orange means upload, green means healthy, amber/rust/red mean warning/serious/critical, and violet (`--ai`) means the Assistant and Interpreter. Add no new semantic colour.
3. **Live numbers are never tweened.** A changed reading replaces the old one immediately. It may get a brief highlight (≤ 400 ms, opacity or background only) to show that it changed. New chart points are appended without redrawing or re-animating the whole chart. This extends the rule in [MOTION.md](MOTION.md): "telemetry and live charts are never animated".
4. **No pointer-following effects on cards that show readings.** This is the same reasoning that keeps `tilt` disabled. Hover feedback on buttons and rows stays as it is.
5. **Activity indicators only show real state.** An indicator moves only while the underlying job, test or investigation is actually running.

## Do not touch

Backend APIs, the TF-IDF Analyst, the ML models, the agent and Interpreter orchestration, polling intervals, router permissions, and the measured values themselves. Don't add frameworks or animation libraries.

## Phase 0: baseline

Run all of these before changing any styles.

- Land or squash the WIP snapshot commits on `wip/design-tokens` so that this work starts from a clean branch.
- Take "before" screenshots of Home, Internet › Speed test, Devices, Traffic, Router, Reports, and the Assistant panel with an investigation running. Use the light and dark themes at 1440 × 900. The existing [screenshots](screenshots/) show the expected composition.
- Measure in Chrome or Edge, with the window visible:
  - **Idle cost:** Home open and not touched for 5 minutes. Record the tab's average CPU from the browser task manager, plus a 30 s Performance trace (frames, paint, composite).
  - **Busy cost:** a 30 s trace during a speed test and another during an investigation.
- Write the numbers in a table at the end of this file. Later phases compare against them.

## Phase 1: use the tokens that already exist

This phase should cause no visible change except more consistent shadows and borders.

- Replace hard-coded shadows and borders in [index.html](../netcheck/static/index.html), [interpreter.css](../netcheck/static/interpreter.css) and [motion.css](../netcheck/static/motion.css) with the existing tokens:
  - shadows: `--shadow-card`, `--shadow-hover`, `--shadow-overlay`
  - borders: `--border-subtle`, `--border-default`, `--border-strong`

  About 70 `box-shadow` declarations need review. Keep a literal value only where a token cannot express it, and leave a comment saying why.
- **Merge the motion tokens.** Replace `--motion-fast` and `--motion-state` in design-tokens.css with the `--mo-*` tokens (`--mo-d1..d5` = 80/140/220/320/450 ms and the `--mo-ease*` curves), then delete the old ones.
- **Name the elevation levels** using what is already there. Don't invent new values.

  | Level | Used for | Surface | Border | Shadow |
  | --- | --- | --- | --- | --- |
  | 0 | canvas | `--bg` | none | none |
  | 1 | cards | `--surface` | `--border-default` | `--shadow-card` |
  | 1i | inset tiles | `--surface-2` | `--border-subtle` | none |
  | 2 | hovered card, raised control | `--surface` | `--border-default` | `--shadow-hover` |
  | 3 | menus, dialogs, Assistant | `--overlay` | `--border-strong` | `--shadow-overlay` |

- Add the missing accessibility preferences:
  - `@media (prefers-reduced-transparency: reduce)`: every frosted surface (the header, the Assistant, and dialog backdrops) becomes opaque.
  - `@media (prefers-contrast: more)`: borders step up to `--border-strong` and the frosted effects turn off.

**Done when:** before and after screenshots look the same apart from shadow and border consistency, and `--motion-fast` no longer appears anywhere.

## Phase 2: Home as the reference page

Add only these effects.

- **Ambient light.** Put one fixed decorative layer behind the app with `pointer-events: none`, holding two or three large, low-alpha radial gradients. In light mode they mix `--accent` and `--accent-edge` toward the canvas; in dark mode they are slightly stronger. Keep it static.
  - **Optional drift:** a 60 s `transform` or `opacity` loop on that layer only. No animated blur, filters or gradient positions. Turn it off under reduced motion and when `document.hidden` is true. Keep it only if the idle cost in Phase 0 terms rises by no more than 2 percentage points of CPU.
- **Grain.** Add a small static SVG noise tile (inline `feTurbulence` data URI, or a 128 px PNG) to the **ambient layer only**, at 2–4% opacity, so the gradients don't show colour banding. Keep grain off cards and charts.
- **Top-edge highlight** on the verdict card and the four "today" tiles: a 1 px inset highlight at the top edge (`inset 0 1px` with a low-alpha `--text` in dark mode and white in light mode). It belongs to elevation levels 1 and 2. Don't add it to every card on every page.
- **Change highlight** on the header readings and Home metrics, as defined in decision 3.
- **Count the existing loops.** The header verdict dot animates for as long as the connection is good ([index.html:62](../netcheck/static/index.html:62)). Decide whether the ambient layer replaces that idle movement or comes on top of it. Both together are probably too much.

**Done when:**

- After screenshots exist in both themes.
- Text contrast is unchanged: measure every text token on the actual composited background, gradient included. WCAG AA or better.
- Idle CPU and the Performance trace are recorded next to the baseline, and within the limit above.
- Reduced motion, reduced transparency and forced colours have each been checked once in the browser.

## Phase 3: the AI surfaces

Investigations run inside the Assistant/Interpreter panel ([interpreter.js](../netcheck/static/interpreter.js), [interpreter.css](../netcheck/static/interpreter.css)), not on a page of their own. The violet identity is already in place (`--ai`, `--ai-tint`, `--ai-glow`, and the Assistant's frosted surface).

- **Stop the blur stacking.** When the Assistant overlaps the header, two blurred layers are stacked. Make one of them opaque in that state.
- **Show completed stages.** Mark each completed step in an investigation with a short fill or line transition, driven only by the real job state that `interpreter.js` already receives. Steps that are not finished stay still.
- Evidence items fade in as they arrive (`--mo-d3`, opacity plus `--mo-dist-1` of travel). They do not replay when the panel re-renders.
- Repeat the busy trace from Phase 0 with an investigation running.

## Phase 4: the other pages

Same steps as Phase 2, with less intensity:

| Page | Treatment |
| --- | --- |
| Internet, Traffic | Elevation and change highlights only. Charts keep their current palette (`--cat-*`) and stay flat. |
| Devices, Router | Elevation and the existing hover states. Router controls keep their current confirmations and feedback. |
| Reports | Elevation, plus the top-edge highlight on the KPI tiles. No ambient layer. |
| Help, Settings | Phase 1 only. |

`--brand-gradient` is the only "iridescent" accent. It may appear on at most one element per page, such as the selected navigation item or the Analyst entry point. Never on status colours, charts or evidence.

## Excluded, and why

- **Cursor-following light:** see decision 4.
- **Visual-quality presets:** a setting only makes sense if measurement shows a problem that the reduced-motion and reduced-transparency preferences don't already cover.
- **New colours (cyan, teal):** see decision 2.
- **Number count-up animations:** see decision 3.

## Close-out

- Update [MOTION.md](MOTION.md) with the change-highlight rule and the ambient layer, including how it pauses.
- Update the "Colour and depth" section of [DESIGN_LANGUAGE.md](DESIGN_LANGUAGE.md) with the elevation table. The theme variables now live in `design-tokens.css`, not `index.html`, so fix that reference too.
- Replace [screenshots](screenshots/) with the after images.
- Add the final measurements table below.

## Measurements

Recorded on 2026-12-17 with headless Chrome over the DevTools protocol at 1440 × 900, dark theme, against the running app on live data. Each run was 90 s, starting 12 s after load. The numbers are main-thread work from `Performance.getMetrics`.

Browser-wide CPU was recorded too but isn't compared. Headless Chrome rasterises in software, and identical quiet pages varied from 52% to 137%.

| Scenario | Before | After Phase 2 | After Phase 4 |
| --- | --- | --- | --- |
| Home idle: main thread busy | 12.4% | 1.5% | 1.7–2.6% |
| Home idle: script | 2,399 ms | 208 ms | 205–292 ms |
| Home idle: style recalculations (time) | 6,544 (1,415 ms) | 307 (87 ms) | 239–412 (104–319 ms) |
| Home idle: layouts | 141 | 79 | 73–78 |
| Live monitor: main thread busy | 22.1% | — | 18.4% |
| Live monitor: style recalculations (time) | 11,121 (3,121 ms) | — | 4,899 (2,444 ms) |
| Help idle: main thread busy | 13.2% (20 s run) | — | 1.5% |

Most of the "before" cost on an idle page came from three existing problems, fixed in Phase 0:

- The tab and pill glide (`motion.js`) re-scheduled itself every frame. Its MutationObserver saw its own `mo-ready` class writes, so it ran about 450 frame callbacks a second on any page.
- Home re-sent every sidebar badge once a second, and each send repainted all badges (`nav.js`).
- The header's "all good" dot animated `box-shadow` forever, repainting the bar on every frame.

One regression appeared during Phase 4 and is fixed. A `body:has(#ipWindow…)` rule tripled style time on Live monitor (to 11,432 ms) until it used child combinators.

Contrast was checked on the composited canvas, at the most tinted ambient pixel. The tightest case is light-theme muted text, at 5.35:1 before and 4.99:1 after. All other text tokens stay above 6.7:1.

## How it was carried out

- **Phase 0.** The WIP snapshot commits on `wip/design-tokens` were not squashed or merged. Rewriting that history needs your go-ahead. The idle runs were 90 s, not 5 min.
- **Busy measurements skipped.** The speed test was not run, because it uses mobile data. No investigation was started, because that writes a job to your history and needs Qwen. The investigation rail was checked on a scratch page that loads the real stylesheets.
- **Phase 2.** No ambient drift was added. The header dot stays the one idle movement and now runs on the compositor.
- **Ambient light removed (2026-12-17).** After seeing it, you asked for the background glow to go. The layer, its grain and the `data-page` hook were removed. The canvas is plain `--bg` again. The contrast figures above were measured with the glow on; without it they are back to the "before" values.
- **Change highlight.** The header's live rates and Traffic's "… now" rates don't get it. They change on every update, so a mark would carry no information. Ping and jitter on Home change on nearly every 10 s refresh, so expect a brief blue settle there most refreshes.
- **Iridescent accent.** `--brand-gradient` is already on the NetCheck mark in the header, on every page, which fills the "at most one per page" allowance. Nothing else got it.
- **Screenshots.** `docs/screenshots/` was left alone. The committed images use demo data, while the captures from this pass show real device names, MAC addresses and Wi-Fi names. Retake them on a demo-data instance.
