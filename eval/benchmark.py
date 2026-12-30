# -*- coding: utf-8 -*-
"""比較實驗：python3 eval/benchmark.py   (離線模擬，不需要啟動 CSE)

情境：把兩個提案範例的規則合併 (同時有「語意衝突」和「供電上限」)，
環境以固定亂數種子做隨機漫步；1 步 = 2 秒。10 個種子、每個 600 步取平均。
"""
import csv
import io
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ipe"))
import common      # noqa: E402
import semantics   # noqa: E402
import solver      # noqa: E402

CFG = common.read_json(common.RULES_PATH)
POWER = dict((k, v["power"]) for k, v in CFG["devices"].items())
A = dict((r["id"], r) for r in CFG["profiles"]["A"]["rules"])
B = CFG["profiles"]["B"]["rules"]
RULES = [dict(r, id="B" + r["id"][1]) for r in B] + [dict(A[k], id="A" + k[1]) for k in ("R2", "R3", "R4")]
STEP_S, STEPS, SEEDS = 2, 600, 10
OPS = semantics.OPS


def fired_fast(sensors):
    """與 SPARQL 相同的判斷 (單元測試已涵蓋 SPARQL)，這裡直接比較以便只量協調演算法的時間。"""
    out = []
    for r in RULES:
        c = r["when"]
        right = sensors[c["value_property"]] if "value_property" in c else c["value"]
        if OPS[c["op"]](sensors[c["property"]], right):
            if "critical_at" in r and sensors[c["property"]] >= r["critical_at"]:
                r = dict(r, safety=True)
            out.append(r)
    return out


def environment(seed):
    rnd = random.Random(seed)
    s = dict(temperature=29.0, humidity=75.0, occupancy=20, co2=950.0, power_usage=2000.0,
             power_limit=3000, heater_request=0)
    clamp = lambda v, lo, hi: max(lo, min(hi, v))
    for step in range(STEPS):
        s["temperature"] = clamp(s["temperature"] + rnd.uniform(-0.6, 0.65), 24, 41)
        s["humidity"] = clamp(s["humidity"] + rnd.uniform(-2, 2), 50, 95)
        s["co2"] = clamp(s["co2"] + rnd.uniform(-60, 62), 500, 1600)
        s["power_usage"] = clamp(s["power_usage"] + rnd.uniform(-200, 200), 500, 3600)
        if rnd.random() < 0.02:
            s["occupancy"] = 0 if s["occupancy"] else rnd.randint(5, 40)
        if rnd.random() < 0.03:
            s["heater_request"] = 1 - s["heater_request"]
        if rnd.random() < 0.01:
            s["power_limit"] = 2000 if s["power_limit"] == 3000 else 3000
        yield step * STEP_S, dict(s)


def run(method, seed):
    coord = solver.Coordinator(CFG["adaptive"])
    state = dict((d, "OFF") for d in POWER)
    arrival, waiting = {}, {}
    m = dict(conflict=0, over=0, switches=0, requests=0, fired=0, satisfied=0, util=0.0,
             latency=0.0, safety_violation=0, wait_max=0, waits=[], weighted=0.0, weighted_all=0.0)
    for now, sensors in environment(seed):
        fired = fired_fast(sensors)
        ids = set(r["id"] for r in fired)
        arrival = dict((i, arrival.get(i, now)) for i in ids)
        p_max = sensors["power_limit"]
        weights = dict((r["id"], r["weight"]) for r in fired)
        start = time.perf_counter()
        if method == "nocoord":
            chosen = list(fired)
        elif method == "fcfs":
            chosen = solver.solve_fcfs(fired, arrival, POWER, p_max)
        elif method == "static":
            chosen = solver.solve_static_priority(fired, weights, POWER, p_max)
        elif method == "greedy":
            chosen = solver.solve_greedy(fired, weights, POWER, p_max)
        elif method == "exact":
            chosen = solver.solve_exact(fired, weights, POWER, p_max, use_safety=False)
        else:
            on = frozenset(d for d in state if state[d] == "ON")
            chosen, _ = coord.decide(fired, sensors, POWER, p_max, now,
                                     adaptive=(method == "adaptive"), current_on=on)
        m["latency"] += (time.perf_counter() - start) * 1000.0

        if method == "nocoord":          # Lab 7 做法：每條觸發規則各送一次，後到者覆蓋
            seen = {}
            for r in chosen:
                m["requests"] += 1
                seen.setdefault(r["device"], set()).add(r["action"])
                if state[r["device"]] != r["action"]:
                    state[r["device"]] = r["action"]
                    m["switches"] += 1
            if any(len(v) > 1 for v in seen.values()):
                m["conflict"] += 1
        else:
            want = dict((d, "OFF") for d in POWER)
            for r in chosen:
                if r["action"] == "ON":
                    want[r["device"]] = "ON"
            for d in POWER:
                if want[d] != state[d]:
                    state[d] = want[d]
                    m["switches"] += 1
                    m["requests"] += 1

        load = sum(POWER[d] for d in state if state[d] == "ON")
        m["over"] += load > p_max
        m["util"] += min(load, p_max) / float(p_max)
        # 可避免的安全違反：某條安全規則沒被滿足，但在不犧牲任何「已滿足的安全規則」下
        #   本來放得進去 (代表它是被一般規則擠掉的，或根本沒被處理)
        safe = [r for r in fired if r.get("safety")]
        met = [r for r in safe if state[r["device"]] == r["action"]]
        for r in safe:
            if r not in met and solver.feasible_add(met, r, POWER, p_max):
                m["safety_violation"] += 1

        for r in fired:
            ok = state[r["device"]] == r["action"]
            m["fired"] += 1
            m["satisfied"] += ok
            m["weighted_all"] += r["weight"]
            m["weighted"] += r["weight"] * ok
            # 等待時間：只算「想開卻沒開」(資源不足或被壓制) 的連續時間
            if r["action"] == "ON" and not ok:
                waiting[r["id"]] = waiting.get(r["id"], 0) + STEP_S
            elif r["id"] in waiting:
                m["waits"].append(waiting.pop(r["id"]))
        for rid in list(waiting):
            if rid not in ids:
                m["waits"].append(waiting.pop(rid))
    m["waits"] += list(waiting.values())
    return m


METHODS = [("nocoord", "無協調 (Lab 7)"), ("fcfs", "FCFS"), ("static", "Static Priority"),
           ("greedy", "Greedy"), ("exact", "ILP 等價 (精確解)"),
           ("fixed", "本系統 (固定權重)"), ("adaptive", "本系統 (自適應)")]
COLUMNS = ["方法", "衝突率%", "超限率%", "可避免安全違反", "狀態切換", "控制請求", "規則滿足率%",
           "加權滿足率%", "資源利用率%", "平均等待s", "最長等待s", "決策延遲ms"]


def main():
    rows = []
    for key, label in METHODS:
        total = [run(key, seed) for seed in range(SEEDS)]
        avg = lambda f: sum(f(m) for m in total) / float(len(total))
        waits = [w for m in total for w in m["waits"]]
        rows.append([label,
                     "%.1f" % avg(lambda m: 100.0 * m["conflict"] / STEPS),
                     "%.1f" % avg(lambda m: 100.0 * m["over"] / STEPS),
                     "%.1f" % avg(lambda m: m["safety_violation"]),
                     "%.0f" % avg(lambda m: m["switches"]),
                     "%.0f" % avg(lambda m: m["requests"]),
                     "%.1f" % avg(lambda m: 100.0 * m["satisfied"] / m["fired"]),
                     "%.1f" % avg(lambda m: 100.0 * m["weighted"] / m["weighted_all"]),
                     "%.1f" % avg(lambda m: 100.0 * m["util"] / STEPS),
                     "%.1f" % (sum(waits) / float(len(waits)) if waits else 0),
                     "%.0f" % (max(waits) if waits else 0),
                     "%.3f" % avg(lambda m: m["latency"] / STEPS)])
    out = os.path.join(ROOT, "eval", "results")
    if not os.path.isdir(out):
        os.makedirs(out)
    with io.open(os.path.join(out, "benchmark.csv"), "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([COLUMNS] + rows)
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    with io.open(os.path.join(out, "benchmark.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("\n已寫入 eval/results/benchmark.csv 與 benchmark.md")


if __name__ == "__main__":
    main()
