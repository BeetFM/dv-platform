import unittest

from openroad_agent.config import AgentError
from openroad_agent.team_protocol import (
    agreement, common_trends, trend_id, validate_ballot, validate_diversity,
    validate_proposal, validate_reflection,
)


class TeamProtocolTests(unittest.TestCase):
    current = {"core_size_um": 60, "density": 0.6, "padding": 1, "timing_driven": True,
               "repair_design": True, "repair_setup": True, "repair_hold": False}

    def proposal(self, **changes):
        value = {"action": "propose", "round": 1, "broadcast": "b1", "operation": "run",
                 "parameters": {"density": 0.55}, "repairs": [], "source": None, "idea": "Spread placement",
                 "assessment": {"observation": "Measured slack is low", "hypothesis": "Density limits timing",
                                "expected_effect": "Lower density may improve slack"}, "trends": []}
        return value | changes

    def validate(self, value, stage="placement", sources=None, owners=None, checkpoints=None):
        return validate_proposal(value, 1, "b1", stage, self.current,
                                 checkpoints or {"floorplan": True, "placement": True, "cts": True},
                                 sources or {}, owners or {})

    def test_runs_require_a_changed_assigned_stage_control(self):
        normalized = self.validate(self.proposal())
        self.assertEqual(normalized["parameters"]["density"], 0.55)
        self.assertEqual(normalized["signature"], '{"operation":"run","parameters":{"core_size_um":60,"density":0.55,"padding":1,"repair_design":true,"repair_hold":false,"repair_setup":true,"timing_driven":true},"repairs":[]}')
        for stage, params in (("placement", {}), ("placement", {"core_size_um": 70}),
                              ("cts", {"density": 0.55}), ("floorplan", {"core_size_um": 60})):
            with self.subTest(stage=stage, params=params), self.assertRaises(AgentError):
                self.validate(self.proposal(parameters=params), stage=stage)

    def test_repair_requires_valid_same_stage_successful_broadcast_source(self):
        repair = self.proposal(operation="repair", parameters={}, repairs=["setup"], source="r1")
        sources = {"r1": {"stage": "placement", "success": True,
                           "parameters": self.current | {"density": 0.52}}}
        result = self.validate(repair, sources=sources)
        self.assertEqual(result["source"], "r1")
        self.assertEqual(result["repairs"], ["setup"])
        self.assertEqual(result["parameters"]["density"], 0.52)
        for source in ({}, {"r1": {"stage": "cts", "success": True}},
                       {"r1": {"stage": "placement", "success": False}}):
            with self.subTest(source=source), self.assertRaises(AgentError):
                self.validate(repair, sources=source)
        with self.assertRaises(AgentError):
            self.validate(repair, stage="floorplan", sources=sources)

    def test_trends_need_shared_reports_from_multiple_workers(self):
        trend = {"claim": "Lower density improved slack", "evidence": ["r1", "r2"]}
        valid_sources = {"r1": {"stage": "placement", "success": True},
                         "r2": {"stage": "placement", "success": True}}
        owners = {"r1": "worker-1", "r2": "worker-2"}
        self.assertEqual(self.validate(self.proposal(trends=[trend]), sources=valid_sources,
                                       owners=owners)["trends"], [trend])
        baseline_sources = valid_sources | {"baseline": {"stage": "placement", "success": True}}
        baseline_trend = {"claim": "Workers improved over baseline", "evidence": ["baseline", "r1", "r2"]}
        self.assertEqual(self.validate(self.proposal(trends=[baseline_trend]), sources=baseline_sources,
                                       owners=owners)["trends"], [baseline_trend])
        for bad_sources, bad_trend, bad_owners in (
                (valid_sources, {"claim": "x", "evidence": ["baseline", "r1"]}, owners),
                (baseline_sources, {"claim": "x", "evidence": ["baseline", "r1"]}, owners),
                (baseline_sources, {"claim": "x", "evidence": ["baseline", "r1", "unknown"]}, owners),
                (valid_sources, trend, {"r1": "worker-1", "r2": "worker-1"}),
                (valid_sources, trend, {"r1": "worker-1"})):
            with self.subTest(owners=bad_owners, trend=bad_trend), self.assertRaises(AgentError):
                self.validate(self.proposal(trends=[bad_trend]), sources=bad_sources, owners=bad_owners)
        with self.assertRaises(AgentError):
            self.validate(self.proposal(trends=[trend]), sources={}, owners=owners)

    def test_stale_and_malformed_proposals_reject(self):
        for bad in (self.proposal(round=True), self.proposal(round=2), self.proposal(broadcast="old"),
                    self.proposal(extra="field"), self.proposal(idea=" ")):
            with self.subTest(bad=bad), self.assertRaises(AgentError):
                self.validate(bad)

    def test_diversity_catches_duplicate_configs_and_renamed_ideas(self):
        base = self.validate(self.proposal())
        others = [dict(base, parameters=base["parameters"] | {"padding": 2}, idea="Increase padding",
                       signature='{"padding":2}'),
                  dict(base, parameters=base["parameters"] | {"density": 0.5}, idea="Change density",
                       signature='{"density":0.5}')]
        validate_diversity([base, *others])
        with self.assertRaises(AgentError):
            validate_diversity([base, dict(base, idea="Spread placement!"), others[1]])
        with self.assertRaises(AgentError):
            validate_diversity([base, dict(base, signature="other"), others[1]])

    def test_ballots_require_fresh_known_ids_and_unanimity(self):
        ids, trends = ["p1", "p2", "p3"], ["t1"]
        def ballot(**changes):
            return {"action": "review", "round": 1, "broadcast": "b1", "worthwhile": ids,
                    "diverse": True, "endorsed_trends": trends, "reason": "All are useful"} | changes
        votes = [validate_ballot(ballot(), 1, "b1", ids, trends) for _ in range(3)]
        self.assertTrue(agreement(ids, votes))
        self.assertFalse(agreement(["p1", "p1", "p3"], votes))
        self.assertEqual(common_trends(votes), trends)
        dissent = validate_ballot(ballot(worthwhile=["p1", "p2"], diverse=False), 1, "b1", ids, trends)
        self.assertFalse(agreement(ids, [votes[0], votes[1], dissent]))
        self.assertFalse(agreement(ids, votes[:2]))
        for bad in (ballot(round=2), ballot(broadcast="old"), ballot(worthwhile=["p4"]),
                    ballot(endorsed_trends=["t2"]), ballot(worthwhile=["p1", "p1"])):
            with self.subTest(bad=bad), self.assertRaises(AgentError):
                validate_ballot(bad, 1, "b1", ids, trends)
        self.assertEqual(common_trends([votes[0], votes[1], validate_ballot(ballot(endorsed_trends=[]), 1, "b1", ids, trends)]), [])

    def test_reflection_is_bounded_and_rejects_stale_ids(self):
        value = {"action": "summarize", "round": 1, "broadcast": "b1", "endorsed_trends": ["t1"],
                 "observation": "Common trend", "recommendation": "Continue"}
        self.assertEqual(validate_reflection(value, 1, "b1", ["t1"])["recommendation"], "Continue")
        for bad in (value | {"round": 2}, value | {"broadcast": "old"},
                    value | {"endorsed_trends": ["t2"]}, value | {"recommendation": "x" * 481},
                    value | {"observation": " "}, value | {"recommendation": ""}):
            with self.subTest(bad=bad), self.assertRaises(AgentError):
                validate_reflection(bad, 1, "b1", ["t1"])

    def test_valid_ballot_retains_361_character_explanation(self):
        value = {"action": "review", "round": 1, "broadcast": "b1", "worthwhile": ["p1", "p2", "p3"],
                 "diverse": True, "endorsed_trends": [], "reason": "x" * 361}
        self.assertEqual(len(validate_ballot(value, 1, "b1", value["worthwhile"], [])["reason"]), 361)
        with self.assertRaises(AgentError):
            validate_ballot(value | {"reason": "x" * 1201}, 1, "b1", value["worthwhile"], [])

    def test_trend_id_is_stable_for_canonical_content(self):
        result = trend_id({"claim": "x", "evidence": ["a", "b"]})
        self.assertEqual(result, trend_id({"evidence": ["a", "b"], "claim": "x"}))
        self.assertTrue(result.startswith("team_trend:"))
        self.assertLess(len(result), 80)


if __name__ == "__main__":
    unittest.main()
