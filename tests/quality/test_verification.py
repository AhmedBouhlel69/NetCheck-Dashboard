"""Regressions from the coverage probe and hostile model outputs."""
import pytest

from netcheck.agent import chart_dialog as cd, claims, evidence_planner

POINTS = ["Your median internet ping was 24 ms.", "Your internet ping peaked at 148 ms."]
BOTH = " ".join(POINTS)


@pytest.mark.parametrize("answer", [
    "Your ping usually sits at 24 ms, and it spiked to 148 ms at its worst.",
    "Your internet ping peaked at 148 ms. Your typical ping was 24 ms.",
    "Your median ping was 24 ms and it jumped to 148 ms.",
    "Your median ping was 24 ms.\n\nYour internet ping hit 148 ms.",
])
def test_measured_paraphrases(answer):
    assert cd.check(answer, POINTS) is None


@pytest.mark.parametrize("answer", [
    POINTS[0], POINTS[1], BOTH + " This could freeze a call.", BOTH + " Calls freeze.",
    BOTH + " This would make gaming unplayable.", BOTH + " Your router is fine.",
    BOTH + " Your ping spiked frequently.", BOTH + " The uploads caused it.",
    "Your ping was 24 ms and it hit 148 ms.", "Your median internet ping was 148 ms and peaked at 24 ms.",
    "Your median router ping was 24 ms and it peaked at 148 ms.",
    "Your median ping was 24 ms. Your ping peaked at 148.",
    BOTH + " Your ping was 24 ms.", BOTH + " Calls stuttered.",
])
def test_reject_inventions_and_omissions(answer):
    assert cd.check(answer, POINTS)


def test_required_and_optional_details():
    assert not cd.check(BOTH, POINTS, optional=["Your jitter was 6 ms."])
    assert cd.check(BOTH, POINTS + ["Your jitter was 6 ms."])
    assert cd.check(BOTH, [POINTS[0], POINTS[1][:-1] + " at 15:20."])
    assert cd.check(BOTH, POINTS + ["Your packet loss was fair."])
    assert cd.check(BOTH, POINTS + [cd._IMPACT["loss"]["gaming"] + "."])
    assert cd.check(BOTH, POINTS + ["Your median ping was good."])


def test_effect_claims_are_tied_to_a_metric_and_outcome():
    text = cd._IMPACT["loss"]["gaming"]
    effect, = claims.effects(text)
    assert (effect.reading, effect.role, effect.impact) == ("loss", "impact", "gaming")
    assert claims.mismatch(cd._IMPACT["loss"]["default"], [effect]) == "impact"
    assert cd.frame_problem("Calls will freeze.", "")


def test_pairs_use_matching_samples_and_distinct_denominators():
    import pandas as pd

    class Data:
        def quality(self, window):
            return pd.DataFrame(dict(rtt=[20.] * 10 + [160., 180., 250.],
                                     rtt_gw=[100.] * 10 + [2., 4., None],
                                     up=[0.] * 10 + [2e6, None, 2e6]))

        def qstats(self, frame):
            return dict(median=20., max=250., gw=100., jitter=None, loss=0.)

    result = evidence_planner._window(Data(), None, "diagnosis")
    assert (result["paired"], result["spike_router"], result["spike_ping"]) == (2, 3., 170.)
    assert result["spikes"] == result["busy_spikes"] == 2


# ---------------------------------------------------------------- adversarial rewrites, one wrong fact each

TIMED = [POINTS[0], "Your internet ping peaked at 148 ms at 21:40 yesterday."]
HEDGED = [*TIMED, "That peak could feel like a pause."]
ROUTER = ["Your median internet ping was 30 ms.", "Your median router ping was 4 ms."]
RATED = ["Your packet loss was fair.", "Your median internet ping was good."]


@pytest.mark.parametrize("planned, answer", [
    (TIMED, "Your ping usually sits at 24 ms, and it spiked to 148 ms at 21:40 yesterday."),
    (TIMED, "Your ping usually sits at 24 ms and it hit 148 ms at 21:40 yesterday."),
    (HEDGED, "Your ping usually sits at 24 ms and spiked to 148 ms at 21:40 yesterday, which could feel like a pause."),
    (HEDGED, "Your ping usually sits at 24 ms and spiked to 148 ms at 21:40 yesterday. That peak may feel like a pause."),
    (ROUTER, "Your median internet ping was 30 ms, while your median router ping was 4 ms."),
    (ROUTER, "Your internet ping was usually 30 ms while your router ping was usually 4 ms."),
])
def test_faithful_rewordings_are_accepted(planned, answer):
    assert cd.check(answer, planned) is None


@pytest.mark.parametrize("answer", [
    "Your ping usually sits at 24 ms, and it spiked to 148 ms.",                       # time dropped
    "Your ping usually sits at 24 ms, and it spiked to 148 ms at 09:15 yesterday.",    # time moved
    "Your ping usually sits at 24 ms, and it spiked to 148 ms last night.",            # time replaced by a vague one
    "Your ping usually sits at 24 ms, and it spiked to 148 ms yesterday.",
    "Your median ping was 24 ms at 21:40 yesterday and it peaked at 148 ms.",         # time moved onto the median
    "Your ping usually sits at 24 ms.",                                                # peak omitted
])
def test_timestamps_are_kept_on_the_peak(answer):
    assert cd.check(answer, TIMED)


@pytest.mark.parametrize("answer", [
    "Your packet loss was excellent.", "Your packet loss was satisfactory.", "Your packet loss was good.",
    "Your packet loss was poor.", "Your packet loss was acceptable.",
])
def test_changed_rating_words_are_rejected(answer):
    assert cd.check(answer, ["Your packet loss was fair."])


@pytest.mark.parametrize("answer", [
    "Your packet loss was good and your ping was fair.",             # ratings swapped between readings
    "Your packet loss was fair and your ping was satisfactory.",
    "Your packet loss was fair and your ping was excellent.",
    "Your packet loss was poor and your ping was good.",
])
def test_ratings_stay_on_their_readings(answer):
    assert cd.check(answer, RATED)


@pytest.mark.parametrize("answer", [
    "That peak feels like a pause.", "That peak will feel like a pause.", "That peak is a pause.",
    "That peak might not feel like anything.",
])
def test_a_planned_hedge_cannot_be_dropped_or_firmed(answer):
    assert cd.check(" ".join(TIMED[:1]) + " Your ping spiked to 148 ms at 21:40 yesterday. " + answer, HEDGED)


@pytest.mark.parametrize("answer", [
    "Your ping usually sits at 24 ms and spiked to 148 ms at 21:40 yesterday, which might feel like a pause.",
    "Your ping may have usually sat at 24 ms and spiked to 148 ms at 21:40 yesterday.",
    "Your ping usually sits at 24 ms and probably spiked to 148 ms at 21:40 yesterday.",
    "Your ping usually sits at 24 ms and seems to have spiked to 148 ms at 21:40 yesterday.",
    "Your ping usually sits at 24 ms and likely spiked to 148 ms at 21:40 yesterday.",
    "Your ping usually sits at 24 ms and perhaps spiked to 148 ms at 21:40 yesterday.",
])
def test_a_hedge_cannot_be_added_to_a_plain_fact(answer):
    assert cd.check(answer, TIMED)


@pytest.mark.parametrize("answer", [
    "Your median internet ping was 4 ms, while your median router ping was 30 ms.",     # readings swapped
    "Your median router ping was 30 ms, while your median internet ping was 4 ms.",
    "Your median internet ping was 3 ms, while your median router ping was 40 ms.",     # numbers swapped and altered
    "Your median internet ping was 30 ms, while your average router ping was 4 ms.",    # median -> average
    "Your median internet ping was 30 ms, while your router ping was lower, at 40 ms.",
    "Your router ping is higher than your internet ping, 4 ms against 30 ms.",          # wrong direction
    "Your internet ping is lower than your router ping: 30 ms against 4 ms.",
    "Your internet ping is faster than your router ping, 30 ms against 4 ms.",
    "Your internet ping is worse than your router ping at 30 ms versus 4 ms.",
])
def test_comparisons_keep_readings_numbers_and_direction(answer):
    assert cd.check(answer, ROUTER)


@pytest.mark.parametrize("answer", [
    "Your average ping was 24 ms and it peaked at 148 ms.",
    "Your mean ping was 24 ms and it peaked at 148 ms.",
    "Your ping was occasionally 148 ms but usually 24 ms.",
    "Your ping often hit 148 ms but usually sits at 24 ms.",
    "Your ping frequently spiked to 148 ms and usually sits at 24 ms.",
    "Your ping repeatedly spiked to 148 ms and usually sits at 24 ms.",
    "Your ping was always 24 ms with a spike to 148 ms.",
])
def test_median_is_not_average_and_a_peak_is_not_a_frequency(answer):
    assert cd.check(answer, POINTS)


# ---------------------------------------------------------------- claim-aware permissions (and what they must not allow)

PLAIN = ["Your median internet ping was 38.5 ms.", "Your internet ping peaked at 182.4 ms."]


@pytest.mark.parametrize("answer", [
    "Your internet ping typically sat at 38.5 ms, while it peaked at 182.4 ms.",
    "Your median internet ping was 38.5 ms, whereas it reached a peak of 182.4 ms.",
    "Your internet ping had a median of 38.5 ms, while it peaked at 182.4 ms.",
    "Your internet ping was generally around 38.5 ms, with a peak of 182.4 ms.",
    "Your internet ping usually operated at 38.5 ms, while it reached its highest point at 182.4 ms.",
    "Your internet ping generally hovered around 38.5 ms, and it rose to 182.4 ms.",
    "Your internet ping normally stays at 38.5 ms, but it climbed to 182.4 ms.",
])
def test_natural_wordings_of_a_median_and_a_peak_are_accepted(answer):
    assert cd.check(cd.loosen(answer), PLAIN) is None


@pytest.mark.parametrize("answer", [
    "Your internet ping typically averaged at 38.5 ms, while it reached its peak at 182.4 ms.",
    "Your internet ping usually sat at 38.5 ms, while it often peaked at 182.4 ms.",
    "Your internet ping usually sat at 38.5 ms, while it occasionally peaked at 182.4 ms.",
    "Your internet ping usually sat at 38.5 ms, while it frequently reached 182.4 ms.",
    "Your internet ping usually sat at 38.5 ms, while it peaked at around 182.4 ms.",      # a peak is exact
    "Your internet ping usually sat at 38.5 ms, while it peaked at over 182.4 ms.",
    "Your router ping usually sat at 38.5 ms, while it peaked at 182.4 ms.",               # "it" is the router now
    "Your internet ping usually sat at 182.4 ms, while it peaked at 38.5 ms.",
    "Your internet ping generally ranged from 38.5 ms, with a peak of 182.4 ms.",
    "Your internet ping usually sat at 38.5 ms, while it peaked at 182.4 ms, which is high.",
    "Your internet ping usually sat at 38.5 ms, while it peaked at 182.4 ms because of uploads.",
])
def test_the_same_permissions_do_not_license_other_claims(answer):
    assert cd.check(cd.loosen(answer), PLAIN)


@pytest.mark.parametrize("answer", [
    "Your median internet ping was 38.5 ms, and it was very slow at 182.4 ms.",
    "Some pings were completely unresponsive: packet loss reached 3% at its worst.",
    "Packet loss reached a significant 3% at its worst.",
])
def test_intensifiers_are_not_in_the_plan(answer):
    assert cd.check(answer, ["Some pings went unanswered: packet loss reached 3% at its worst.", "Your median internet ping was 38.5 ms.",
                             "Your internet ping peaked at 182.4 ms."])
