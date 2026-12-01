import unittest

from openroad_agent.config import AgentError
from openroad_agent.team_profiles import profile_keys, validate_profiles, validate_trial_profile


class TeamProfileTests(unittest.TestCase):
    current = {"core_size_um": 60, "density": 0.6, "padding": 1, "timing_driven": True,
               "repair_design": True, "repair_setup": True, "repair_hold": False}

    def profiles(self, stage="placement"):
        if stage == "placement":
            thresholds = [{"density": [0.4, 0.6]}, {"density": [0.5, 0.7]}, {"density": [0.6, 0.8]}]
        elif stage == "cts":
            thresholds = [{"repair_hold": [False, False]}, {"repair_hold": [False, True]},
                          {"repair_hold": [True, True]}]
        else:
            thresholds = [{"core_size_um": [50, 60]}, {"core_size_um": [60, 70]},
                          {"core_size_um": [70, 80]}]
        mixes = [["setup", "area"], ["hold", "wirelength"], ["legalization", "electrical"]]
        return [{"worker": i + 1, "thresholds": thresholds[i], "idea_mix": mixes[i]}
                for i in range(3)]

    def test_profiles_accept_distinct_stage_local_thresholds_and_mixes(self):
        for stage in ("floorplan", "placement", "cts"):
            with self.subTest(stage=stage):
                result = validate_profiles(self.profiles(stage), stage, self.current)
                self.assertEqual([profile["worker"] for profile in result], [1, 2, 3])
                self.assertNotEqual(profile_keys(result[0]), profile_keys(result[1]))

    def test_profiles_reject_duplicate_assignments_thresholds_and_unordered_duplicate_mixes(self):
        profiles = self.profiles()
        with self.assertRaises(AgentError):
            validate_profiles([profiles[0], profiles[0], profiles[2]], "placement", self.current)
        duplicate = [profiles[0], dict(profiles[1], thresholds=profiles[0]["thresholds"]), profiles[2]]
        with self.assertRaises(AgentError):
            validate_profiles(duplicate, "placement", self.current)
        duplicate = [profiles[0], dict(profiles[1], idea_mix=["area", "setup"]), profiles[2]]
        with self.assertRaises(AgentError):
            validate_profiles(duplicate, "placement", self.current)
        shuffled = [profiles[2], profiles[0], profiles[1]]
        self.assertEqual([item["worker"] for item in validate_profiles(shuffled, "placement", self.current)], [1, 2, 3])
        with self.assertRaises(AgentError):
            validate_profiles([dict(profiles[0], worker="1"), profiles[1], profiles[2]], "placement", self.current)

    def test_numeric_threshold_types_are_canonical_but_padding_stays_integer(self):
        profiles = self.profiles("floorplan")
        profiles[1] = dict(profiles[1], thresholds={"core_size_um": [50.0, 60.0]})
        with self.assertRaises(AgentError):
            validate_profiles(profiles, "floorplan", self.current)

    def test_thresholds_reject_wrong_stage_unknown_keys_and_invalid_values(self):
        for thresholds in ({"core_size_um": [50, 60]}, {"bogus": [1, 2]},
                           {"density": [0.29, 0.5]}, {"density": [0.7, 0.6]},
                           {"padding": [1, 1.0]}, {"density": [float("nan"), 0.7]}):
            value = self.profiles()[0] | {"thresholds": thresholds}
            with self.subTest(thresholds=thresholds), self.assertRaises(AgentError):
                validate_profiles([value, *self.profiles()[1:]], "placement", self.current)
        cts = self.profiles("cts")
        with self.assertRaises(AgentError):
            validate_profiles([cts[0] | {"thresholds": {"repair_hold": [0, 1]}}, *cts[1:]], "cts", self.current)

    def test_round_one_trial_profile_matches_assignment_and_bounds_parameters(self):
        assigned = self.profiles()[0]
        value = {"thresholds": assigned["thresholds"], "idea_mix": assigned["idea_mix"],
                 "based_on": None, "evidence": []}
        result = validate_trial_profile(value, "placement", self.current, self.current | {"density": 0.5},
                                        assigned, None, [], 1)
        self.assertEqual(result["worker"], 1)
        for bad in (value | {"idea_mix": ["setup", "hold"]},
                    value | {"thresholds": {"density": [0.3, 0.5]}},
                    value | {"based_on": "old"}, value | {"evidence": ["r1"]}):
            with self.subTest(bad=bad), self.assertRaises(AgentError):
                validate_trial_profile(bad, "placement", self.current, self.current | {"density": 0.5},
                                       assigned, None, [], 1)
        with self.assertRaises(AgentError):
            validate_trial_profile(value, "placement", self.current, self.current | {"core_size_um": 70},
                                   assigned, None, [], 1)
        with self.assertRaises(AgentError):
            validate_trial_profile(value, "placement", self.current, self.current | {"density": 0.7},
                                   assigned, None, [], 1)

    def test_later_profile_requires_previous_consensus_and_own_peer_latest_evidence(self):
        assigned = self.profiles()[0]
        value = {"thresholds": {"density": [0.45, 0.55]}, "idea_mix": ["setup", "wirelength"],
                 "based_on": "consensus-1", "evidence": ["r1", "r2"]}
        reports = [{"id": "old", "worker": 1, "round": 1},
                   {"id": "r1", "worker": 1, "round": 2},
                   {"id": "r2", "worker": 2, "round": 2},
                   {"id": "r3", "worker": 3, "round": 2}]
        result = validate_trial_profile(value, "placement", self.current, self.current | {"density": 0.5},
                                        assigned, "consensus-1", reports, 1)
        self.assertEqual(result["based_on"], "consensus-1")
        for bad_value, bad_reports in (
                (value | {"based_on": "stale"}, reports),
                (value | {"evidence": ["old", "r2"]}, reports),
                (value | {"evidence": ["r1", "r1"]}, reports),
                (value | {"evidence": ["r1", "missing"]}, reports),
                (value | {"evidence": ["r2", "r3"]}, reports),
                (value | {"evidence": ["r1", "r2"]}, reports[:2])):
            with self.subTest(value=bad_value, reports=bad_reports), self.assertRaises(AgentError):
                validate_trial_profile(bad_value, "placement", self.current, self.current | {"density": 0.5},
                                       assigned, "consensus-1", bad_reports, 1)
        with self.assertRaises(AgentError):
            validate_trial_profile(value, "placement", self.current, self.current | {"density": 0.5},
                                   assigned, "consensus-1", reports, 2)
        string_workers = [dict(report, worker=f"worker{report['worker']}") for report in reports]
        with self.assertRaises(AgentError):
            validate_trial_profile(value, "placement", self.current, self.current | {"density": 0.5},
                                   assigned, "consensus-1", string_workers, 1)


if __name__ == "__main__":
    unittest.main()
