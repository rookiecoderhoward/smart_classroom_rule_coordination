# -*- coding: utf-8 -*-
"""衝突圖 + 資源限制的規則選擇器 (Knapsack with Conflict Graph)。

決策變數 x_i ∈ {0,1}：是否執行第 i 條「已觸發」規則
目標：max Σ w_i·x_i
限制：x_i + x_j ≤ 1            (i, j 互斥：同一裝置、動作相反)
      Σ_{被開啟的裝置 d} p_d ≤ Pmax   (同一裝置只計算一次功率)
      x_s = 1                  (安全規則 s 為硬性限制)

Pmax = None 時就是最大權重獨立集合 (MWIS)。
規則數很少 (<= 20)，因此用深度優先窮舉 + 上界剪枝求「精確最佳解」，
結果與把同一模型交給 ILP solver 相同。
"""
import itertools


def conflicts(a, b):
    """同一裝置且動作不同 => 互斥。"""
    return a["device"] == b["device"] and a["action"] != b["action"]


def conflict_edges(rules):
    return [(a["id"], b["id"]) for a, b in itertools.combinations(rules, 2) if conflicts(a, b)]


def load_of(selected, power):
    """被開啟裝置的總功率；多條規則開同一裝置只算一次。"""
    on = set(r["device"] for r in selected if r["action"] == "ON")
    return sum(power.get(d, 0) for d in on)


def feasible_add(chosen, rule, power, p_max):
    if any(conflicts(rule, c) for c in chosen):
        return False
    if p_max is not None and load_of(chosen + [rule], power) > p_max:
        return False
    return True


def _forced_safety(rules, weights, power, p_max):
    """安全規則先強制選入。互相衝突時取權重高者；同分時「關閉」優先 (fail-safe)。"""
    forced = []
    order = lambda r: (-weights[r["id"]], r["action"] != "OFF", r["id"])
    for r in sorted((r for r in rules if r.get("safety")), key=order):
        if feasible_add(forced, r, power, p_max):
            forced.append(r)
    return forced


def solve_exact(rules, weights, power, p_max, current_on=frozenset(), use_safety=True):
    """回傳最佳規則清單。同分時：功率低者優先 → 裝置切換少者優先。"""
    forced = _forced_safety(rules, weights, power, p_max) if use_safety else []
    free = [r for r in rules if r not in forced
            and all(not conflicts(r, f) for f in forced)]
    free.sort(key=lambda r: (-weights[r["id"]], r["id"]))
    suffix = [0.0] * (len(free) + 1)
    for i in range(len(free) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + weights[free[i]["id"]]

    best = {"key": None, "set": list(forced)}

    def key_of(sel):
        total = round(sum(weights[r["id"]] for r in sel), 6)
        on = set(r["device"] for r in sel if r["action"] == "ON")
        return (total, -load_of(sel, power), -len(on ^ set(current_on)))

    def dfs(i, sel, total):
        if best["key"] is not None and total + suffix[i] < best["key"][0] - 1e-9:
            return
        if i == len(free):
            k = key_of(sel)
            if best["key"] is None or k > best["key"]:
                best["key"], best["set"] = k, list(sel)
            return
        r = free[i]
        if feasible_add(sel, r, power, p_max):
            sel.append(r)
            dfs(i + 1, sel, total + weights[r["id"]])
            sel.pop()
        dfs(i + 1, sel, total)

    start = list(forced)
    dfs(0, start, sum(weights[r["id"]] for r in forced))
    return best["set"]


def _take_in_order(ordered, power, p_max):
    chosen = []
    for r in ordered:
        if feasible_add(chosen, r, power, p_max):
            chosen.append(r)
    return chosen


def solve_fcfs(rules, arrival, power, p_max):
    """先觸發先執行。arrival: {rule_id: 第一次觸發的時間}"""
    return _take_in_order(sorted(rules, key=lambda r: (arrival.get(r["id"], 0), r["id"])), power, p_max)


def solve_static_priority(rules, weights, power, p_max):
    return _take_in_order(sorted(rules, key=lambda r: (-weights[r["id"]], r["id"])), power, p_max)


def solve_greedy(rules, weights, power, p_max):
    """依「單位功率權重」由高到低挑選 (不耗電的動作視為無限大)。"""
    def density(r):
        p = power.get(r["device"], 0) if r["action"] == "ON" else 0
        return float("inf") if p == 0 else weights[r["id"]] / float(p)
    return _take_in_order(sorted(rules, key=lambda r: (-density(r), -weights[r["id"]], r["id"])), power, p_max)


class Coordinator(object):
    """Proposed Method：自適應權重 + 衝突圖 + 資源限制 + 防抖動。

    W_i(t) = α·P_i + β·U_i(t) + γ·F_i(t)
      P_i  基礎優先權 (rules.json 的 weight)
      U_i  緊急度 = 超出門檻的量 × urgency_per_unit
      F_i  未滿足度 = 已等待時間 // aging_step_s (上限 aging_max)
    adaptive=False 時 W_i = P_i，結果與提案投影片的數字一致。
    """

    def __init__(self, params):
        self.p = params
        self.waiting_since = {}
        self.prev_ids = []
        self.prev_context = None
        self.last_switch = -1e18

    def reset(self):
        self.waiting_since = {}
        self.prev_ids = []
        self.prev_context = None
        self.last_switch = -1e18

    def weight(self, rule, sensors, now, adaptive):
        base = float(rule["weight"])
        if not adaptive:
            return base
        urgency = 0.0
        cond = rule.get("when", {})
        if rule.get("urgency_per_unit") and "value" in cond and cond["property"] in sensors:
            excess = float(sensors[cond["property"]]) - float(cond["value"])
            urgency = max(0.0, excess) * rule["urgency_per_unit"]
        waited = now - self.waiting_since[rule["id"]] if rule["id"] in self.waiting_since else 0
        aging = min(int(waited // self.p["aging_step_s"]), self.p["aging_max"])
        return round(self.p["alpha"] * base + self.p["beta"] * urgency + self.p["gamma"] * aging, 3)

    def decide(self, fired, sensors, power, p_max, now, adaptive=False, current_on=frozenset()):
        """回傳 (selected_rules, weights)。"""
        fired_ids = set(r["id"] for r in fired)
        for rid in list(self.waiting_since):
            if rid not in fired_ids:
                del self.waiting_since[rid]
        weights = dict((r["id"], self.weight(r, sensors, now, adaptive)) for r in fired)
        best = solve_exact(fired, weights, power, p_max, current_on)

        # 防抖動：觸發集合與上限都沒變時，至少維持 min_hold_s，且新解要多贏 switch_margin 才切換
        context = (tuple(sorted((r["id"], bool(r.get("safety"))) for r in fired)), p_max)
        if adaptive and context == self.prev_context and self.prev_ids:
            prev = [r for r in fired if r["id"] in self.prev_ids]
            gain = sum(weights[r["id"]] for r in best) - sum(weights[r["id"]] for r in prev)
            changed = set(r["id"] for r in best) != set(self.prev_ids)
            if changed and (now - self.last_switch < self.p["min_hold_s"] or gain <= self.p["switch_margin"]):
                best = prev

        chosen = set(r["id"] for r in best)
        if chosen != set(self.prev_ids):
            self.last_switch = now
        self.prev_ids = sorted(chosen)
        self.prev_context = context

        # 因「資源不足」被擋下的規則進入等待佇列；因衝突被否決的不算等待資源
        for r in fired:
            rid = r["id"]
            blocked_by_conflict = any(conflicts(r, s) and s.get("safety") for s in best)
            if rid in chosen or blocked_by_conflict or any(s["device"] == r["device"] and s["action"] == r["action"] for s in best):
                self.waiting_since.pop(rid, None)
            else:
                self.waiting_since.setdefault(rid, now)
        return best, weights
