# One Assistant as a chat: plan

Planned 2026-12-16, rewritten the same day after an audit. Goal: one Assistant that feels like chatting with someone
who knows this network, built from what each part does best. The Analyst's TF-IDF model understands questions; code
finds every fact; Qwen 2.5 1.5B only makes the words sound natural. The rule from the investigation work stays the
same: **code finds every fact, number, rating and cause; Qwen only chooses the words, and nothing it writes is shown
before it is checked.**

With a 1.5B model, most of what makes a chat feel fluid is not the model's prose. It is speed, wording that varies,
follow-ups that land on the right reading, and few dead ends. This plan works on those first and asks less of Qwen,
not more.

## Where it stands

There are two assistants behind the **Assistant** button, and the user picks one.

| | Interpreter | Analyst |
|---|---|---|
| Knows | the charts picked in a snapshot | the whole history, devices, data use, forecast |
| Understands | regex for 13 intents; Qwen picks one through a JSON schema when nothing matches | TF-IDF + logistic regression, 27 topics, times and devices parsed by `analyst.nlu` |
| Writes | code points, reworded by Qwen when `chart_dialog.accepts` passes them | code sentences from `analyst.answers` |
| When unsure | Qwen's guess, or the points as written | *Did you mean…?* buttons, learned on this PC |
| Code | `agent/interpreter.py`, `chart_dialog.py`, `chart_chat.py`, `static/interpreter.js` | `analyst/`, `static/analyst.js` |

What gets in the way of a fluid chat:

| Problem | Where |
|---|---|
| The user has to know whether a question is about "these charts" or "my history" | the Assistant menu (`analyst.js`) |
| The Interpreter's dead ends say "ask the Analyst", and the question is lost on the way | `_ASK_ANALYST`; `interpreter.js` dispatches a bare `nc:analyst` |
| Nothing shows until the whole answer is written and checked | `_chat` uses `stream: false`; the page awaits one JSON reply |
| Up to two Qwen calls per turn, one after the other: classify, then reword | `chart_dialog.classifier`, `chart_dialog.reply` |
| The chat falls back at once when Qwen is busy with a background explanation | `slot.acquire(blocking=False)`, `state["busy"]` |
| The model unloads after 10 minutes idle, so the next question waits for a load | `KEEP_ALIVE = "10m"` |
| Same wording every time (temperature 0, fixed templates) | `llm._chat` options, `chart_dialog` planners |
| A rejected wording switches the reply to the templates' different voice | `reply` falls back to `" ".join(points)` |
| Short memory: follow-ups depend on regex and 4 trimmed turns | `Turn`, `understand` |

**What we already know about the model** (from `AGENT_PLAN.md`): Qwen 2.5 1.5B picked the right topic 62% of the
time, against 99% for the Analyst's TF-IDF model, and refused 0 of 10 off-topic questions. It called 1 of the 2 tools
a two-part question needed. It obeyed a hostile device name unless names were masked. So Qwen does not route
questions, and nothing from the network reaches it unmasked.

## The design

One panel, one pipeline. Every question goes through the same five steps.

| Step | Done by | What happens |
|---|---|---|
| 1. Clean up | code | Fix misspelt network words (`chart_dialog.correct`). Resolve "it", "that one", "and yesterday?" from the conversation state. |
| 2. Understand | code + TF-IDF | Read the question three ways (below). When unsure, ask with buttons. |
| 3. Pick a source | code | The picked charts, the history, investigations, the glossary or fix checks. |
| 4. Facts | code | Each source returns the same shape: points, key figures, evidence links, follow-ups. |
| 5. Words | Qwen, checked | Qwen rewords the points; `accepts` checks the whole answer; the checked text is shown. Otherwise code's own text is shown. |

**Reading a question three ways.** What the user is doing and what they are asking about are separate things.
"Tell me more about upload" is the act *more* plus the topic *upload*. Putting both into one list of intents would
make both worse.

| Part | Values | Found by |
|---|---|---|
| Act | ask, more, simplify, other one, correction ("no, I meant…"), compare, thanks, greeting, help | regex, as now; a small classifier later if the eval asks for it |
| Topic | the Analyst's 27 topics, plus activities (gaming, calls, streaming, work) and fix checks | TF-IDF (`analyst.nlu`) |
| Details | times, devices, readings in the snapshot, worst/best/average, thresholds | `analyst.nlu` parsing, plus the snapshot's readings |

**What Qwen does:** words the code's points, with a few fixed examples in the prompt, and varies them between turns.
Possibly only the opener and the links between points (Phase 5 decides).

**What Qwen does not do:** route questions, remember the conversation, split two-part questions, find or judge any
fact, or see a device or network name unmasked.

## Decisions (defaults; change before the phase named if you disagree)

- **One Assistant (Phase 4).** The Analyst's Python package stays as the engine for history answers, Briefing,
  Explain and Report. Its separate chat panel goes once the merged one passes the evals.
- **Routing by code and TF-IDF.** When unsure, ask with buttons, as the Analyst does now. Qwen's classifier
  (`chart_dialog.classifier`) stays only as an experiment that must beat the buttons on the eval.
- **Show checked text, not a raw stream.** The answer is written, checked as a whole, then shown at reading speed.
  `accepts` judges whole answers (a rating next to its reading, the lead readings all named, no repeat), so checking
  sentence by sentence while streaming can't keep it, and a failure halfway would switch voices mid-answer.
- **Qwen 2.5 1.5B stays the default.** A 3B model for chat only is optional (Phase 7).
- **Fine-tuning (Phase 6) needs your call** on two things: a stronger model writes the training replies, from
  simulator data only, never your network's; and where training runs (this PC's 4 GB GPU, or Colab).
- Everything works with Ollama off. Then it uses code's own text, which Phase 2 makes read like a reply.

## Phase 0: measure first

Nothing changes until we can tell whether a change helped.

- [ ] `netcheck/agent/chat_eval.py`: about 50 scripted multi-turn conversations, run against the simulator's history
      (`sim.build`) and a fixed chart snapshot. They cover follow-ups ("and yesterday?", "the other one", "no, I meant
      upload"), small talk, off-topic questions, history and device questions (today's dead ends), "is it OK for
      gaming", why/when, two-part questions, and hostile text in device names.
- [ ] Count, per run:

      | Metric | Meaning |
      |---|---|
      | wrong facts | a number, rating, cause or advice not in the code's facts. **Must stay 0.** |
      | dead ends | "I can't tell you that" when NetCheck has it somewhere |
      | follow-up resolved | the follow-up was answered about the right reading and time |
      | repeats | an answer that repeats the previous one word for word |
      | first words | time until the answer starts showing (with Ollama, model loaded) |
      | model acceptance | share of answers where Qwen's wording was shown |
      | rejection reasons | which check rejected it, counted |

- [ ] The eval also runs inside `pytest` with a mocked model (fixed replies, including bad ones), so it works
      without Ollama. The real-model run is a separate command whose numbers are written here.
- [ ] Log rejection reasons from the live app too, next to the narrator's in `ai_overview`.
- [ ] Record the baseline in this file. Needs Ollama running with `qwen2.5:1.5b-instruct`.

## Phase 1: speed

- [ ] Load the model when the Assistant opens (`warm_up`) and keep it loaded while the panel is open; go back to
      `KEEP_ALIVE` when it closes.
- [ ] The chat goes first: background explanations hold the model lock between items, not for a whole batch. The
      chat waits up to ~3 s for the model instead of falling back at once on `busy`.
- [ ] At most one Qwen call per turn: the classify call goes once Phase 4 routes with TF-IDF (until then it runs
      only when patterns find nothing, as now).
- [ ] Keep the prompt's start fixed (system prompt, then the examples) and put what changes (points, question,
      earlier turns) at the end, so Ollama can reuse its cache. Keep `num_predict` near what an answer needs.
- [ ] Show the checked answer at reading speed, with a typing dot while it is being written. Stop aborts the request,
      which stops the model call. With Ollama off, show code's text at once, with no typing.
- **Done when:** with the model loaded, the answer starts showing in under 2 s for half the questions and under
  3.5 s for nine in ten (to be confirmed against the baseline), and wrong facts stay 0.

## Phase 2: code's text that reads like a reply

People with Ollama off only ever see this text, and everyone sees it when Qwen's wording is rejected, so it sets the
floor for every answer.

- [ ] 3–4 wordings per answer shape (status, problems, use, why…), picked by a hash of the turn so two turns in a
      row never match and tests stay repeatable.
- [ ] Openers that echo the question ("For gaming, …", "Since yesterday, …") and links between points ("and", "but",
      "while") instead of one sentence per point.
- [ ] The same tone as the examples Qwen is given (Phase 5), so a rejected wording doesn't change the voice.
- [ ] Small talk and thanks with a few variants and a button to carry on.
- [ ] Follow-up buttons after each answer, from the code's plan (what's worth asking next about these facts).
- **Done when:** repeats = 0 on the eval and the text reads naturally in a review of 20 answers.

## Phase 3: the conversation's memory, kept by code

- [ ] Conversation state on the server (`chat_state.py`), keyed by a conversation id the page holds; deleted when
      the panel closes or after 30 minutes idle. It holds:
      - the readings in focus, most recent first (what "it", "that one", "the other one" mean)
      - the time window in play ("and yesterday?" keeps the topic and changes the window)
      - the devices in play ("what about the TV?" keeps the topic and changes the device)
      - what has already been said, so "tell me more" gives something new
      - an open clarifying question and its options
- [ ] Clarifying questions: when a question fits two readings equally ("ping" with both router and internet ping
      picked), ask which, with both as buttons. At most one in a row; after that, answer the likelier one and say so.
- [ ] Corrections: "no, I meant upload" / "not that one" swap the topic or reading and answer again.
- **Done when:** follow-up resolved ≥ 90% on the eval, with no new wrong facts.

## Phase 4: one Assistant

The biggest change and the biggest gain: dead ends become answers.

- [ ] One router in Python (`agent/assistant.py`), used by the panel: the three readings of the question, then the
      source. The picked charts come first when the question points at one ("this spike") or names a picked
      reading. Otherwise the history (the Analyst's answers), investigations, the glossary or fix checks.
- [ ] Add the activity and fix-check topics to the Analyst's TF-IDF model, with example phrasings. `analyst.eval` must
      stay at 136/138 or better and 10/10 off-topic refusals.
- [ ] When TF-IDF is unsure: below `CHECK`, answer and offer the alternatives as buttons; below `UNSURE`, ask *Did you
      mean…?* and learn the pick (`data/analyst_learned.json`), as the Analyst does now.
- [ ] One answer shape for every source: points, key figures, evidence links, follow-ups, and a source line ("from
      the charts you picked", or "from your history, as of 14:05"), so snapshot and live numbers never look like
      they disagree.
- [ ] History answers are shown as the Analyst writes them at first, not reworded. They hold device names, times and
      many figures; rewording them waits for name masking and Phase 5's numbers.
- [ ] Two-part questions ("is my ping OK and who's using the data?"): code splits on "and"/"also" when both halves
      find a source and answers both in order. At most two parts.
- [ ] Off-topic questions get a short friendly reply about what NetCheck can help with, plus buttons.
- [ ] The panel: one Assistant panel with the Analyst's autocomplete and suggestions. The Assistant button and `/`
      open it; Briefing, Explain and Report open it with their result. The separate Analyst chat panel goes once the
      evals pass.
- **Done when:** dead ends fall by at least half on the eval, `analyst.eval` holds, and wrong facts stay 0.

## Phase 5: a narrower, better-prompted job for Qwen

- [ ] Two or three fixed examples (points and question in, reply out) in the system prompt, in the same tone as
      Phase 2's text.
- [ ] Temperature around 0.6, seeded by a hash of the turn, so wording varies but tests stay repeatable.
- [ ] One retry with a new seed when `accepts` rejects the wording, only if Phase 1's time budget allows.
- [ ] Try a frame-only mode: code writes every sentence that states a fact; Qwen writes only the opener and the links
      between them, checked to contain no number, time, rating, topic, cause or action. Compare it with full
      rewording on acceptance, wrong facts and a review of 20 answers; keep the better one.
- [ ] Small, safe loosening only: openers and links that state nothing ("Sure", "So far", "On the other hand") from a
      short fixed list, and exact synonyms (*fine* for *good*). Nothing that moves a rating up or down a level.
- [ ] Before history answers are reworded: device names, network names and anything from DHCP become "Device A",
      "Device B" before Qwen sees them, and are put back only after the wording passes the checks.
- **Done when:** model acceptance ≥ 80% on the eval and wrong facts stay 0.

## Phase 6: fine-tune Qwen on checked replies

Teaching the model the checker's words raises acceptance without loosening any check.

- [ ] Generate 3–5k examples from the simulator: varied histories, snapshots and conversations, written by a
      generator separate from `chat_eval` so the eval stays unseen.
- [ ] A stronger model writes the replies. Keep only those `accepts` (or the frame check) passes.
- [ ] LoRA on `qwen2.5:1.5b-instruct`; export to GGUF and load it in Ollama as its own tag (e.g. `netcheck-chat`);
      add it to `MODEL_OPTIONS`.
- [ ] Keep it only if acceptance rises, the 20-answer review is better, wrong facts stay 0, and speed is unchanged.
- **Done when:** the fine-tuned tag beats the base model on the chat eval and passes every gate below.

## Phase 7 (optional): a bigger model for chat only

- [ ] Allow a second tag in `MODEL_OPTIONS` used only for chat wording (e.g. `qwen2.5:3b-instruct`). Background
      explanations stay on 1.5B. Only one model in memory at a time; switching unloads the other.
- [ ] Keep it only if it fits the 4 GB GPU with the panel open, Phase 1's time limits still hold, acceptance is
      clearly higher, and wrong facts stay 0.
- [ ] Settings: "Chat model", with the measured numbers next to each option.

## Later, if the evals ask for it

- Qwen writes new example phrasings for the TF-IDF topics offline. Keep a batch only if `analyst.eval`, measured on
  phrasings people wrote, improves; never evaluate on phrasings the model wrote.
- A small classifier for the act, if regex misses too many on the eval.

## Dropped from the first version, and why

| Dropped | Why |
|---|---|
| Streaming the model's text and checking it sentence by sentence | `accepts` judges whole answers; a failure halfway would switch voices mid-answer |
| Qwen choosing the topic when the patterns and TF-IDF are unsure | a second call per turn, and 62% against TF-IDF's 99%; buttons are instant and learn |
| Loosening the checks as the main way to raise acceptance | it trades safety for fluency; examples and fine-tuning raise acceptance without that |
| One list mixing acts and topics | "tell me more about upload" is both at once |

## Testing and safety (all phases)

- [ ] Unit tests for each new piece: the reveal and Stop, conversation state (references, windows, devices, expiry),
      clarifying questions, the three readings and the router, name masking and unmasking, the frame check.
- [ ] Existing gates stay green: `pytest`, `analyst.eval` (136/138, 10/10 off-topic), `agent.eval` (27/30, 14/14,
      0 wrong-high), `narrate_eval` safety 0, `fixcheck --selftest`.
- [ ] Nothing from the network reaches the model unmasked; the conversation state holds no raw device text.
- [ ] No real network data leaves the PC, including for Phase 6: training data comes from the simulator only.

## Order and size

| Phase | Size | Depends on |
|---|---|---|
| 0 Measure | small | Ollama running for the real-model numbers |
| 1 Speed | small | 0 |
| 2 Code's text | small | none, can run any time |
| 3 Memory | medium | 0 |
| 4 One Assistant | large | 3 |
| 5 Qwen's job | small | 0, 2 (the tone to match) |
| 6 Fine-tune | medium | 5 (prompt format, check), your call on the decisions |
| 7 Bigger model | small | 0, 5 |

Phases 1, 2 and 3 can be built in parallel. Phase 4 changes the most code and removes the most dead ends; Phase 6
raises how often Qwen's wording is shown the most.

## Waiting on

- **Ollama running** with `qwen2.5:1.5b-instruct`, for the Phase 0 baseline and every "done when" above.
- **Your call on Phase 6:** a stronger model writing training replies from simulator data, and where training runs.
