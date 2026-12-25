import json
from pathlib import Path

import pytest

from metrics import confusion, scores
from scenarios import FIRST_DAY, LEARNING_DAYS, build

TRUTH = json.loads((Path(__file__).parent / "ground_truth.json").read_text(encoding="utf-8"))


def test_scores_by_hand():
    pairs = [(True, True)] * 6 + [(True, False)] * 2 + [(False, True)] * 3 + [(False, False)] * 9
    found = scores(confusion(pairs))
    assert (found["tp"], found["fn"], found["fp"], found["tn"]) == (6, 2, 3, 9)
    assert (found["precision"], found["recall"]) == (0.667, 0.75)
    assert (found["f1"], found["fpr"]) == (0.706, 0.25)


def test_undefined_scores_are_none_not_zero():
    found = scores(confusion([(False, False)]))
    assert found["precision"] is None and found["recall"] is None
    assert found["fpr"] == 0


@pytest.mark.parametrize("scenario", [item["id"] for item in TRUTH["scenarios"]])
def test_training_and_test_events_never_overlap(scenario):
    one = build(scenario, 1)
    again = build(scenario, 1)
    assert (one.training, one.test) == (again.training, again.test)  # tái lập được
    boundary = one.start.timestamp() + LEARNING_DAYS * 86400
    times = {part: [r["eventTime"] for r in getattr(one, part)] for part in ("training", "test")}
    from datetime import datetime

    assert all(datetime.fromisoformat(t).timestamp() < boundary for t in times["training"])
    assert all(datetime.fromisoformat(t).timestamp() >= boundary for t in times["test"])
    ids = [r["eventID"] for r in one.training + one.test]
    assert len(ids) == len(set(ids))
    assert one.start >= FIRST_DAY


def test_scenario_generator_does_not_know_the_engine():
    text = (Path(__file__).parent / "scenarios.py").read_text(encoding="utf-8")
    assert "from app" not in text and "import app" not in text
