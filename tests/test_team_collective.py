import unittest

from openroad_agent.config import AgentError
from openroad_agent.team_collective import best_candidate, candidate_score, goal_for, validate_baseline_vote


TARGETS = {"setup_slack_ns": 0.0, "hold_slack_ns": 0.0, "max_cell_area_um2": 100.0}


def report(name, *, success=True, setup=0.1, tns=-1.0, hold=0.1, area=90.0):
    metrics = {"cell_area_um2": area, "complete": True}
    if setup is not None:
        metrics["setup_slack_ns"] = setup
    if tns is not None:
        metrics["tns_ns"] = tns
    if hold is not None:
        metrics["hold_slack_ns"] = hold
    return {"id": name, "success": success, "metrics": metrics}


class TeamCollectiveTests(unittest.TestCase):
    def test_retains_incumbent_when_later_report_is_worse_or_ties(self):
        incumbent = report("worker1-round1", setup=0.3)
        worse = report("worker2-round2", setup=0.2)
        tie = report("worker3-round2", setup=0.3)
        self.assertIs(best_candidate(incumbent, [worse], TARGETS), incumbent)
        self.assertIs(best_candidate(incumbent, [tie], TARGETS), incumbent)

    def test_failed_or_incomplete_high_slack_never_becomes_best(self):
        incumbent = report("valid", setup=0.1)
        failed = report("failed", success=False, setup=99)
        incomplete = {"id": "incomplete", "success": True, "metrics": {"setup_slack_ns": 99}}
        unfinished = report("unfinished", setup=99) | {"metrics": report("unfinished", setup=99)["metrics"] | {"complete": False}}
        self.assertIsNone(candidate_score(failed, TARGETS))
        self.assertIsNone(candidate_score(unfinished, TARGETS))
        self.assertIs(best_candidate(incumbent, [failed, incomplete], TARGETS), incumbent)
        self.assertIsNone(best_candidate(None, [failed, incomplete, unfinished], TARGETS))
        self.assertIsNone(best_candidate(failed, [incomplete, unfinished], TARGETS))

    def test_hold_and_area_guard_violations_outrank_setup_slack(self):
        incumbent = report("clean", setup=0.0, hold=0.0, area=100)
        high_slack_area_fail = report("area-fail", setup=10, hold=1, area=110)
        high_slack_hold_fail = report("hold-fail", setup=10, hold=-0.1, area=90)
        self.assertIs(best_candidate(incumbent, [high_slack_area_fail], TARGETS), incumbent)
        self.assertIs(best_candidate(incumbent, [high_slack_hold_fail], TARGETS), incumbent)
        better_clean = report("better-clean", setup=0.1, hold=0.0, area=100)
        self.assertIs(best_candidate(incumbent, [better_clean], TARGETS), better_clean)

    def test_floorplan_without_timing_is_scored_by_area_only(self):
        smaller = report("small", setup=None, tns=None, hold=None, area=80)
        larger = report("large", setup=None, tns=None, hold=None, area=90)
        self.assertEqual(candidate_score(smaller, TARGETS), (0, 0, 0, -80))
        self.assertIs(best_candidate(larger, [smaller], TARGETS), smaller)

    def test_malformed_area_and_incomplete_timing_are_not_scored(self):
        missing_tns = report("missing-tns")
        del missing_tns["metrics"]["tns_ns"]
        negative_area = report("negative-area", area=-1)
        self.assertIsNone(candidate_score(missing_tns, TARGETS))
        self.assertIsNone(candidate_score(negative_area, TARGETS))
        self.assertIsNone(candidate_score(report("ok"), TARGETS | {"max_cell_area_um2": -1}))

    def test_goal_prioritizes_area_then_hold_then_setup(self):
        self.assertEqual(goal_for(report("area", setup=1, area=101), TARGETS),
                         {"metric": "cell_area_um2", "baseline": 101, "direction": "decrease"})
        self.assertEqual(goal_for(report("hold", setup=1, hold=0.05), TARGETS | {"hold_slack_ns": 0.1}),
                         {"metric": "hold_slack_ns", "baseline": 0.05, "direction": "increase"})
        self.assertEqual(goal_for(report("setup", setup=-0.2), TARGETS),
                         {"metric": "setup_slack_ns", "baseline": -0.2, "direction": "increase"})
        self.assertEqual(goal_for(report("area-only", setup=None, hold=None), TARGETS),
                         {"metric": "cell_area_um2", "baseline": 90.0, "direction": "decrease"})

    def test_baseline_vote_accepts_only_expected_report_and_bounded_ideas(self):
        vote = {"action": "select_baseline", "round": 2, "broadcast": "b2", "report": "best",
                "ideas": ["Improve setup", "Reduce area"], "reason": "This report has the best guarded score."}
        self.assertEqual(validate_baseline_vote(vote, 2, "b2", "best")["report"], "best")
        bad_votes = (vote | {"round": 1}, vote | {"broadcast": "stale"}, vote | {"report": "other"},
                     vote | {"ideas": ["Only one"]}, vote | {"ideas": [" ", "valid"]},
                     vote | {"ideas": ["x" * 241, "valid"]}, vote | {"reason": " "},
                     vote | {"extra": True})
        for bad in bad_votes:
            with self.subTest(bad=bad), self.assertRaises(AgentError):
                validate_baseline_vote(bad, 2, "b2", "best")


if __name__ == "__main__":
    unittest.main()
