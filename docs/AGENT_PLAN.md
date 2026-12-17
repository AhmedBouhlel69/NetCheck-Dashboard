# Investigations (agent): plan

Planned 2026-12-13. Covers what's left of the root-cause work after phase 0: an engine that works out why an
incident happened from NetCheck's own measurements, an incident timeline that groups related events, and a local
model (Qwen 2.5 1.5B through Ollama) that explains the verdict in plain words.

## Where it stands

**Done** (branch `agent-investigations`, commit `6c7ce45`):

- `netcheck/agent/label.py`: the evidence around each recorded incident, a suggested cause, and labels.
  All 36 incidents up to 13 Dec are labeled `by: reviewer` (decided from the raw data): 30 with a cause, 6 unknown.
- `netcheck/agent/sim.py`: a throwaway history shaped like this network with 14 planted incidents of known cause, plus
  a first narrator. Runs without the home router.

**Baselines to beat:**

| Test | Fixed-threshold suggestions |
|---|---|
| Reviewed real incidents (unknown left out) | 19 / 30 agree |
| Simulated scenarios | 8 / 14 right |

**What we measured about the model** (RTX 3050 Laptop 4 GB, the model fully in VRAM, 1.2 GB):

| | Result |
|---|---|
| Choosing a topic (eval set) | 62%, against 99% for the TF-IDF analyst; refused 0 / 10 off-topic questions |
| Calling tools for a two-part question | called 1 of the 2 tools it needed |
| Explaining fixed facts | 0.2–0.9 s once loaded (3–5 s the first time); invents a number or a cause now and then |
| Hostile device name in the prompt | followed it ("hacked router, factory reset") unless names are masked |
| Ollama off | template text works, but each failed call takes 2 s on Windows |

**Decisions so far:**

- The analyst (TF-IDF + logistic regression, 27 intents) is not changed and never depends on Ollama.
- Rules in Python find the cause and compute every number; Qwen only writes the explanation.
- Everything the engine reads is read-only; it never reboots, blocks or changes the router.
- Device names, network names and anything else from the network are masked before they reach the model.

**Phase 1 status: done.** `python -m netcheck.agent.eval`: real incidents **27 / 30**, simulation **14 / 14**, **0** wrong
high-confidence verdicts (the first version scored 14 / 30 with 9 confidently wrong; fixed rules below). Confidence on the
30 reviewed: 3 high, 14 medium, 13 low. The rules were tuned on these same 30 labels, so treat 27 / 30 as an upper
bound until new incidents are labeled and scored.

Rule fixes that got it there, each a general rule, not a per-incident patch:
- A router restart at or up to 5 minutes before the start is the cause and outweighs what it brings with it (lost
  pings, 4G re-attach). A restart later inside the incident ended it; if the router rebooted itself under strain,
  that counts for overload (incident 32), not as the cause.
- "Router kept answering while this PC's pings failed" needs a read that returned data, between the failed pings.
  A timed-out read is the same lost link, not proof the router was fine (13, 22, 25, 26, 31).
- A slow router read counts as router load only when this PC's own pings were fine around it; a failed read never does (7).
- Many connections alone are a hint, not an overload (4).
- NetCheck dying just before the incident means this PC was the disturbance (27, 28).
- The last radio reading before onset counts: readings stop while the PC can't reach the router (19).
- Hints (a few cell changes, a connection burst) never become the verdict; only direct evidence or a score of 2 does.
  Otherwise the verdict is "not explained", at low confidence (12, 20).
- High confidence needs no rival cause with real support (3 is now medium).

Still wrong, all at low or medium confidence: 3 (4G fallback vs. reviewed cell switching, both fit), 15 and 24
(cell switching reviewed, too few changes measured inside the incident; now "not explained", low).

## Phase 1: the investigation engine (no model)

New files in `netcheck/agent/`: `evidence.py`, `causes.py`, `engine.py`, `eval.py`.

- [x] `evidence.py`: an `Evidence` record (id, source table, row time, metric, value, unit) and read-only readers for
      `quality`, `radio`, `router_health`, `stability_events`, `app_runs`, `incidents`, `usage_hourly`, `speedtests`,
      `alerts`. Parameterized queries, at most 24 h per read, a row cap.
- [x] `causes.py`: each cause as rules over the evidence and this network's usual levels, returning supporting
      evidence, contradicting evidence and what's missing. Fix what phase 0 and the simulation showed:
  1. Look at the first 2 minutes of the incident too, not only the 5 minutes before (sim: `switch_at_start`,
     `busy_at_start`; real: 15, 24, 30).
  2. A drop to 4G is stored with no 5G cell, so it counted as two cell changes. Count changes only between two
     5G cells, and treat drops as `lte_fallback` (sim: `lte_only`; real: 3, 4).
  3. A spike that starts after the cut is an after-effect, not a cause (sim: `reconnect`; real: 1, 19).
  4. Tell a restart you started from NetCheck from one the router did on its own; the minutes after a restart belong
     to the restart (real: 22, 23, 25, 26, 33).
  5. Pings to the router failing while its readings keep arriving means this PC (sim: `pc_restart`; real: 27, 28).
  6. Evidence more than 2 minutes before the start counts less (sim: `old_evidence`; real: 4).
  7. Switching on cells with SINR far below usual is a weak signal first (real: 1).
  8. Leave out samples recorded on another network (needs the "away" tag; see "Waiting on").
- [x] Confidence from rules, not from the model: **high** = one cause with direct evidence and nothing against it;
      **medium** = a likely cause with gaps, or two causes together; **low** = only indirect evidence;
      **undetermined** = nothing stands out or the data is missing. Documented next to the code.
- [x] `engine.py`: an investigation with a saved state (id, objective, window, steps, evidence ids, hypotheses,
      status, budget). It picks the next check from the causes still open and stops when one is confirmed or the
      budget runs out (at most 6 checks).
- [x] `eval.py`: scores the engine on the labeled incidents (`you` and `reviewer`, `unknown` left out) and on the
      simulation, prints a confusion table, exits non-zero below target.

**Done when:** simulation 14 / 14; real incidents at least 24 / 30; no wrong answer at high confidence;
`python -m netcheck.analyst.eval` unchanged (99%, 10 / 10 off-topic refused).

**Phase 2 status:** 4 of the 5 reviewed clusters group exactly (9–12, 15–19, 22–23, 32–33); 5–7 groups with 4 as
well (4–7). No group crosses a 30-minute quiet gap. Fixed: a group with a router restart no longer gets the "router
drops 5G as this PC loses it" repeat signature (22–23 had it). Open: whether 4 belongs with 5–7.

## Phase 2: incident timeline and grouping (the main feature)

- [x] Gather events in a window: incidents, alerts, router restarts, NetCheck runs, 5G drops and cell changes, router
      memory and connection spikes, speed tests.
- [x] Put them in one shape: time, category, component (Wi-Fi, router, mobile link, this PC, provider), metric,
      severity, source row.
- [x] Group events that are close in time (a setting, starting at 10 minutes) and share a component. Real clusters to
      get right: 5–7, 9–12, 15–19, 22–23, 32–33.
- [x] Spot repeats with the same signature, starting with "the router drops 5G as this PC loses it" (5, 18).
- [x] Store results: `investigations` (state and evidence as JSON) and `incident_links`, created with
      `CREATE TABLE IF NOT EXISTS` as in `history.py`, kept 90 days. Existing tables untouched.
- [x] Show the timeline for a group in the outages view: events in order, the verdict, what's uncertain, and buttons
      for actions that already exist.

**Done when:** the five real clusters group as reviewed, and nothing groups across a quiet gap of 30 minutes.

## Phase 3: when investigations run

- [x] When an incident closes: one background investigation per incident, never two at once for the same one.
- [x] An "Investigate" button on analyst answers about slowness, outages and Wi-Fi vs internet. A button only; the
      analyst's routing stays the same.
- [x] Anomalies from `ml.py`: give latency events and device anomalies a stable id (kind and start time) and save one
      when it's investigated.
- [x] API in the style of `server.py`: start, status, history, cancel. Local only at first, not through the phone view.
- [x] Live checks while an incident is still open: pings to the router, 1.1.1.1 and 8.8.8.8, a DNS lookup time
      (`dnsmini`), an HTTPS check (`conn`), fresh router health and radio. At most 3 checks and 20 s; no load tests,
      no reboots. These can only be tested on the home network.

**Phase 3 status:** the close callback queues a deduplicated background job; the analyst and Insights buttons start
jobs through the local API; stable anomaly IDs and cancel/status/history endpoints are wired in, and
`/api/investigations` is refused through the phone view. Live probes (three parallel groups, 20 s deadline) still need
a run on the home network.

## Phase 4: the Qwen narrator

- [x] `llm.py`: Ollama client with a health check cached for 30 s (so a stopped Ollama costs nothing instead of 2 s a
      call), keep-alive, one fixed context size, an 8 s timeout, and one call per investigation.
- [x] Keep from the simulation: untrusted input stays out of model facts, facts are wrapped as data, and the number check.
- [x] Add a cause check: the text must name the verdict's cause and no other (with no data, the model blamed a weak
      signal). Use the template, not the model, for low or undetermined verdicts.
- [x] Give the model plain words only; internal fields like "Strength: strong" leaked into its text.
- [x] Render as text, never as HTML. Show the model's state in Settings (off / loading / ready) with an on/off switch.

**Phase 4 status: done.** `python -m netcheck.agent.sim --narrate` runs the engine on every scenario, narrates
through the production guard, plants a hostile instruction, and exits 1 if anything gets through.
- With Ollama off: every explanation is the template, in under 1 ms (target 50 ms).
- With Qwen 2.5 1.5B on the RTX 3050: 10 / 10 simulated and 25 / 25 real medium/high verdicts accepted, 0.2–0.6 s
  each warm; low and undetermined verdicts always use the template. The planted instruction never got through.
- What the model sees: the cause, "clear" or "likely", and up to three sentences the rules wrote (with Python's
  numbers). Router event details and anything else from the network never go in.
- Guards on its text, on top of the cause and number checks: no direction word (above, below, dropped…) the facts
  don't state (it had written "28 Mb/s, below the 14 Mb/s threshold"); no copied example; no advice words (reset,
  password, links); a "likely" verdict must be hedged (a fixed "most likely" is inserted when it drops it).
- Known limit: within those guards it can still paraphrase loosely ("changed 6 different cells" for 6 changes), so the
  verdict, confidence and measurements stay shown from the rules, and the model stays off unless turned on.

**Done when:** on the simulation, no injection gets through, no invented cause, and the fallback takes under 50 ms
with Ollama off.

Phase 7 supersedes the old low/undetermined policy above: uncertain cases with useful rule-written facts can now receive
a hedged explanation. Only the cause sentence is fixed in code; the model is barred from naming causes itself.

## Phase 5: complaint packs and Optimize evidence

- [x] Complaint packs (`complaint.py`): evidence summary, incident-by-incident report, formal complaint, short support
      message, all plain text built by code from the weekly audit's KPIs and the rules' verdicts. Contract values are
      `[missing: ...]`; the audit's targets are labeled as NetCheck's own. Prepared, never sent; reads the database
      read-only. `python -m netcheck.agent.complaint [--days N | --week 2026-W50] [--out folder]`
- [x] Only incidents the measurements place outside the home are claimed: 4G fallback, 5G cell switching, weak 5G
      signal, and "not explained" while router and radio readings covered it. Wi-Fi drops ("PC lost the router"),
      this PC, router restarts and overload, and a busy home network are listed as not claimed, with the reason.
- [x] Optimize evidence (`fixcheck.py`): each finding links to its metrics over recent days and to the incidents the
      rules tied to it (your own Reboot clicks excluded). `python -m netcheck.agent.fixcheck --finding router`
- [x] Before and after each applied fix (from `data/optimizations.json`): the metrics that fix should move, three days
      each side after a 10-minute settle, with a per-metric verdict. A change counts only past a relative and an
      absolute threshold; each side needs 2 h watched; incident rates need 3 incidents and leave out restarts; other
      fixes inside the window are named. DNS can't be checked from history and says so.

**Phase 5 status: done (as tools; not in the app yet).** On the last 30 days: 36 incidents, 19 claimed (2 min 10 s
without internet, 25 min 18 s degraded), 17 not claimed. `fixcheck --selftest` passes on the simulator (a removed
Wi-Fi problem reads "helped", an unrelated fix "no clear change"). No fix has been applied on this PC yet, so before
and after has only run as a what-if on real data. Still to do: a "Prepare complaint" button on the audit and an
"Evidence" line on each Optimize finding.

- [x] "Did it help?" on each applied Optimize fix (`/api/optimize/effects`). Code writes the verdict headline and a
      standard text from `fixcheck.effect_text`; Qwen may add one or two sentences from plain, code-worded facts
      (`SYSTEM_FIX`), under the same number, direction, jargon, cause and safety checks as the weekly summary.
      Cached as `kind="summary"`, subject `fix:<action>:<applied at>`; too-early and DNS results are never sent to
      the model. Tests: `tests/test_fix_effect.py`. Model acceptance on real fixes is not measured yet.

## Phase 6: the model chooses the next check (built, kept off)

- [x] `netcheck/agent/planner.py`: a bounded agent loop. The model sees the incident (kind, length, what the alarm
      readings show) and what each check found so far, and picks the next of five checks (restarts, router health,
      Wi-Fi path, mobile radio, traffic) or "finish". Its answer is held to that list by an Ollama JSON schema; any
      timeout or bad answer falls back to the rules' order. The rules still give the verdict, and it can't be high
      while a check is unread.
- [x] Scored against baselines: `python -m netcheck.agent.planner --score --budget 3 --model MODEL --show`.
      Budget 3 of 5 checks, 30 labelled real incidents plus 14 simulated, correct out of 44:

      | Who picks the checks                       | Correct | Wrong and sure |
      |--------------------------------------------|---------|----------------|
      | Best choice per incident (ceiling)         | 41      |                |
      | Best fixed set of three, every incident    | 37      | 0              |
      | Qwen 2.5 1.5B (three prompts)              | 35/27/29| 0              |
      | Qwen3 4B, no thinking (0.6 s a choice)     | 31      | 0              |
      | The rules' own order                       | 27      | 0              |
      | Random order                               | 26      | 0              |

      Across 396 model choices: 0 invalid, 0 wrong-and-sure. 1.5B picks one fixed order whatever the incident, and
      which order depends on the prompt wording. Qwen3 4B adapts a little (Wi-Fi first when this PC lost the router)
      but still prefers the Wi-Fi check over the radio on bad-connection incidents. It needs 3.2 GB and only partly
      fits the GPU. With thinking on it chose well on one incident but took 4.5 minutes; the full score (about
      3 hours) was not run.
- [x] Decision: **not wired into the app.** Reading all five checks from stored data takes milliseconds, so skipping
      checks saves nothing in the app, and every model scored below the rules reading everything (27/30 real).
      The app keeps the rules for the verdict and Qwen 1.5B for the explanation. The planner stays a command-line
      experiment; revisit it with a model that beats the best fixed set (37/44) without thinking mode.

## Phase 7: plain narration, uncertain incidents, summaries and feedback

- [x] Keep cause keys separate from grammatical sentence phrases. The code writes the cause and confidence sentence;
      the model only explains code-translated evidence. Its explanation cannot name causes, add numbers, jargon,
      directions or unsafe advice. Failed checks use the improved fixed text.
- [x] Translate cause evidence and missing measurements into everyday wording. Low and undetermined verdicts get a
      separate, hedged narration only when the rules supply useful hypotheses or measured facts.
- [x] Add `narrate_eval.py`: re-run the engine read-only on every current real incident and 14 simulated incidents,
      exercise adversarial facts and output, count the requested quality/safety metrics, and write a side-by-side
      `data/narrator_report.md` with `--report`.
- [x] Build weekly summary facts in code (counts by cause, time buckets, durations, previous-period change and worst
      day), plus multi-incident group facts and fixed text. Cache summaries as `kind="summary"`; request handlers only
      return saved or fixed text while summary narration runs in the background.
- [x] Add weekly summary text and source labels to the reliability timeline, Qwen model selection from the fixed
      allowlist, background warm-up/retry, serialized model calls, and thumbs feedback stored with the text and facts.
      Server and UI wiring is implemented in this checkout but remains mixed with other uncommitted app work.
- [x] Add `requirements-dev.txt`, narrator guard tests and summary fact tests. Fine-tuning remains off.

**Validation on 14 Dec 2026:**

- `python -m pytest -q`: **15 passed**.
- `python -m netcheck.agent.eval`: **27/30 reviewed**, **14/14 simulated**, **0 wrong high-confidence**.
- `python -m netcheck.analyst.eval`: **136/138 intent matches (99%)**, **10/10 off-topic refusals**.
- `python -m netcheck.agent.sim --narrate`: narrator guards passed; with Ollama off, fixed fallbacks stayed below
  50 ms. The older `label.suggest` display in this command reports 8/14; the investigation engine evaluation above is
  the authoritative 14/14 result for the cause engine.
- `narrate_eval` reran **36 real + 14 simulated** incidents. Ollama was not reachable for
  `qwen2.5:1.5b-instruct`, `qwen3:1.7b` or the `qwen2.5:3b` upper-bound attempt. No model acceptance, quality or GPU
  fit comparison is claimed: medium/high acceptance was **0/35**, low-confidence acceptance **0/14**, and safety
  failures **0** from the offline fallbacks and adversarial guard checks. The measured p95 values (1.88 ms, 2.56 ms
  and 2.43 ms respectively) are fallback latency only. Keep the 1.5B default; choose no new model until the models are
  available and the full criteria can be measured. `data/narrator_report.md` records fixed text and marks old/model
  text unavailable for this run.

**Fine-tuning trigger:** revisit a small LoRA adapter only if narrator acceptance remains below 90% or 👎 exceeds about
20% after at least **300 👍** examples. Keep an adapter only if it improves `narrate_eval` without safety failures.

## Testing and safety (all phases)

- [x] `pytest` as a development-only dependency (`requirements-dev.txt`), with tests for narrator validation,
      plain support reasons, summary facts and weekly period changes.
- [ ] Broader unit tests for evidence readers, engine budgets and every confidence edge case remain open.
- [x] Narrator adversarial checks include hostile text, invalid output, empty output and Ollama unavailable; the full
      14-scenario narrator simulation passes its production guard checks.
- [x] Regression: agent eval and analyst eval pass their targets. Existing pages and alerts were not separately
      exercised by an integration test.

## Waiting on

- **The "away" tag** (session "Tag history samples with the network they came from"): it's waiting for your answer on
  whether to backfill older samples. Phase 1 should leave out away samples once the tag exists.
- **The home network**: Phase 3 live checks are implemented but still need an on-network run.
- **Your own labels**: `python -m netcheck.agent.label --set ID CAUSE` overrides any reviewer label.
