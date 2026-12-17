"""Parity checklist for merging the Analyst chat panel into the Assistant panel.

These are weak, source-level checks (there is no browser test harness): each Analyst feature must still have a hook in the
one panel and the server endpoint behind it. The strong checks were done by hand in the preview browser; see the plan,
Phase 5 "parity checklist"."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

STATIC = Path(__file__).resolve().parent.parent / "netcheck" / "static"
PANEL = (STATIC / "interpreter.js").read_text(encoding="utf-8")
SHARED = (STATIC / "analyst.js").read_text(encoding="utf-8")
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
NAV = (STATIC / "nav.js").read_text(encoding="utf-8")
OVERVIEW = (STATIC / "overview.js").read_text(encoding="utf-8")


def test_the_separate_analyst_panel_is_gone():
    assert "an-panel" not in SHARED and "an-panel" not in HTML
    assert "assistantChoices" not in SHARED and "ac-pill" not in SHARED
    assert 'role="dialog"' not in SHARED
    assert SHARED.count("createElement(\"button\")") >= 1 and "nc:assistant" in SHARED   # the one button opens the one panel


@pytest.mark.parametrize("feature,needle", [
    ("explain buttons open the panel", 'addEventListener("nc:explain"'),
    ("explain endpoint", "/api/analyst/explain?figure="),
    ("report button", 'case "report"'),
    ("report question", "Write me a report for the past 7 days"),
    ("briefing", "/api/analyst/brief?page="),
    ("page suggestion chips", "/api/analyst/suggest?page="),
    ("autocomplete", "/api/analyst/complete?q="),
    ("up-arrow question history", '"ArrowUp"'),
    ("did-you-mean answers a topic", "ask(q, null, {intent: b.dataset.intent})"),
    ("did-you-mean is learned", "/api/analyst/learn"),
    ("not what you meant", "b.dataset.fix"),
    ("investigate from an answer card", "/api/investigations"),
    ("cancel an investigation", "/cancel"),
    ("one source line under every answer", "source_line"),
    ("from-your-history button", "b.dataset.use"),
    ("posts to the one endpoint", "/api/agent/assistant/ask"),
])
def test_every_analyst_feature_has_a_hook_in_the_one_panel(feature, needle):
    assert needle in PANEL or needle in SHARED, feature


def test_cards_charts_and_copy_download_are_shared_renderers():
    for name in ("function card(", "function chart(", "data-copy", "data-download", "data-fix", "data-intent"):
        assert name in SHARED, name
    assert "card, chart" in SHARED.split(".assistant =")[1]   # exported for the panel


def test_every_entry_point_opens_the_panel():
    assert 'addEventListener("nc:analyst"' in PANEL and 'addEventListener("nc:assistant"' in PANEL
    assert 'addEventListener("nc:interpreter"' in PANEL
    assert 'dispatchEvent(new Event("nc:analyst"))' in NAV and 'dispatchEvent(new Event("nc:interpreter"))' in NAV
    assert "nc:analyst" in OVERVIEW
    assert 'e.key === "/"' in PANEL


def test_the_endpoints_behind_those_hooks_exist():
    from netcheck import server
    paths = {r.path for r in server.app.routes}
    for path in ("/api/agent/assistant/ask", "/api/analyst/explain", "/api/analyst/brief", "/api/analyst/suggest",
                 "/api/analyst/complete", "/api/analyst/learn", "/api/investigations", "/api/agent/interpret"):
        assert path in paths, path


def test_the_fix_check_pointer_and_the_investigation_trace_are_answered_by_the_assistant():
    from netcheck.agent import assistant, chat_eval as ce, chat_state
    world, analyst = ce.World(), ce.analyst_world()
    chat_state.clear()
    ask = lambda q, cid: assistant.ask(assistant.AssistantRequest(question=q, conversation=cid, facts=world.facts, notes=world.notes),
                                       ce.MockNarrator(), analyst, None, world.now.timestamp())
    fix = ask("did restarting the router fix anything", "parity-fix-000000")
    assert fix["origin"] == "fixcheck" and any(l["href"] == "#optimize" for l in fix["links"])
    period = ask("how was my uptime this week", "parity-per-000000")
    assert period["origin"] in ("history", "snapshot") and (period.get("answer") or period.get("title"))
    chat_state.clear()


def test_minimize_keeps_the_conversation_and_close_ends_it():
    assert 'case "min": minimize()' in PANEL and 'case "close": close()' in PANEL
    assert 'tool("min"' in PANEL and 'tool("close"' in PANEL
    minimize = PANEL.split("function minimize()")[1].split("function keptOff")[0]
    assert "reset()" not in minimize and "endConversation" not in minimize, "minimizing must not end the conversation"
    assert "kept = true" in minimize
    close = PANEL.split("function close()")[1].split("addEventListener(\"nc:interpreter-close\"")[0]
    assert "reset()" in close and "keptOff()" in close
    assert "minimize();   // Escape never throws a conversation away" in PANEL


def test_the_assistant_button_is_the_icon_alone():
    assert "<span>Assistant</span>" not in SHARED
    assert 'fab.innerHTML = spark;' in SHARED and 'aria-label", "Assistant"' in SHARED


def test_the_header_has_no_subtitle_and_its_buttons_never_shrink_out_of_reach():
    css = (STATIC / "interpreter.css").read_text(encoding="utf-8")
    assert "Qwen 2.5 1.5B · Local" not in PANEL and "<small>Your charts" not in PANEL
    assert re.search(r"\.ip-tools \{[^}]*flex:none", css), "the buttons keep their size"
    assert re.search(r"\.ip-title \{[^}]*min-width:0", css), "the title gives way first"


def test_dock_and_float_are_one_button_that_shows_the_other_layout():
    assert 'tool("mode"' in PANEL and 'tool("dock"' not in PANEL and 'tool("float"' not in PANEL
    assert 'case "mode": mode = mode === "dock" ? "float" : "dock"' in PANEL
    assert 'icon(toFloat ? "float" : "dock")' in PANEL


def test_the_window_motion_is_wired_in_and_respects_reduced_motion():
    motion = (STATIC / "assistant-motion.js").read_text(encoding="utf-8")
    assert HTML.index("assistant-motion.js") < HTML.index("interpreter.js"), "the motion script loads first"
    assert "prefers-reduced-motion: reduce" in motion
    # leaving plays the genie into the Assistant button, arriving plays it back out, dragging wobbles
    assert 'genie(win, fab, "out")' in PANEL and 'genie(win, fab, "in")' in PANEL and ".wobble(win" in PANEL
    # the panel works without the motion script: every call is optional-chained and hiding does not wait for it
    assert "const m = motion();\n  if (!m) return done();" in PANEL


def test_the_genie_pinches_towards_the_button_and_ends_gone():
    import json, shutil, subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = (
        "global.window={};global.matchMedia=()=>({matches:false});"
        f"require({json.dumps(str(STATIC / 'assistant-motion.js'))});"
        "const g=window.NC.assistantMotion.genieFrame;"
        "console.log(JSON.stringify([g(0,400,600,380,560),g(.5,400,600,380,560),g(1,400,600,380,560)]));"
    )
    start, mid, end = json.loads(subprocess.check_output([node, "-e", code], text=True))
    assert start["scale"] == [1, 1] and start["opacity"] == 1
    assert mid["scale"][0] < 1 and mid["scale"][1] < 1, "it shrinks as it goes"
    assert end["opacity"] == 0 and end["scale"][0] < .1 and end["scale"][1] < .05
    first = mid["clip"].split("(")[1].split(",")[0]
    assert float(first.split("%")[0]) > 0, "the top edge has already narrowed towards the button"
