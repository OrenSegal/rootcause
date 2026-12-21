"""The published scoring of two external root-cause benchmarks, ported so a run here
scores the same as it would upstream. See docs/external-rca-benchmarks.md.

OpenRCA: `openrca_score` is `evaluate()` from microsoft/OpenRCA main/evaluate.py,
line for line, quirks included (a prediction count that differs from the number of
failures scores 0; a criterion counts only when every failure has it; times match
within 60 seconds; the score is rounded to 2 places). A case is correct when its score
is 1.0, which is the leaderboard's "correct" column; "partial" is the share of
queries scoring strictly between 0 and 1 (checked on the RCA-Agent archive: 58 of 335).

RCAEval: `rcaeval_service_hit` is the service-level AC@1 of phamquiluan/RCAEval
(RCAEval/agent/predictions.py and RCAEval/benchmark/scoring.py): the prediction is
stripped, lowercased and folded to its service, then compared with the label.
"""

import itertools
import re
from datetime import datetime

_PREDICT = re.compile(
    r"{\s*"
    r'(?:"root cause occurrence datetime":\s*"(.*?)")?,?\s*'
    r'(?:"root cause component":\s*"(.*?)")?,?\s*'
    r'(?:"root cause reason":\s*"(.*?)")?\s*}'
)
_COMPONENT = re.compile(r"The (?:\d+-th|only) predicted root cause component is ([^\n]+)")
_REASON = re.compile(r"The (?:\d+-th|only) predicted root cause reason is ([^\n]+)")
_TIME = re.compile(
    r"The (?:\d+-th|only) root cause occurrence time is within 1 minutes \(i.e., <=1min\) of "
    r"([^\n]+)"
)
_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _within_a_minute(truth: str, predicted: str) -> bool:
    try:
        a = datetime.strptime(truth, _TIME_FORMAT)
        b = datetime.strptime(predicted, _TIME_FORMAT)
    except ValueError:
        return False
    return abs(a - b).total_seconds() <= 60


def openrca_score(prediction: str, scoring_points: str) -> float:
    predicted = _PREDICT.findall(prediction)
    components = _COMPONENT.findall(scoring_points)
    reasons = _REASON.findall(scoring_points)
    times = _TIME.findall(scoring_points)
    n = max(len(components), len(reasons), len(times))
    criteria = len(components) + len(reasons) + len(times)
    best = 0
    if n == len(predicted):
        best = -1
        for perm in itertools.permutations(predicted):
            score = 0
            for i in range(n):
                when, component, reason = perm[i]
                score += len(components) == n and component == components[i]
                score += len(reasons) == n and reason == reasons[i]
                score += len(times) == n and _within_a_minute(times[i], when)
            best = max(best, score)
    return round(best / criteria, 2)


def rcaeval_service(name: str) -> str:
    """`to_service` from RCAEval/benchmark/scoring.py, after the strip and lowercase
    that `load_predictions` applies."""
    return name.strip().lower().split("_")[0].replace("-db", "")


def rcaeval_service_hit(predicted_service: str, truth_service: str) -> bool:
    """AC@1 at service level for a one-item ranking. With one item, AC@k is the same for
    every k, so Avg@5 equals AC@1 and is not comparable with ranked baselines."""
    return rcaeval_service(predicted_service) == truth_service
