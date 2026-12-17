"""How NetCheck talks to Ollama (Phase 2), against a small fake Ollama on localhost: streaming, who goes first, Stop,
what stays fixed at the start of every prompt, and how long the model is kept loaded."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from netcheck.agent import llm
from netcheck.agent.llm import Busy, Cancelled, Narrator


class Fake:
    def __init__(self, chunks=("Hello", " there."), delay=0.0):
        self.chunks, self.delay = list(chunks), delay
        self.bodies, self.disconnected, self.started = [], threading.Event(), threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                payload = json.dumps({"models": [{"name": llm.MODEL}]}).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(payload))); self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.bodies.append(body)
                fake.started.set()
                self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.end_headers()
                try:
                    for text in fake.chunks:
                        time.sleep(fake.delay)
                        self.wfile.write((json.dumps({"message": {"content": text}, "done": False}) + "\n").encode())
                        self.wfile.flush()
                    self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())
                except (BrokenPipeError, ConnectionResetError, OSError):
                    fake.disconnected.set()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(llm, "OLLAMA", f.url)
    yield f
    f.stop()


def narrator():
    return Narrator(enabled=lambda: True)


def test_an_answer_is_read_from_the_stream_and_joined(fake):
    assert narrator()._chat("{}", model=llm.MODEL, system="S", predict=40) == "Hello there."
    body = fake.bodies[0]
    assert body["stream"] is True and body["options"]["temperature"] == 0 and body["options"]["num_predict"] == 40


def test_the_start_of_every_prompt_is_the_same_and_what_changes_comes_last(fake):
    n = narrator()
    for data in ('{"question":"is it ok"}', '{"question":"what about gaming"}'):
        n._chat(data, model=llm.MODEL, system="FIXED SYSTEM PROMPT", **llm.CHAT)
    first, second = fake.bodies
    assert first["messages"][0] == second["messages"][0] == {"role": "system", "content": "FIXED SYSTEM PROMPT"}
    assert first["messages"][1] != second["messages"][1] and "is it ok" in first["messages"][1]["content"]
    assert [m["role"] for m in first["messages"]] == ["system", "user"]


def test_the_dialog_sends_the_same_system_prompt_whatever_is_asked():
    from netcheck.agent import chat_eval as ce
    from netcheck.agent.interpreter import interpret

    world = ce.World()
    seen = []

    class Recorder(ce.MockNarrator):
        def _chat(self, source, **kw):
            seen.append((kw.get("system"), kw.get("priority"), kw.get("predict")))
            return super()._chat(source, **kw)

    n = Recorder("faithful")
    for q in ("is my connection ok", "is this good enough for online gaming?", "anything weird?", "can I do zoom calls on this"):
        interpret(world.request(q, []), n)
    assert seen, "the dialog should have asked the model"
    systems = {system for system, _, _ in seen}
    assert len(systems) <= 2, "one fixed prompt per kind of call, never one built from the question or the readings"
    assert all(priority is True for _, priority, _ in seen), "every chat call goes ahead of background work"
    assert all(predict <= 150 for _, _, predict in seen)


def test_the_model_is_kept_longer_while_the_panel_is_open_and_released_after(fake):
    n = narrator()
    n._chat("{}", model=llm.MODEL, system="S")
    assert fake.bodies[-1]["keep_alive"] == llm.KEEP_ALIVE
    n.hold(True)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not any(b["keep_alive"] == llm.WARM_KEEP_ALIVE for b in fake.bodies):
        time.sleep(0.02)
    assert any(b["keep_alive"] == llm.WARM_KEEP_ALIVE for b in fake.bodies), "opening the panel loads the model"
    n._chat("{}", model=llm.MODEL, system="S", **llm.CHAT)
    assert fake.bodies[-1]["keep_alive"] == llm.WARM_KEEP_ALIVE, "answers keep it loaded while the panel is open"
    n.hold(False)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and fake.bodies[-1]["keep_alive"] != llm.KEEP_ALIVE:
        time.sleep(0.02)
    assert fake.bodies[-1]["keep_alive"] == llm.KEEP_ALIVE, "closing the panel goes back to the normal time"
    n._chat("{}", model=llm.MODEL, system="S")
    assert fake.bodies[-1]["keep_alive"] == llm.KEEP_ALIVE


def test_a_closed_tab_lets_the_hold_expire(fake, monkeypatch):
    n = narrator()
    monkeypatch.setattr(llm, "HOLD_S", 0.05)
    n.hold(True)
    time.sleep(0.2)
    n._chat("{}", model=llm.MODEL, system="S")
    assert fake.bodies[-1]["keep_alive"] == llm.KEEP_ALIVE


def test_a_waiting_chat_turn_goes_before_the_next_background_item(fake):
    fake.delay = 0.12
    n = narrator()
    order = []

    def background(i):
        n._chat("{}", model=llm.MODEL, system=f"background {i}")
        order.append(f"background {i}")

    def batch():
        for i in range(4):
            background(i)

    t = threading.Thread(target=batch); t.start()
    fake.started.wait(2)
    time.sleep(0.05)
    n._chat("{}", model=llm.MODEL, system="chat", **llm.CHAT)
    order.append("chat")
    t.join(10)
    assert order.index("chat") <= 2, order      # the item in flight finishes, then the chat, then the rest of the batch
    assert len(order) == 5


def test_a_chat_turn_gives_up_after_a_bounded_wait_and_says_busy(fake):
    fake.chunks, fake.delay = ["x"] * 20, 0.1
    n = narrator()
    t = threading.Thread(target=lambda: n._chat("{}", model=llm.MODEL, system="slow background")); t.start()
    fake.started.wait(2)
    began = time.monotonic()
    with pytest.raises(Busy):
        n._chat("{}", model=llm.MODEL, system="chat", priority=True, wait=0.3)
    assert 0.25 < time.monotonic() - began < 1.5
    t.join(10)


def test_stop_ends_the_call_and_the_connection_closes(fake):
    fake.chunks, fake.delay = ["word "] * 200, 0.05
    n = narrator()
    outcome = {}

    def chat():
        try:
            n._chat("{}", model=llm.MODEL, system="chat", **llm.CHAT)
            outcome["result"] = "finished"
        except Cancelled:
            outcome["result"] = "stopped"

    t = threading.Thread(target=chat); t.start()
    fake.started.wait(2)
    time.sleep(0.2)
    began = time.monotonic()
    assert n.cancel() is True
    t.join(3)
    assert outcome.get("result") == "stopped" and time.monotonic() - began < 1.0
    assert fake.disconnected.wait(2), "Ollama stops writing when the connection closes"
    assert n.cancel() is False and n.status()["busy"] is False
    # Stop must not carry over to the next question.
    fake.chunks, fake.delay = ["ok"], 0
    assert n._chat("{}", model=llm.MODEL, system="chat", **llm.CHAT) == "ok"


def test_stop_does_not_touch_background_work(fake):
    fake.chunks, fake.delay = ["x"] * 10, 0.05
    n = narrator()
    out = []
    t = threading.Thread(target=lambda: out.append(n._chat("{}", model=llm.MODEL, system="background")))
    t.start()
    fake.started.wait(2)
    assert n.cancel() is False
    t.join(5)
    assert out == ["x" * 10]
