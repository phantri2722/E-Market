import math

import pytest

from scripts.evaluate_search import METHODS, blind_pool, ndcg_at_5, rule_rank, validate_judgments


def test_rule_baseline_applies_eligibility_and_ranks_exact_title_before_fields_and_description():
    products = {
        1: ("gift", "home", "", "a wool hat"),
        2: ("wool hat for winter", "fashion", "", ""),
        3: ("wool hat", "fashion", "", ""),
        4: ("wool hat", "fashion", "", ""),
        5: ("gift", "wool hats", "", ""),
    }
    assert rule_rank("WOOL HAT", products, {1, 2, 3, 5}) == [3, 2, 5, 1]


def test_ndcg_at_five_rewards_early_relevance_and_handles_empty_results():
    grades = {"exact": 3, "substitute": 2, "wrong": 0}
    assert ndcg_at_5(["exact", "substitute"], grades) == 1
    expected = (3 + 7 / math.log2(3)) / (7 + 3 / math.log2(3))
    assert ndcg_at_5(["substitute", "exact"], grades) == pytest.approx(expected)
    assert ndcg_at_5([], grades) == 0
    assert ndcg_at_5(["wrong"], {"wrong": 0}) is None


def test_blind_pool_requires_one_grade_for_every_top_ten_candidate():
    rankings = {method: ["same", *[f"{method}-{i}" for i in range(12)]] for method in METHODS}
    pool = blind_pool("case", rankings)
    assert len(pool) == 37
    assert pool == blind_pool("case", dict(reversed(list(rankings.items()))))
    assert all(not source_id.endswith(("-9", "-10", "-11")) for source_id in pool)

    grades = dict.fromkeys(pool, 0)
    validate_judgments({"id": "case", "slice": "no match"}, rankings, grades)
    grades.pop("same")
    with pytest.raises(ValueError, match="1 missing"):
        validate_judgments({"id": "case", "slice": "no match"}, rankings, grades)
