"""A third set of conversations, written after the router (Phase 5) was built and never tuned against.

The held-out set was frozen with Phase 1, but the router's first failures were read off it, so its numbers are no longer an
unbiased measure of the router. These conversations were written afterwards, once, with the phrasing and gold labels fixed
before the first run. Run it for the number; do not change the router to fit it. Only a wrong gold label may be edited.
"""
from .chat_eval import Conv, F, T

FRESH = [
    Conv("f-ok", [T("yo is my internet ok", verdict=("overall", "mostly")), F("thanks a lot", src="talk")], "overview"),
    Conv("f-router-lat", [T("how is my router latency", read=("router",))], "status"),
    Conv("f-monday-loss", [T("was there any loss on monday", src="history", win="monday", read=("loss",))], "history"),
    Conv("f-bandwidth", [T("which gadget is eating my bandwidth", src="history")], "history"),
    Conv("f-tv-night", [T("how much data did the tv burn last night", src="history", win="last night", dev=("Living room TV",))], "history"),
    Conv("f-dl-high", [T("what time was the download highest", read=("download",))], "status"),
    Conv("f-182", [T("is it normal that my ping hit 182 ms", read=("ping",))], "status"),
    Conv("f-uptime-24", [T("what was the uptime over the last 24 hours", read=("uptime",))], "status"),
    Conv("f-temp", [T("whats the temperature outside", src="none")], "off-topic"),
    Conv("f-fact", [T("tell me a fun fact about whales", src="none"), T("is my jitter ok", read=("jitter",))], "off-topic"),
    Conv("f-morning", [T("good morning", src="talk"), T("how's my internet ping", read=("ping",))], "talk"),
    Conv("f-dns", [T("did the dns thing I changed help", src="fixcheck")], "fixcheck"),
    Conv("f-dbm", [T("what is dbm", src="glossary")], "glossary"),
    Conv("f-cap", [T("when will we hit our data cap", src="history")], "history"),
    Conv("f-speedtest", [T("what was my last speed test", src="history")], "history"),
    Conv("f-jitter-night", [T("how about the jitter", read=("jitter",)), F("and last night?", src="history", win="last night", read=("loss",))], "follow-up"),
    Conv("f-two", [T("how's my jitter, and which device used the most data today", parts=("snapshot", "history"), read=("jitter",))], "two-part"),
    Conv("f-laptop-tv", [T("how much did the laptop use today", src="history", win="today", dev=("Work laptop",)),
                         F("and the tv?", src="history", win="today", dev=("Living room TV",))], "follow-up"),
    Conv("f-zoom", [T("is zoom going to work tonight", read=("loss", "jitter"), verdict=("calls", "mostly"))], "use"),
    Conv("f-sorry", [T("how is the download", read=("download",)), F("sorry I meant the upload", read=("upload",))], "follow-up"),
    Conv("f-router-slow", [T("is it just me or is the router slow", read=("router",))], "status"),
    Conv("f-best-hours", [T("which hours are best for streaming", src="history")], "history"),
    Conv("f-who-wifi", [T("who is using the wifi right now", src="history")], "history"),
    Conv("f-online", [T("is the work laptop online", src="history", dev=("Work laptop",))], "history"),
    Conv("f-simple", [T("is my loss ok", read=("loss",)), F("can you say that more simply", read=("loss",))], "follow-up"),
]
