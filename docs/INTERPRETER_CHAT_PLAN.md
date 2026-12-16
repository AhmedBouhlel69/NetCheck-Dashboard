# Interpreter as a chat: plan

Planned 2026-12-16. Goal: the Interpreter should feel like chatting with someone who knows this network. Answers
should appear as they're written, vary their wording, follow the conversation and cover the whole app, not only the
picked charts. The rule from the investigation work stays the same: **code finds every fact, number, rating and cause;
Qwen only chooses the words, and every sentence it writes is checked before it is shown.**

## Where it stands

How a question is answered today (`netcheck/agent/interpreter.py`, `chart_dialog.py`, `chart_chat.py`,
`static/interpreter.js`):

1. Patterns sort the question into one of 13 intents (status, overview, problems, use, why, when, compare, advice,
   simplify, more, other, smalltalk, unknown). When none match, Qwen picks one through a JSON schema.
2. Code writes the answer as a list of points from the picked charts' readings.
3. Qwen rewords the points (`chart_dialog.reply`). `chart_dialog.accepts` rejects the wording if it uses any rating,
   level, cause, action or negation word that isn't in the points. A rejected wording shows the points as they are.
4. The page waits for the whole answer, then shows it. It sends the last 4 turns back each time, each answer cut to
   600 characters.

Why that doesn't feel like a chat:

| Problem | Where |
|---|---|
| Nothing appears until the whole answer is written and checked | `_chat` uses `stream: false`; the page awaits one JSON reply |
| Strict word checks: "fine" for "good", "smooth", "overall" reject the answer | `accepts`: `_GRADES`, `_LEVEL`, `_NEGATION` |
| The standard text is the same each time (temperature 0, fixed templates) | `chart_dialog` planners |
| Only the picked charts are known; history, devices and outages get "nothing about this in the selected charts" | `chart_chat.retrieve`, `reason: "outside"` |
| Short memory: follow-ups depend on regex and 4 trimmed turns | `Turn`, `understand` |
| If Qwen is writing a background explanation, the chat falls back at once | `_slot.acquire(blocking=False)`, `state["busy"]` |

**What we already know about the model** (from `AGENT_PLAN.md`): Qwen 2.5 1.5B picked the right topic 62% of the time,
against 99% for the analyst's TF-IDF model. It called 1 of the 2 tools a two-part question needed. It obeyed a hostile
device name unless names were masked. So Qwen does not route questions on its own here, and nothing from the network
reaches it unmasked.

## Decisions (defaults, change before Phase 3 and 6 if you disagree)

- **Scope: the whole app.** The Interpreter can answer from the picked charts, the Analyst, investigations, the
  glossary and fix checks (Phase 3). The picked charts stay the first source when the question is about them.
- **Model: Qwen 2.5 1.5B stays the default.** A larger chat-only model is an optional experiment (Phase 6), kept only
  if it fits the GPU and beats 1.5B on the chat eval.
- Routing is done by code: patterns plus the Analyst's intent model. Qwen may only pick from a fixed list when both
  are unsure, as it does now.
- Every new behaviour also works with Ollama off. Then it uses the standard text, which Phase 5 makes more natural.

## Phase 0: measure first

Nothing changes until we can tell whether a change helped.

- [ ] `netcheck/agent/chat_eval.py`: scripted multi-turn conversations (about 40), run against the simulator's
      history (`sim.build`) and a fixed chart snapshot. They cover follow-ups ("and yesterday?", "the other one",
      "no, I meant upload"), small talk, off-topic questions, questions outside the picked charts, "is it OK for
      gaming", why/when, and hostile text in device names.
- [ ] Count, per run:

      | Metric | Meaning |
      |---|---|
      | wrong facts | a number, rating, cause or advice not in the code's facts. **Must stay 0.** |
      | model acceptance | share of answers where Qwen's wording was shown |
      | rejection reasons | which check rejected it, counted |
      | dead ends | "I don't have that" when NetCheck does have it somewhere |
      | follow-up resolved | the follow-up was answered about the right reading and time |
      | repeats | an answer that repeats the previous one word for word |
      | first words | time until the first sentence shows (with Ollama) |

- [ ] Log rejection reasons from the live app too, next to the narrator's in `ai_overview`.
- [ ] Record the baseline in this file. Needs Ollama running with `qwen2.5:1.5b-instruct`; the last narrator eval
      couldn't reach it.

## Phase 1: answers that appear as they're written

- [ ] `Narrator.stream(...)`: `stream: true` to Ollama, yielding text as it arrives. Keep the same options, stop
      words and serialized calls.
- [ ] Check sentence by sentence: once a sentence is finished, `accepts` checks it against the points (and the
      sentences already shown). If it passes, show it. If one fails, stop the model and finish with the code's
      remaining points, so nothing unchecked ever appears.
- [ ] `POST /api/agent/interpret/stream`: server-sent events (`sentence`, `done` with sources and source labels,
      `fallback`). The old endpoint stays for tests and older tabs.
- [ ] `interpreter.js`: read the stream with `fetch` + `ReadableStream`, add sentences as they come, show a typing
      dot meanwhile, and keep Stop working (abort the request, which stops the model call).
- [ ] With Ollama off, show the standard text at once. No fake typing.
- **Done when:** the first sentence shows in under 1.5 s once the model is loaded, and wrong facts stay 0.

## Phase 2: the chat comes first, and remembers the conversation

- [ ] Load the model when the Interpreter panel opens (`warm_up`). Keep it loaded while the panel is open.
- [ ] The chat goes first: while a question is being answered, background explanations wait. They hold the model
      lock between items, not for the whole batch. The chat waits up to ~3 s for the model instead of falling back
      at once on `busy`.
- [ ] Conversation state on the server (`chat_state.py`), keyed by a conversation id the page holds; deleted when
      the panel closes or after 30 minutes idle. It holds:
      - the readings in focus, most recent first (what "it", "that one", "the other one" mean)
      - the time window in play ("and yesterday?" keeps the topic and changes the window)
      - what has already been said, so "tell me more" gives something new and answers don't repeat
      - an open clarifying question and its options
- [ ] Clarifying questions: when a question fits two readings equally ("ping" with both router and internet ping
      picked), ask "Do you mean the ping to your router or to the internet?" with both as chips. Ask at most one in a
      row; after that, answer the most likely one and say which.
- [ ] Corrections: "no, I meant upload" / "not that one" swap the topic or reading and answer again.
- [ ] Follow-up chips after each answer, from the code's plan (what's worth asking next about these facts).
- **Done when:** follow-up resolved ≥ 90% on the eval, with no new wrong facts.

## Phase 3: answers from the whole app

The question picks where the facts come from. Code fetches the facts, Qwen only words them.

| Source | Answers | From |
|---|---|---|
| Picked charts | "is this spike bad", "compare these" | today's `chart_dialog` / `chart_assessment` |
| Analyst | history, times, devices, data use, speed, forecast | `analyst.nlu` + `analyst.answers` |
| Investigations | "why did it drop last night", "what caused the outages this week" | saved verdicts, timeline, weekly summary |
| Glossary | "what is jitter" | `static/glossary.json` |
| Fix checks | "did the upload cap help" | `fixcheck.before_after` + `effect_text` |

- [ ] Router: picked charts first when the question names a picked reading or points at one ("this", "that spike").
      Otherwise use the Analyst's intent model (27 intents, 99% on its eval) and its time and device parsing. If
      that is also unsure, Qwen picks from the fixed source list through a JSON schema, as the classifier does now.
- [ ] Each source returns code-written points plus its sources (for the evidence links). The Analyst's answers
      already have sentences, key figures and follow-ups, so they become points directly.
- [ ] Mask names before Qwen: device names, network names and anything from DHCP become "Device A", "Device B";
      they're put back only after the wording passes the checks. Hostile names are part of the eval.
- [ ] Mixed questions ("is my ping OK and who's using the data?"): split on "and"/"also" when both halves find a
      source; answer both in order. At most two parts.
- [ ] Off-topic questions (weather, jokes) get a short friendly reply about what NetCheck can help with, plus chips.
      The Analyst's 10/10 off-topic refusals must still pass.
- **Done when:** dead ends fall by at least half on the eval, and wrong facts stay 0.

## Phase 4: a check that allows natural wording

Loosen what is safe to loosen; keep the rest exactly as strict.

- [ ] Same-meaning words: map rating words into groups (good ≈ fine ≈ healthy; poor ≈ bad; fair ≈ okay but not
      great) and topic words likewise (choppy → jitter, lag → ping). A word passes when its group matches the
      points', not only the exact word.
- [ ] Harmless words: allow openers and links that state nothing ("Sure", "Overall", "Good news", "On the other
      hand", "So far") through a short fixed list.
- [ ] Unchanged: no new numbers, times, directions, causes, actions or advice; a rating only next to the reading it
      belongs to; no markup; the safety words.
- [ ] Re-run Phase 0. Keep each loosening only if acceptance rises and wrong facts stay 0.
- **Done when:** model acceptance ≥ 80% on the eval (baseline from Phase 0).

## Phase 5: standard text that sounds like a reply

People with Ollama off only ever see this text, so it should read well on its own.

- [ ] 3–4 wordings per answer shape (status, problems, use, why…), picked so two turns in a row never use the same
      one. Picked by a hash of the turn, so tests stay repeatable.
- [ ] Openers that echo the question ("For gaming, …", "Since yesterday, …") and links between points ("and", "but",
      "while") instead of one sentence per point.
- [ ] Small talk and thanks with a few variants and a chip to carry on.
- **Done when:** repeats = 0 on the eval and the text reads naturally in a review of 20 answers.

## Phase 6 (optional): a bigger model for chat only

- [ ] Allow a second tag in `MODEL_OPTIONS` used only for chat wording (e.g. `qwen2.5:3b-instruct`). Background
      explanations stay on 1.5B. Only one model in memory at a time; switching unloads the other.
- [ ] Run the chat eval with both. Keep the larger one only if it fits the 4 GB GPU with the panel open, the first
      sentence still shows in under 2 s, acceptance is clearly higher, and wrong facts stay 0.
- [ ] Settings: "Chat model" with the measured numbers next to each option.

## Testing and safety (all phases)

- [ ] Unit tests for each new piece: streaming check and stop, conversation state (references, windows, expiry),
      clarifying questions, the source router, name masking and unmasking, word groups.
- [ ] `chat_eval` also runs inside `pytest` with a mocked model (fixed replies, including bad ones), so it works without
      Ollama; the real-model run is a separate command whose numbers are written here.
- [ ] Existing gates stay green: `pytest`, `analyst.eval` (136/138, 10/10 off-topic), `agent.eval` (27/30, 14/14,
      0 wrong-high), `narrate_eval` safety 0, `fixcheck --selftest`.
- [ ] Nothing from the network reaches the model unmasked; the conversation state holds no raw device text.

## Order and size

| Phase | Size | Depends on |
|---|---|---|
| 0 Measure | small | Ollama running for the real-model numbers |
| 1 Streaming | medium | 0 |
| 2 Priority and memory | medium | 0 |
| 3 Whole-app answers | large | 2 (conversation state) |
| 4 Natural-wording check | small | 0, ideally after 3 |
| 5 Standard text | small | none, can run any time |
| 6 Bigger model | small | 0, 4 |

Phases 1, 2 and 5 can be built in parallel. Phase 3 changes the most code and gives the biggest gain.

## Waiting on

- **Ollama running** with `qwen2.5:1.5b-instruct`, for the Phase 0 baseline and every "done when" above.
- **Your call on the two decisions** above (whole-app scope, optional bigger model).
