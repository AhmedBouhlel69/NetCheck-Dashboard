"""The claim reader: what a sentence says about which reading, role, value, time, rating and polarity."""
import pytest

from netcheck.agent.claims import Claim, events, mismatch, read


def test_a_spike_sentence_gives_each_number_its_role_and_the_time_to_the_peak():
    peak, typical = read("Your internet ping spiked to 240 ms at 14 Dec 21:40, against a typical 22 ms.")
    assert peak == Claim("ping", "peak", 240.0, "ms", "14 Dec 21:40")
    assert typical == Claim("ping", "median", 22.0, "ms")


def test_times_are_whole_tokens():
    claims = read("It spiked to 240 ms at 14 Dec 21:40.")
    assert [c.time for c in claims] == ["14 Dec 21:40"] and [c.value for c in claims] == [240.0]


def test_router_and_internet_ping_are_told_apart():
    router, internet = read("Your router ping was good, but your internet ping was poor.")
    assert (router.reading, router.rating) == ("router", "good") and (internet.reading, internet.rating) == ("ping", "poor")
    assert read("Wi-Fi ping to the router was fair.")[0].reading == "router"


def test_negation_flips_a_rating_and_zero_claims_are_values():
    (claim,) = read("Your ping was not good.")
    assert claim.rating == "good" and claim.negated and claim.level == "bad"
    assert read("No packet loss was recorded.") == [Claim("loss", "peak", 0.0, "%")]
    assert read("There were no outages.") == [Claim("uptime", "count", 0.0, "outages")]


def test_counts_periods_and_durations_are_not_confused():
    claims = read("NetCheck recorded 3 internet outages in the last 7 days, 2m 5s in total.")
    assert Claim("uptime", "count", 3.0, "outages") in claims
    assert Claim(None, "period", 7.0, "days") in claims
    assert Claim("uptime", "total", 125.0, "s") in claims
    swapped = read("NetCheck recorded 7 outages in the last 3 days, 2m 5s in total.")
    assert Claim("uptime", "count", 7.0, "outages") in swapped and Claim(None, "period", 3.0, "days") in swapped


def test_a_rating_given_to_several_readings_binds_each_and_a_cutoff_is_not_a_rating():
    claims = read("Your ping, jitter and loss were all good.")
    assert {(c.reading, c.rating) for c in claims} == {("ping", "good"), ("jitter", "good"), ("loss", "good")}
    assert read("The good range for ping is at most 80 ms.") == [Claim("ping", "limit", 80.0, "ms")]


def test_verdicts_take_their_scope_from_the_activity_named_with_them():
    assert read("Probably not great for gaming right now.") == [Claim("gaming", "verdict", rating="bad")]
    assert read("Mostly yes for video calls, with a catch.")[0] == Claim("calls", "verdict", rating="mostly")
    assert read("Your connection looks mostly fine, but one thing stands out.")[0] == Claim("overall", "verdict", rating="mostly")
    assert read("Nothing stands out as a problem in these readings.") == [Claim("overall", "verdict", rating="ok")]


def test_a_hedge_in_the_plan_must_survive_in_the_answer():
    plan = read("Your connection looks mostly fine, but one thing stands out.") + read("Packet loss reached 3% at its worst.")
    text = "Your connection looks mostly fine, but one thing stands out. Packet loss reached 3% at its worst."
    assert mismatch("Mostly fine, though one thing stands out: packet loss reached 3% at its worst.", plan, text) is None
    assert mismatch("Your connection looks fine, and packet loss reached 3% at its worst.", plan, text) == "hedge_dropped"


@pytest.mark.parametrize("fragment,kinds", [
    ("Sure, here's what I see.", set()), ("For gaming, let's look.", {"act"}), ("Your ping is fine.", {"reading"}),
    ("It was 5 ms.", {"num"}), ("Not really.", {"neg"}), ("At its best.", set()), ("Great for gaming.", {"verdict", "act"}),
])
def test_events_show_what_a_fragment_mentions(fragment, kinds):
    assert events(fragment) >= kinds and (kinds or not events(fragment) - {"role"})
