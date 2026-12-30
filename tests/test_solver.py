# -*- coding: utf-8 -*-
"""單元測試：python3 -m unittest discover -s tests -v   (在專案根目錄執行)"""
import io
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ipe"))
import semantics  # noqa: E402
import solver     # noqa: E402

with io.open(os.path.join(ROOT, "ipe", "rules.json"), encoding="utf-8") as f:
    CFG = json.load(f)
POWER = dict((k, v["power"]) for k, v in CFG["devices"].items())
SCENE_A = dict(temperature=32, humidity=85, occupancy=0, co2=500, illuminance=50,
               power_usage=3500, power_limit=3000, heater_request=0)
SCENE_B = dict(temperature=32, humidity=85, occupancy=25, co2=1200, illuminance=50,
               power_usage=1000, power_limit=3000, heater_request=1)


def run(profile, sensors, adaptive=False, now=0, coord=None):
    fired, _ = semantics.fired_rules(CFG["profiles"][profile]["rules"], sensors)
    coord = coord or solver.Coordinator(CFG["adaptive"])
    best, w = coord.decide(fired, sensors, POWER, sensors["power_limit"], now, adaptive)
    ids = sorted(r["id"] for r in best)
    return ids, sum(w[i] for i in ids), solver.load_of(best, POWER), fired


class ProposalNumbers(unittest.TestCase):
    def test_slide4_mwis_is_15(self):
        ids, total, load, fired = run("A", SCENE_A)
        self.assertEqual(sorted(r["id"] for r in fired), ["R1", "R2", "R3", "R4", "R5"])
        self.assertEqual(len(solver.conflict_edges(fired)), 4)
        self.assertEqual((ids, total), (["R2", "R3", "R5"], 15))

    def test_slide5_knapsack_is_24_with_2300w(self):
        ids, total, load, fired = run("B", SCENE_B)
        self.assertEqual(len(fired), 5)
        self.assertEqual((ids, total, load), (["R1", "R2", "R4"], 24, 2300))

    def test_lower_limit_changes_answer(self):
        ids, total, load, _ = run("B", dict(SCENE_B, power_limit=2000))
        self.assertLessEqual(load, 2000)
        self.assertEqual((ids, total, load), (["R2", "R3", "R4"], 21, 1600))


class Safety(unittest.TestCase):
    def test_safety_rule_beats_large_weights(self):
        hot = dict(SCENE_A, temperature=55, occupancy=30)
        ids, _, _, _ = run("A", hot, adaptive=True)
        self.assertIn("R3", ids)
        self.assertNotIn("R1", ids)
        self.assertNotIn("R4", ids)

    def test_nothing_fired(self):
        calm = dict(SCENE_B, temperature=24, humidity=50, occupancy=0, co2=500, heater_request=0)
        self.assertEqual(run("B", calm)[0], [])

    def test_missing_sensor_does_not_crash(self):
        fired, _ = semantics.fired_rules(CFG["profiles"]["A"]["rules"], {"temperature": 33})
        self.assertEqual([r["id"] for r in fired], ["R1"])


    def test_health_and_essential_rules_never_starved(self):
        coord = solver.Coordinator(CFG["adaptive"])
        for t in range(0, 240, 2):
            ids, _, _, _ = run("B", SCENE_B, adaptive=True, now=t, coord=coord)
            self.assertIn("R2", ids)   # CO2 偏高一定換氣
            self.assertIn("R4", ids)   # 有人一定有燈

    def test_extreme_heat_promotes_ac_to_hard_constraint(self):
        coord = solver.Coordinator(CFG["adaptive"])
        for t in range(0, 240, 2):
            ids, _, _, _ = run("B", dict(SCENE_B, temperature=40), adaptive=True, now=t, coord=coord)
            self.assertIn("R1", ids)


class Adaptive(unittest.TestCase):
    def test_waiting_rule_is_eventually_served_without_flapping(self):
        coord = solver.Coordinator(CFG["adaptive"])
        history = []
        for t in range(0, 240, 2):
            ids, _, load, _ = run("B", SCENE_B, adaptive=True, now=t, coord=coord)
            self.assertLessEqual(load, 3000)
            history.append((t, tuple(ids)))
        self.assertTrue(any("R5" in ids for _, ids in history), "熱水器一直沒被服務 (飢餓)")
        changes = [t for (t, a), (_, b) in zip(history[1:], history[:-1]) if a != b]
        gaps = [b - a for a, b in zip(changes, changes[1:])]
        self.assertTrue(all(g >= CFG["adaptive"]["min_hold_s"] for g in gaps), gaps)


class Baselines(unittest.TestCase):
    def test_all_baselines_respect_constraints(self):
        fired, _ = semantics.fired_rules(CFG["profiles"]["B"]["rules"], SCENE_B)
        w = dict((r["id"], r["weight"]) for r in fired)
        for sel in (solver.solve_fcfs(fired, {}, POWER, 3000),
                    solver.solve_static_priority(fired, w, POWER, 3000),
                    solver.solve_greedy(fired, w, POWER, 3000)):
            self.assertLessEqual(solver.load_of(sel, POWER), 3000)


if __name__ == "__main__":
    unittest.main()
