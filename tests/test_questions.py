"""The checkable questions, the checker, and the comparison of routes."""

import pytest

from bench.compare_routes import mcnemar, summarize
from bench.questions import is_right, make


@pytest.mark.parametrize("answer,expected,right", [
    ("It is 7. Answer: 7", "7", True),
    ("**Answer:** 1,200 coins.", "1200", True),
    ("Answer: 09:05", "09:05", True),
    ("Answer: 19:05", "9:05", False),
    ("Answer: 17", "7", False),
    ("Answer: 7. No, wait.\nAnswer: 8", "7", False),
    ("Answer: lima", "Lima", True),
    ("The answer is probably 7", "7", False),
    ("", "7", False),
    (None, "7", False),
])
def test_only_the_stated_answer_counts(answer, expected, right):
    assert is_right(answer, expected) is right


def test_questions_repeat_by_seed_and_differ_between_seeds():
    assert make(50, 300) == make(50, 300)
    assert not {q for q, _ in make(100, "dev")} & {q for q, _ in make(100, 300)}


def test_paired_comparison():
    assert mcnemar(0, 0) == 1 and mcnemar(5, 5) == 1 and mcnemar(10, 0) == pytest.approx(2 / 1024)
    rows = [{"rate": 1, "route": route, "seed": 0, "n": n, "outcome": "answered", "seconds": 1.0, "provider": "large",
             "right": route == "adaptive" or n < 3} for route in ("adaptive", "always large") for n in range(10)]
    result = summarize(rows)["rates"][0]
    assert result["adaptive_against"]["always large"] == {"only_adaptive": 7, "only_other": 0, "p": mcnemar(7, 0)}
    assert result["routes"]["always large"]["right"] == 0.3
