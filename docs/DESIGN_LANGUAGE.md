# NetCheck design language

NetCheck answers three questions in order. **Is my connection working? What explains that result? What can I do next?** The same order guides a whole page, a warning row, and an answer from the Analyst.

This guide records the existing interface from the source and the nine [sample screenshots](screenshots/). Use it to reproduce NetCheck’s visual and interaction patterns in future work. The values describe this checkout.

## A brief for future screens

> Start with the answer in everyday language. Put the relevant numbers, units, and time period beside it. Give the reader a way to inspect the evidence and a clear next action. Use a warm neutral canvas, lightly outlined cards, compact system type, and aligned figures. Let blue identify actions and measured data. Use status colours with words. Keep detailed explanations close to the figures they explain. Preserve the same reading order on a phone.

## How a page tells its story

![NetCheck Home in the light theme, with a verdict, health ring, alerts, daily figures and current activity](screenshots/home.png)

On **Home**, the first sentence gives the verdict. A short paragraph explains what the user might experience. Ping, jitter, packet loss, and the Wi-Fi hop sit underneath. The health ring on the right summarises the connection, with a separate grade for each contributing part. A reader can see immediately why a healthy score might still deserve attention.

The next rows change the question. Warnings explain what needs attention and link to the relevant page. Four tiles summarise the day. The next row shows which devices, apps, and radios are active. Longer-term summaries and quick actions come last. The warning area disappears when there is nothing to report.

Other screens reuse that sequence in different ways.

| Screen | What gets the most space | How the reader investigates |
| --- | --- | --- |
| [Devices](screenshots/devices.png) | A searchable table under a strip of counts | Filter, sort, then expand a row for activity and controls. The device name stays visible during horizontal scrolling. |
| [Speed test](screenshots/speed-test.png) | A live dial beside the test controls and four results | Compare the latest test with past results and check how much delay a busy line adds. |
| [Router health](screenshots/router-health.png) | One score beside the individual checks | Read the grade, measured value, and gauge for each factor. |
| [Mobile signal](screenshots/mobile-signal.png) | Two matching panels for the 4G anchor and 5G leg | Compare the same measures side by side, then look for changes over time. |
| [Forecast](screenshots/forecast.png) | One timeline spanning measured and predicted usage | Choose an hour to see which factors raised or lowered the estimate. |
| [Scorecard](screenshots/scorecard.png) | A table grouped by service quality | Read across from the current value to its target, status, previous value, and trend. |
| [Analyst](screenshots/analyst.png) | A conversation over the current page | Ask about a figure, inspect its basis, or follow a suggested question without losing the page. |

## Layout and navigation

The desktop shell uses the full window. A sticky header keeps the connection verdict, search, live rates, and router action available across pages. The brand occupies the same width as the sidebar. This aligns the first header control with the content below.

| Element | Desktop treatment |
| --- | --- |
| Header | Minimum height 56 px, 12 px gaps, 36 px controls, translucent surface with a bottom hairline |
| Sidebar | 236 px wide, 18 px outline icons, 36 px minimum row height, 3 px gaps |
| Active page | Raised surface, subtle inset border, stronger text, blue group icon |
| Nested pages | Indented under the active group along a fine vertical rule |
| Main area | 20 px top, 24 px right, 92 px bottom, 12 px left padding |
| Page grid | 12 equal flexible columns, 18 px gaps. Common arrangements are full width, 8 + 4, 7 + 5, and 6 + 6. |
| Home activity row | 4 + 5 + 3 columns for devices, apps, and radios |

The first six groups hold the main tasks. Help and Settings sit at the foot of the sidebar. A dot signals something to investigate, a number gives a count, and a short label such as **live** identifies an ongoing state. Each group carries its most urgent page badge.

Each view has a hash address such as `#connection/speed`. Back, forward, and bookmarks work. Revisiting a group restores its last tab for that session. The heading receives focus after navigation. On wide screens it reads like **Internet › Speed test**, with a one-line description below.

### Responsive behaviour

| Viewport | Navigation and content |
| --- | --- |
| 1201 px and wider | Full sidebar with nested pages. The heading includes the current subpage. |
| 901–1200 px | A 64 px icon rail replaces the wide sidebar. A horizontally scrollable tab strip shows the group’s pages. |
| 701–900 px | The header wraps and the groups move to a horizontal strip. Main content has 14 px side padding. |
| 700 px and narrower | A fixed bottom bar exposes Home, Internet, Devices, Traffic, and More. More contains the remaining groups and the Analyst. Padding accounts for the bottom safe area. |
| 600 px and narrower | Standard metric strips use two columns. The Analyst becomes a swipe-down sheet occupying 88% of the dynamic viewport height. |

Cards adapt independently. The Home activity row becomes two cards and a full-width radio panel at 1250 px, then stacks at 760 px. The speed-test dial moves above its results at 1100 px. Wide tables scroll inside their container.

The separate [phone view](../netcheck/static/phone.html) at `/m` has a shorter reading path. It shows connection status, signal, today’s usage, and recent alerts in a single column. Its [PIN page](../netcheck/static/pin.html) centres one form with a large, spaced six-digit field.

## Colour and depth

The page background and secondary surfaces have a slight warm tint. A card is one step brighter than its surroundings in the [dark theme](screenshots/home-dark.png) as well as the light theme. Borders separate adjacent regions. Shadows stay subtle until a window, menu, or dialog floats above the page.

Depth comes from lightness steps, borders and shadows together, never from shadow alone. Every surface uses one of these levels:

| Level | Used for | Surface | Border | Shadow |
| --- | --- | --- | --- | --- |
| 0 | Page canvas | `--bg` | none | none |
| 1 | Cards | `--surface` | `--border-default` | `--shadow-card` |
| 1i | Inset tiles inside a card | `--surface-2` | `--border-subtle` | none |
| 2 | Hovered card | `--surface` | `--border-default` | `--shadow-hover` |
| 3 | Menus, dialogs, the Assistant | `--overlay` | `--border-strong` | `--shadow-overlay` |

Two smaller shadows complete the set. `--shadow-raised` lifts the selected segment of a segmented control or filter strip, and a switch thumb. `--shadow-popover` is for tooltips, toasts and autocomplete lists. The surfaces that lead a page get `--edge-light`, a faint highlight along the top edge: Home's verdict card and its four figures, and the weekly report's KPI tiles. It is not a general card style.

Every local-AI feature carries a violet light (`--ai`, `--ai-line`, `--ai-glow`). This covers the Assistant and its button, Qwen's explanations, investigations, the Local AI card and the ML panels in Reports › Insights. A card that is AI throughout uses `.ai-surface`, which adds border, wash and glow. A card that shows a model's output as charts or tables uses `.ai-glow`, which adds border and glow only, so the figures stay on the plain surface. Buttons that hand work to the Assistant or the model glow softly and carry the sparkle. Explain buttons show a violet icon and glow on hover.

The canvas is plain `--bg` on every page, with no background glow. Asking for less transparency or more contrast makes the translucent header and Assistant solid, and more contrast also strengthens the borders.

The dashboard supports System, Light, and Dark. The saved preference applies before first paint. Reuse the semantic properties in [design-tokens.css](../netcheck/static/design-tokens.css) so a component follows the active theme. The phone view keeps its own small set at the top of [phone.html](../netcheck/static/phone.html).

| CSS property | Light | Dark | Role |
| --- | --- | --- | --- |
| `--bg` | `#f5f5f2` | `#101110` | Page canvas |
| `--surface` | `#ffffff` | `#181918` | Cards, inputs, active navigation |
| `--surface-2` | `#f0efe9` | `#222321` | Inset tiles, notes, secondary buttons |
| `--surface-3` | `#e7e6df` | `#2b2c29` | Stronger hover fill |
| `--line` | `#e3e2dc` | `#2c2d2a` | Fine borders and chart grid |
| `--line-2` | `#d2d0c8` | `#3c3d38` | Stronger borders and dividers |
| `--text` | `#121211` | `#f2f1ed` | Headings, values, body |
| `--text-2` | `#52514c` | `#b9b8af` | Explanations and secondary labels |
| `--muted` | `#66655f` | `#a6a59c` | Captions, timestamps, unrated states |
| `--accent` | `#1f66c4` | `#4c96f2` | Primary actions, links, focus |
| `--on-accent` | `#ffffff` | `#08182b` | Content on a solid accent fill |
| `--down` | `#2370d1` | `#4c96f2` | Download or measured values |
| `--up` | `#df5d28` | `#ef7746` | Upload |
| `--track` | `#e6e5de` | `#2b2c28` | Unfilled bars and dials |
| `--good` | `#158f34` | `#2fc45a` | Working normally |
| `--warning` | `#d48c06` | `#f4b732` | Fair or unstable |
| `--serious` | `#d95d32` | `#f0865c` | A problem worth fixing |
| `--critical` | `#cc3131` | `#ee5555` | Serious failure or outage |

For small coloured text, use the dedicated `--good-text`, `--warning-text`, `--critical-text`, `--down-text`, and `--up-text` properties. For example, a light-theme warning dot uses amber `#d48c06`, while its label uses the darker `#8f5d00`.

Most healthy tiles stay neutral. A warning tile mixes 6% amber into its secondary surface and 45% amber into its border. Serious and critical tiles use 7% colour in the fill and 50% in the border. A small dot, a written grade, or both carry the meaning.

## Typography and spacing

The dashboard uses `system-ui, "Segoe UI", -apple-system, sans-serif`. The base is 14 px with a 1.48 line height. Sentence case, weight, and space separate levels. Tabular digits keep changing values aligned. Units appear smaller and quieter than their values.

| Role | Size | Weight |
| --- | --- | --- |
| Home verdict | 32 px, 24 px at 560 px and below | 700 |
| Group heading | 22 px on desktop | 700 |
| Home explanation | 16 px, 1.5 line height, up to 60 characters wide | 400 |
| Card title / panel title | 16 / 14 px | 600 |
| Standard metric / compact tile | 24 / 22 px | 700 |
| Table body / header | 13 / 12 px | 400 / 500 |
| Secondary caption / grade | 12 / 11 px | 400 / 600 |
| Speed dial reading | 54–92 px, fluid with viewport width | 700 |

| Component | Radius | Padding and spacing |
| --- | --- | --- |
| Main card | 16 px | 18 px vertically, 20 px horizontally |
| Home verdict card | 16 px | 24 px vertically, 28 px horizontally, 28 px between content and score |
| Standard metric tile | 12 px | 12 × 14 px, 3 px between lines, 10 px between tiles |
| Button / field | 8 px | 6 × 12 px / 6 × 10 px, 32 px minimum height |
| Filter pill | Fully rounded | 4 × 11 px, 30 px minimum height |
| Data table | 8 px on the scroll container | 9 px cells, fine horizontal dividers |

Navigation icons use thin SVG strokes with round joins and caps. Device identity gets more colour. A recognised maker uses its logo, and an unknown maker gets a tinted device silhouette. The same identity appears at 28 px in the device table and 38 px on Home.

## Interaction patterns

### Controls and feedback

- **Primary actions** use a solid accent fill. Secondary actions use neutral surfaces. A consequential action gets a distinct warning and a confirmation that explains its effect. The speed test has a prominent 44 px pill beside its data cap.
- **Filters** show counts. The selected pill has a blue tint, stronger border, and pressed state. A segmented control uses a raised selected segment for alternatives such as time periods.
- **Tables** keep names left-aligned and figures right-aligned. The sorted column has a visible directional chevron and `aria-sort`. Hover highlights the row. Opening a device adds a light blue tint and reveals details directly underneath. Offline rows use muted text.
- **Search** opens with Ctrl+K or Cmd+K. It matches pages and devices, including familiar terms such as “ping”. Arrow keys move through results, Enter selects, and Escape clears the query before closing an empty search.
- **Feedback** uses skeletons during loading, specific empty-state text while data accumulates, and a short toast after an action. Standard toasts last 3.8 seconds and errors last 6.5 seconds. Hover or keyboard focus pauses dismissal. Dialogs defer pending toasts.

### Explanations and the Analyst

The reader chooses how much detail to reveal. A dotted underline explains a word. A small **ⓘ** explains how a value was calculated. A **Why…?** disclosure exposes the reasoning behind a result. **Explain** opens the Analyst with the relevant figure already selected.

Pressing `/` outside a text field opens the Analyst. Its first response briefs the reader on the current page. Suggested questions, follow-ups, and links keep the discussion tied to local measurements. On desktop the panel defaults to a maximum of 420 × 640 px in the lower right. It remembers its position and size. Double-clicking its header restores the default.

### Motion and access

Hover and border changes usually take 140–150 ms. A page transition takes 160 ms. A figure that changed since the last update starts in the measured-data blue and settles to the text colour in 400 ms. Its value is never counted up. The shared score ring takes 900 ms to settle. The speed dial updates in 350 ms. Reduced-motion rules suppress page transitions, shimmering placeholders, and the Analyst’s entrance effects, and let the dial update immediately.

The dashboard includes a skip link, a 2 px focus outline with 2 px offset, keyboard navigation, and live announcements. On coarse pointers the base control height increases to 38 px and checkboxes to 24 px. Keep the result readable through words, values, and shapes as well as colour.

## How to display evidence

| Question | Pattern | Important detail |
| --- | --- | --- |
| How healthy is it overall? | Score ring with a centred number and label | Show the contributing checks nearby. The shared ring defaults to 132 px. Home uses a custom 140 px ring. |
| Is this reading good? | Three equal zones with a position marker | Good stays on the left, even when higher numbers are better. Each third represents a grade. |
| How much did each device use? | Proportional bars on a common track | Use a shared maximum. Keep the exact value beside each bar and split download from upload. |
| What changed over time? | Thin line chart with subdued grid and labelled axes | Leave gaps where samples are missing. Use a legend and show values on inspection. |
| What might happen next? | Measured bars, dotted “now” marker, dashed forecast, shaded 80% range | Keep past observations and predicted values visually distinguishable. |
| Did we meet the target? | Current value, target, status pill, comparison, trend | Pair direction with a judgement. A lower delay can be an improvement. |

Blue and orange take meaning from the legend. In traffic they mean download and upload. In a forecast explanation they show factors that lower and raise the prediction. Red triangles mark incidents. Hatching on a heatmap indicates missing observations.

Use **MB / GB** for amounts, **kb/s / Mb/s** for rates, and **ms** for delay. Keep the period visible, such as “today”, “last 24 h”, or “this billing period”. A measured zero is meaningful. Missing values use a dash or a short explanation such as “Log in to the router to see per-device speeds.”

## Voice and wording

Use direct sentences and familiar consequences. The Home verdict “Internet works, but it's jumpy right now” tells the reader what is happening. The next sentence connects jitter with stuttering calls and games. The figures remain available for anyone who wants to check the diagnosis.

Choose short action labels such as **Run check**, **Scan now**, and **Download PDF**. When a task has a cost or disruption, state it next to the action. The speed test explains its mobile data use. The restart prompt identifies who will lose connectivity and for how long.

## Where the patterns live

| Source | What to reuse |
| --- | --- |
| [Design tokens](../netcheck/static/design-tokens.css) | Theme properties, elevation, radii, spacing, motion durations and easings |
| [Dashboard HTML and CSS](../netcheck/static/index.html) | Shell, page grid, controls, tables, dialogs, responsive rules, number formatting |
| [Navigation](../netcheck/static/nav.js) | Route groups, badges, theme preference, dialogs, toasts, device icons, `NC.ring`, `NC.zoneOf`, `NC.gauge` |
| [Home](../netcheck/static/overview.js) and [verdict wording](../netcheck/views.py) | Reading order, status language, health breakdown, alerts, summary links |
| [Top bar](../netcheck/static/topbar.js) and [search](../netcheck/static/search.js) | Connection state, sparkline, result ranking and keyboard interaction |
| [Shared metrics](../netcheck/static/fill.js), [speed test](../netcheck/static/speedtest.js), [insights](../netcheck/static/insights.js) | Metric tiles, timelines, dials, predictions and comparisons |
| [Glossary](../netcheck/static/glossary.js), [explanations](../netcheck/static/xai.js), [Analyst](../netcheck/static/analyst.js) | Definitions, visual conventions, contextual explanations and conversation |
| [Feature reference](FEATURES.md) | What each page measures, dependencies and limits |

## Review checklist

- [ ] Can the reader tell what is happening from the first sentence or figure?
- [ ] Are the unit, time window, and basis of comparison close to the number?
- [ ] Can the reader tell a missing measurement from zero?
- [ ] Does each warning explain the consequence and offer a relevant next step?
- [ ] Do labels, shapes, and colours agree in both themes?
- [ ] Can the reader reach the details by keyboard and touch?
- [ ] Does the layout preserve reading order at desktop, rail, tablet, and phone widths?
- [ ] Does the page reuse the existing components, terms, and status meanings?
