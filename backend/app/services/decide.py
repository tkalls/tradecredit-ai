"""The decide stage: a score and the policy become a decision with reasons and a memo.

Plain code writes the memo. A model could word it later behind write_memo, but the outcome, the
reasons and the score are settled before it is called.
"""

from collections.abc import Iterable

from app.domain.application import ApplicationState
from app.domain.decision import Decision, Reason
from app.domain.errors import PermanentError
from app.domain.policy import Policy
from app.domain.ports import DecisionStore, ScoreStore
from app.domain.score import Factor, HardStop, Outcome, ScoreResult
from app.services.fields import field_label
from app.services.pipeline import Route, Step

TOP = 3  # factors given as reasons, and reasons quoted in the memo
MISSING = "3.7"  # the clause for a needed fact that is blank or can't be right
OPENINGS = {
    Outcome.FUND: "Fund.",
    Outcome.REFER: "Refer: a credit officer decides.",
    Outcome.DECLINE: "Decline.",
}
# Why, when the points alone settle it.
BANDS = {
    Outcome.FUND: Reason(
        "The score reaches the level we fund, no hard stop applies and nothing is missing.",
        "4.1",
        (),
    ),
    Outcome.REFER: Reason("The score is between the levels where we decline and fund.", "4.2", ()),
    Outcome.DECLINE: Reason("The score is below the level an officer can consider.", "4.3", ()),
}
INCOMPLETE = Reason("Full points on every missing fact would still leave it too low.", "4.5", ())


def decide_step(scores: ScoreStore, decisions: DecisionStore, policy: Policy) -> Step:
    """DECIDING: store the decision, then DECIDED, or NEEDS_REVIEW_DECISION for a Refer."""

    def run(application_id: str) -> Route:
        score = scores.get(application_id)
        decision = decide(score, policy)
        decisions.put(decision)
        refer = decision.proposed is Outcome.REFER
        to = ApplicationState.NEEDS_REVIEW_DECISION if refer else ApplicationState.DECIDED
        outcome = decision.proposed.capitalize()
        return Route(to, f"{outcome}, score {score.score}. {decision.reasons[0].text}")

    return run


def decide(score: ScoreResult, policy: Policy) -> Decision:
    """The decision this score leads to. Its outcome is always the scorecard's own.

    What settled the outcome comes first, then any other hard stop, missing fact and big factor.
    """
    stops, missing = _reasons(score.hard_stops), _missing_facts(score)
    movers = _reasons(_biggest_movers(score))
    settling = _reasons(_settling_stops(score))
    if score.outcome is Outcome.REFER:
        settling += missing
    why = settling or [*_points_alone(score), *movers]
    reasons = tuple(dict.fromkeys([*(settling or _points_alone(score)), *stops, *missing, *movers]))
    if unknown := {reason.clause for reason in reasons} - policy.keys():
        raise PermanentError(f"the policy has no clause {', '.join(sorted(unknown))}")
    return Decision(score.application_id, score.outcome, reasons, write_memo(score, why[:TOP]))


def write_memo(score: ScoreResult, reasons: Iterable[Reason]) -> str:
    """The outcome, why, the score, and what could change it."""
    why = [f"{reason.text.rstrip('.')} (clause {reason.clause})." for reason in reasons]
    number = f"The score is {score.score} out of 100."
    return " ".join([OPENINGS[score.outcome], *why, number, *_what_could_change(score)])


def _reasons(rules: Iterable[HardStop | Factor]) -> list[Reason]:
    return [Reason(rule.reason, rule.clause, rule.fields) for rule in rules]


def _settling_stops(score: ScoreResult) -> list[HardStop]:
    """The hard stops that set the outcome. A Refer stop doesn't explain a Decline."""
    return [stop for stop in score.hard_stops if stop.outcome is score.outcome]


def _points_alone(score: ScoreResult) -> list[Reason]:
    band = BANDS[score.outcome]
    return [band, INCOMPLETE] if score.outcome is Outcome.DECLINE and score.missing else [band]


def _missing_facts(score: ScoreResult) -> list[Reason]:
    """Why each missing fact can't be used: a factor says so itself, the rest get a sentence.

    "Missing" also covers a fact that is stated and can't be right, like a date in the future.
    """
    unmeasured = [factor for factor in score.factors if factor.value is None]
    fields: dict[str, list[str]] = {}  # by sentence, so two factors with the same gap share one
    for factor in unmeasured:
        # Too few months is one gap, "monthly_inflows", and every month there is belongs to it.
        gaps = [name for name in factor.fields if {name, _plain(name)} & set(score.missing)]
        fields.setdefault(factor.reason, []).extend(gaps or factor.fields)
    explained = {_plain(name) for factor in unmeasured for name in factor.fields}
    for name in score.missing:
        if _plain(name) not in explained:
            fields[f"The {_plain(name).replace('_', ' ')} is missing or can't be used."] = [name]
    return [Reason(text, MISSING, tuple(dict.fromkeys(names))) for text, names in fields.items()]


def _biggest_movers(score: ScoreResult) -> list[Factor]:
    """What earned a Fund its points, or what cost any other outcome the most."""

    def moved(factor: Factor) -> int:
        fund = score.outcome is Outcome.FUND
        return factor.points if fund else factor.max_points - factor.points

    measured = [factor for factor in score.factors if factor.value is not None and moved(factor)]
    return sorted(measured, key=moved, reverse=True)[:TOP]


def _what_could_change(score: ScoreResult) -> list[str]:
    movers = [factor.name.replace("_", " ") for factor in _biggest_movers(score)]
    if score.outcome is Outcome.FUND:
        return [f"It rests most on {movers[0]}, so a change there matters most."] if movers else []
    blamed = [name for stop in _settling_stops(score) for name in stop.fields]
    if score.outcome is Outcome.REFER:
        blamed += score.missing
    if blamed:
        labels = [field_label(_plain(name)) for name in blamed]
        words = dict.fromkeys(label[0].lower() + label[1:] for label in labels)
        return [f"What could change this: a correction to the {_either(list(words))}."]
    return [f"What could change this: a better result on {_either(movers)}."] if movers else []


def _plain(name: str) -> str:
    """The field without its month: "monthly_inflows[3]" is "monthly_inflows"."""
    return name.partition("[")[0]


def _either(words: list[str]) -> str:
    return " or ".join(filter(None, [", ".join(words[:-1]), words[-1]]))
