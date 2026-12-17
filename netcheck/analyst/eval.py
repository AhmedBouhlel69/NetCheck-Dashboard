"""How well the analyst understands questions. Run:  python -m netcheck.analyst.eval

Scores the intent model on phrasings it never trained on (none of these may be copied into intents.TRAIN), checks that
off-topic questions are refused, and checks time and device parsing against known answers.
"""
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from . import nlu

EVAL = {
    "status": ["is the internet working ok", "how is our network today", "everything alright with the connection",
               "give me the current status", "how are we doing internet wise", "is the network ok at the moment",
               "summary of my connection please", "any issues with the internet now"],
    "why_slow": ["why does netflix keep pausing", "the internet is crawling why", "why did my zoom call freeze",
                 "what is making the connection laggy", "why is gaming so laggy tonight", "why is everything loading slowly",
                 "what caused the slowdown yesterday", "why is the ping bad"],
    "wifi_or_internet": ["is the slowness from my wifi or from the provider", "is my wifi to blame",
                         "is the fault with the mobile operator", "problem in my house or outside",
                         "is the router to pc link ok", "could it be the wifi"],
    "latency": ["what's the ping like today", "highest ping this week", "how much latency did I have last night",
                "ping at 8pm yesterday", "what is my average latency", "lowest latency yesterday", "latency in the morning",
                "how high did the ping go today"],
    "loss_jitter": ["any packet loss yesterday", "how much jitter today", "were packets lost last night",
                    "is the line stable today", "packet loss this morning", "how stable is my internet this week",
                    "average jitter"],
    "speed": ["what speed am I getting", "last speed test result", "download speed this week", "how quick is my connection",
              "what's my upload speed", "best speed test ever", "average speed of my tests"],
    "traffic": ["how much traffic right now", "is the network busy", "what is the current throughput",
                "peak traffic today", "how loaded is the line", "busiest hour yesterday"],
    "data_used": ["how much data have we used today", "how many gb did we use yesterday", "data usage this week",
                  "total consumption this month", "how much did we download last night", "data used on sunday",
                  "how much internet did we use in the past 3 days"],
    "plan": ["how much of my plan is left", "will we run out of data this month", "remaining gigabytes",
             "am I going to exceed my data plan", "when does my data run out", "how much can we use daily"],
    "forecast": ["predicted data use for tonight", "how much will we use in the next 24 hours", "usage forecast for today",
                 "expected usage tomorrow", "what's the forecast"],
    "top_devices": ["which device used the most data today", "who used the most internet yesterday",
                    "top data users this week", "what device is using all the data", "which gadget downloads the most"],
    "device": ["how much did the tv use today", "is the camera online", "what is the laptop doing",
               "how much data did the console use", "tell me about the printer"],
    "devices_online": ["how many devices are on the wifi", "list everything connected", "are there unknown devices",
                       "who is connected to my network", "any new device today"],
    "unusual": ["did anything weird happen", "any unusual events this week", "anything abnormal last night",
                "were there any spikes today", "anything worth knowing"],
    "outages": ["did the internet go down this week", "when was the last outage", "how many outages yesterday",
                "was there any downtime today", "did we lose internet last night"],
    "uptime": ["how reliable was the connection this week", "uptime last 30 days", "what percentage of time was it online",
               "availability this month"],
    "signal": ["how good is my signal", "what's the sinr now", "is the reception ok", "how strong is the 5g signal",
               "what is the rsrp"],
    "drops_5g": ["how many times did 5g drop today", "why do we fall back to 4g", "is 5g dropping a lot",
                 "why does the router lose 5g"],
    "placement": ["where is the best place to put my router", "how can I get better reception",
                  "should the router be near a window", "best location for the modem"],
    "best_time": ["when is the best time to play online", "what hour is best for video calls",
                  "when is latency lowest", "best time to download a big game"],
    "optimize": ["how do I make my internet faster", "what improvements do you suggest", "how can I fix the lag",
                 "any recommendations for my connection"],
    "trust": ["how accurate are your predictions", "should I believe the forecast", "how good is the lag model",
              "can I rely on these numbers"],
    "define": ["what does sinr stand for", "what is jitter", "what's a dbm", "what is packet loss", "explain bufferbloat",
               "what is an ip address"],
    "report": ["write a report", "make me a weekly summary report", "report to send to my internet provider",
               "create a report for this month"],
    "capabilities": ["what can you help with", "what kind of questions can I ask", "how does this work"],
    "greeting": ["hello there", "thanks a lot", "good evening"],
    "out_of_scope": ["what's the score of the game", "who is the best football player", "give me a recipe for couscous",
                     "how do I learn english", "what is the weather in paris", "write me a love letter",
                     "how much is an iphone", "tell me a story", "what day is christmas", "solve x plus 3 equals 5"],
}

# Topics added with the merged Assistant (Phase 5), scored on their own so the line above keeps meaning what it did.
EVAL_NEW = {
    "activity": ["can I play valorant on this connection", "is the line good for a teams meeting", "will 4k streaming work fine",
                 "good enough for working from home", "can we video chat without it freezing", "is this ok for twitch",
                 "will my online game lag"],
    "fixcheck": ["did the change I made help", "was resetting the modem useful", "is it better since I changed the settings",
                 "did the dns tweak do anything", "did that fix work", "has the reboot improved anything"],
}

# (text, expected label start) checked at a fixed "now": Sunday 29 Nov 2026, 15:30
NOW = datetime(2026, 11, 29, 15, 30)
TIME_CASES = [
    ("worst ping yesterday evening", "yesterday evening", (28, 18), (29, 0)),
    ("latency last night", "last night", (28, 18), (29, 6)),
    ("data at 9pm", "yesterday 21:00", (28, 21), (28, 22)),
    ("ping today at 10am", "today 10:00", (29, 10), (29, 11)),
    ("usage between 8 and 10pm yesterday", "yesterday 20:00", (28, 20), (28, 22)),
    ("usage this week", "this week", (23, 0), (29, 15)),
    ("usage last week", "last week", (16, 0), (23, 0)),
    ("ping in the past 3 days", "the last 3 days", (26, 15), (29, 15)),
    ("data on saturday evening", "Saturday evening", (28, 18), (29, 0)),
    ("signal this morning", "this morning", (29, 6), (29, 12)),
    ("forecast for tomorrow", "tomorrow", (30, 0), (1, 0)),
    ("ping right now", "right now", (29, 15), (29, 15)),
]


def check_times() -> int:
    bad = 0
    for text, label, s, e in TIME_CASES:
        ws = nlu.parse_times(text, NOW)
        w = ws[0] if ws else None
        got = (datetime.fromtimestamp(w.start), datetime.fromtimestamp(w.end)) if w else None
        ok = w is not None and w.label.startswith(label) and (got[0].day, got[0].hour) == s and (got[1].day, got[1].hour) == e
        bad += not ok
        print(f"  {'ok ' if ok else 'BAD'} {text!r:42} -> {w.label if w else None!r} {got[0]:%a %H:%M}–{got[1]:%a %H:%M}" if w else f"  BAD {text!r} -> nothing")
    return bad


DEVS = [{"mac": "1", "name": "Living room TV", "type": "TV / media"}, {"mac": "2", "name": "Phone Sam", "type": "Phone / tablet"},
        {"mac": "3", "name": "Work laptop", "type": "Computer"}, {"mac": "4", "name": "Camera garden", "type": "Camera"},
        {"mac": "5", "name": "Camera door", "type": "Camera"}, {"mac": "6", "name": "DESKTOP-K2", "type": "This PC", "is_self": True}]
DEVICE_CASES = [("how much did the living room tv use", ["1"]), ("sam's phone usage", ["2"]), ("is the tv on", ["1"]),
                ("how much did the cameras use", ["4", "5"]), ("data of this pc", ["6"]), ("how does it work", []),
                ("the livng room tv today", ["1"]), ("which device uses most", [])]


def check_devices() -> int:
    bad = 0
    for text, want in DEVICE_CASES:
        got = sorted(d["mac"] for d in nlu.find_devices(text, DEVS)[0])
        ok = got == sorted(want)
        bad += not ok
        print(f"  {'ok ' if ok else 'BAD'} {text!r:42} -> {got}")
    return bad


def main() -> int:
    with TemporaryDirectory() as tmp:  # never the household's own corrections: score the shipped model only
        model = nlu.IntentModel(Path(tmp) / "learned.json")
        model.fit()
        terms = []
        try:
            import json
            terms = json.loads((Path(__file__).resolve().parent.parent / "static" / "glossary.json").read_text("utf-8"))["terms"]
        except Exception:
            pass
        total = right = oos_total = oos_right = unsure = new_total = new_right = 0
        misses, conf = [], Counter()
        for want, qs in EVAL_NEW.items():
            for q in qs:
                got = nlu.classify(model, q, devices=DEVS, terms=terms, context=None, now=NOW)["intent"]
                new_total += 1
                new_right += got == want
                if got != want:
                    misses.append((want, got, 0.0, q))
        for want, qs in EVAL.items():
            for q in qs:
                r = nlu.classify(model, q, devices=DEVS, terms=terms, context=None, now=NOW)
                got, p = r["intent"], r["prob"]
                if want == "out_of_scope":
                    oos_total += 1
                    oos_right += got == "out_of_scope"
                else:
                    total += 1
                    right += got == want
                    unsure += p < 0.30
                if got != want:
                    misses.append((want, got, p, q))
                    conf[(want, got)] += 1
    print(f"Intent accuracy on unseen phrasings: {right}/{total} = {100 * right / total:.0f}%   (low-confidence answers: {unsure})")
    print(f"Off-topic questions refused:         {oos_right}/{oos_total} = {100 * oos_right / oos_total:.0f}%")
    print(f"Assistant topics (activity, fix checks): {new_right}/{new_total}")
    for want, got, p, q in misses:
        print(f"  miss: {q!r:55} wanted {want:16} got {got:16} p={p:.2f}")
    print("Time expressions:")
    tb = check_times()
    print("Device names:")
    db = check_devices()
    return 0 if right / total >= 0.9 and oos_right == oos_total and new_right >= new_total - 1 and not tb and not db else 1


if __name__ == "__main__":
    sys.exit(main())
