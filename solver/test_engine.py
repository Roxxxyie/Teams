import itertools
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from ortools.sat.python import cp_model
from solver.engine import ValidationError, evaluate, solve


def scenario(points=(100, 75, 50, 25, 25, 0), **config):
    return {
        "participants": [{"id": str(i), "name": f"Person {i}", "points": p} for i, p in enumerate(points)],
        "config": {"team_count": 2, "time_limit_seconds": 2, **config},
        "rules": [],
    }


def rule(rid, kind, members, severity="hard", **extra):
    return dict(id=rid, type=kind, participant_ids=members, severity=severity, **extra)


class EngineTests(unittest.TestCase):
    def assert_valid(self, request, result):
        self.assertIn(result["status"], ("OPTIMAL", "FEASIBLE"))
        ids = [p["id"] for t in result["teams"] for p in t["members"]]
        self.assertCountEqual(ids, [p["id"] for p in request["participants"]])
        self.assertTrue(all(r["satisfied"] for r in result["rules_report"] if r["severity"] == "hard"))
        return {p["id"]: t["id"] for t in result["teams"] for p in t["members"]}

    def test_equal_and_reproducibility(self):
        req = scenario(seed=42)
        first, second = solve(req), solve(req)
        self.assertEqual(self.assert_valid(req, first), self.assert_valid(req, second))
        self.assertEqual([len(t["members"]) for t in first["teams"]], [3, 3])

    def test_exact_and_range(self):
        for config in [dict(size_mode="exact", exact_size=3), dict(size_mode="range", min_size=1, max_size=5)]:
            req = scenario(**config)
            self.assert_valid(req, solve(req))
        req = scenario((100, 25, 25, 25, 25), size_mode="range", min_size=1, max_size=4)
        result = solve(req)
        self.assertEqual(sorted(len(t["members"]) for t in result["teams"]), [1, 4])
        self.assertEqual(result["metrics"]["spread"], 0)

    def test_impossible_capacity(self):
        with self.assertRaises(ValidationError):
            solve(scenario(size_mode="exact", exact_size=4))

    def test_transitive_conflict(self):
        req = scenario()
        req["rules"] = [rule("ab", "together", ["0", "1"]), rule("bc", "together", ["1", "2"]), rule("ac", "apart", ["0", "2"])]
        result = solve(req)
        self.assertEqual(result["status"], "INFEASIBLE")
        self.assertTrue(result["conflicts"])

    def test_stable_fixed_team(self):
        req = scenario()
        req["rules"] = [rule("fixed", "fixed", ["0"], team=2), rule("apart", "apart", ["0", "1"])]
        assignment = self.assert_valid(req, solve(req))
        self.assertEqual(assignment["0"], 2)
        self.assertNotEqual(assignment["0"], assignment["1"])

    def test_soft_conflict_and_weights(self):
        req = scenario(mode="random")
        req["rules"] = [rule("a", "together", ["0", "1"], "soft", weight=9), rule("b", "apart", ["0", "1"], "soft", weight=2)]
        result = solve(req)
        self.assert_valid(req, result)
        self.assertEqual(result["metrics"]["soft_penalty"], 2)
        self.assertEqual(result["metrics"]["soft_violations"], 1)

    def test_mentoring_hard_and_soft(self):
        req = scenario((75, 100, 25, 0), mentorship="hard")
        self.assert_valid(req, solve(req))
        req = scenario((50, 50, 25, 0), mentorship="hard")
        self.assertEqual(solve(req)["status"], "INFEASIBLE")
        req["config"]["mentorship"] = "soft"
        result = solve(req)
        self.assert_valid(req, result)
        self.assertGreater(result["metrics"]["soft_penalty"], 0)

    def test_experience_boundaries(self):
        req = scenario((75, 74, 25, 26), mentorship="hard")
        result = solve(req)
        assignment = self.assert_valid(req, result)
        self.assertEqual(assignment["0"], assignment["2"])

    def test_strict_validation(self):
        examples = []
        req = scenario(); req["config"]["team_count"] = True; examples.append(req)
        req = scenario(); req["config"]["seed"] = 1.5; examples.append(req)
        req = scenario(); req["participants"][0]["points"] = False; examples.append(req)
        req = scenario(); req["participants"][1]["id"] = "0"; examples.append(req)
        req = scenario(); req["rules"] = [rule("x", "apart", ["0", "missing"])]; examples.append(req)
        req = scenario(); req["config"]["sead"] = 42; examples.append(req)
        req = scenario(); req["rules"] = [rule("x", "together", ["0", "0"])]; examples.append(req)
        req = scenario(); req["config"]["time_limit_seconds"] = 100; examples.append(req)
        for req in examples:
            with self.subTest(req=req), self.assertRaises(ValidationError):
                solve(req)

    def test_evaluator_rejects_bad_assignment(self):
        req = scenario()
        with self.assertRaises(ValidationError):
            evaluate(req, {"0": 1})
        assignment = {p["id"]: 1 for p in req["participants"]}
        result = evaluate(req, assignment)
        self.assertTrue(any(not r["satisfied"] for r in result["rules_report"]))

    def test_optimum_against_exhaustive_enumeration(self):
        req = scenario((90, 75, 50, 25, 15, 0), size_mode="range", min_size=2, max_size=4, mentorship="soft")
        req["rules"] = [rule("a", "apart", ["0", "1"], "soft", weight=7)]
        best = float("inf")
        for choices in itertools.product((1, 2), repeat=6):
            assignment = {str(i): t for i, t in enumerate(choices)}
            result = evaluate(req, assignment)
            if any(not r["satisfied"] and r["severity"] == "hard" for r in result["rules_report"]):
                continue
            best = min(best, result["metrics"]["spread"] + result["metrics"]["soft_penalty"])
        result = solve(req)
        self.assertEqual(result["status"], "OPTIMAL")
        self.assertEqual(result["metrics"]["primary_objective"], best)

    def test_unknown_is_not_infeasible(self):
        with patch.object(cp_model.CpSolver, "solve", return_value=cp_model.UNKNOWN), patch.object(cp_model.CpSolver, "wall_time", new_callable=lambda: property(lambda self: 0)):
            result = solve(scenario())
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertNotIn("teams", result)

    def test_worker_protocol(self):
        worker = str(Path(__file__).with_name("worker.py"))
        for payload, expected in [(json.dumps(scenario(), ensure_ascii=False).encode(), "OPTIMAL"), (b"{", "INVALID")]:
            p = subprocess.run([sys.executable, worker], input=payload, capture_output=True, timeout=15)
            self.assertEqual(p.returncode, 0)
            self.assertEqual(json.loads(p.stdout)["status"], expected)

    def test_timezone_default_and_strict_validation(self):
        req = scenario(timezone_mode="same")
        result = solve(req)
        self.assert_valid(req, result)
        self.assertTrue(all(p["timezone"] == 4 for t in result["teams"] for p in t["members"]))
        for value in (None, True, 4.0, "МСК+4", 1, -2, 8):
            req = scenario()
            req["participants"][0]["timezone"] = value
            with self.subTest(value=value), self.assertRaises(ValidationError):
                solve(req)
        for field, value in (("timezone_mode", "mixed"), ("timezone_severity", "off"), ("timezone_weight", True), ("timezone_weight", 0)):
            req = scenario(**{field: value})
            with self.subTest(field=field), self.assertRaises(ValidationError):
                solve(req)

    def test_timezone_hard_modes(self):
        for mode, zones in (("same", [0, 0, 2, 2, 4, 4]), ("different", [0, 0, 2, 2, 4, 4])):
            req = scenario(team_count=3 if mode == "same" else 2, timezone_mode=mode, timezone_severity="hard")
            for p, zone in zip(req["participants"], zones):
                p["timezone"] = zone
            result = solve(req)
            self.assert_valid(req, result)
            for team in result["teams"]:
                unique = {p["timezone"] for p in team["members"]}
                self.assertEqual(len(unique), 1 if mode == "same" else len(team["members"]))
        req = scenario(timezone_mode="different")  # Old records all default to MSK+4.
        self.assertEqual(solve(req)["status"], "INFEASIBLE")
        req = scenario((50,) * 5, team_count=1, timezone_mode="different")
        for p, z in zip(req["participants"], [0, 2, 4, 6, 0]):
            p["timezone"] = z
        self.assertEqual(solve(req)["status"], "INFEASIBLE")

    def test_timezone_conflict_with_together_and_off(self):
        req = scenario((50,) * 4, timezone_mode="same")
        for p, z in zip(req["participants"], [0, 0, 6, 6]):
            p["timezone"] = z
        req["rules"] = [rule("mixed-pair", "together", ["0", "2"])]
        result = solve(req)
        self.assertEqual(result["status"], "INFEASIBLE")
        self.assertTrue(any("Часовые пояса" in c for c in result["conflicts"]))
        req["config"]["timezone_mode"] = "off"
        result = solve(req)
        self.assert_valid(req, result)
        self.assertFalse(any(r["type"] == "timezone" for r in result["rules_report"]))

    def test_timezone_soft_pair_cost(self):
        # 0,0,2,4,4: 2 matching pairs and 8 mixed pairs.
        for mode, expected_pairs in (("same", 8), ("different", 2)):
            req = scenario((50,) * 5, team_count=1, timezone_mode=mode, timezone_severity="soft", timezone_weight=7)
            for p, z in zip(req["participants"], [0, 0, 2, 4, 4]):
                p["timezone"] = z
            result = solve(req)
            self.assert_valid(req, result)
            self.assertEqual(result["metrics"]["soft_penalty"], expected_pairs * 7)
            self.assertEqual(result["metrics"]["soft_violations"], 1)

    def test_timezone_optimum_against_enumeration(self):
        for mode in ("same", "different"):
            req = scenario((100, 75, 50, 25, 25, 0), timezone_mode=mode, timezone_severity="soft", timezone_weight=9)
            for p, z in zip(req["participants"], [0, 0, 2, 4, 4, 6]):
                p["timezone"] = z
            best = float("inf")
            for choices in itertools.product((1, 2), repeat=6):
                result = evaluate(req, {str(i): t for i, t in enumerate(choices)})
                if all(r["satisfied"] for r in result["rules_report"] if r["severity"] == "hard"):
                    best = min(best, result["metrics"]["spread"] + result["metrics"]["soft_penalty"])
            result = solve(req)
            self.assertEqual(result["status"], "OPTIMAL")
            self.assertEqual(result["metrics"]["primary_objective"], best)


if __name__ == "__main__":
    unittest.main()
