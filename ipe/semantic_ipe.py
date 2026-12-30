# -*- coding: utf-8 -*-
"""Semantic IPE：感測資料 -> RDF -> SPARQL -> 衝突圖 -> 最佳規則集合 -> 致動器指令。

以 MN-AE (originator CIpe) 的身分運作：
  讀  sensors/*、coordinator/requests
  寫  actuators/*/cmd、coordinator/decisions、coordinator/semantics
  經 MN-CSE 轉送 (Mcc) 寫 IN-CSE 的 dashboard/decisions
"""
import base64
import json
import threading
import time

import common
import onem2m
import semantics
import solver
from common import log

CFG = common.load_config()
RULES = common.read_json(common.RULES_PATH)
POWER = dict((k, v["power"]) for k, v in RULES["devices"].items())
ORIGIN = common.ORIGINATORS["ipe"]
MN = onem2m.Client(CFG["mn"]["url"], ORIGIN, CFG["rvi"])
MN_BASE, IN_BASE = common.base(CFG, "mn"), common.base(CFG, "in")


class SemanticIPE(object):
    def __init__(self):
        self.sensors = {}
        self.profile = "B"
        self.adaptive = False
        self.commanded = {}
        self.coord = solver.Coordinator(RULES["adaptive"])
        self.seen = {}              # container -> 最後處理過的 contentInstance ri
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.dirty_since = None
        self.last_event = 0.0
        self.signature = None
        self.seq = 0
        self.arrival = {}

    # ---- 讀取 --------------------------------------------------------------
    def fetch(self, rel):
        """取得某 container 的最新資料；沒有新資料回 None。"""
        cin = MN.latest("%s/%s" % (MN_BASE, rel))
        if not cin or self.seen.get(rel) == cin.get("ri"):
            return None
        self.seen[rel] = cin.get("ri")
        return cin.get("con")

    def on_sensor(self, name):
        with self.lock:
            meta = RULES["sensors"].get(name)
            con = self.fetch("sensors/" + name) if meta else None
            if con is None:
                return
            try:
                value = float(con)
                if not meta["min"] <= value <= meta["max"]:
                    raise ValueError("超出合理範圍 %s~%s" % (meta["min"], meta["max"]))
            except (TypeError, ValueError) as e:
                log("ipe", "忽略異常資料 %s=%r (%s)" % (name, con, e))
                return
            value = int(value) if value == int(value) else value
            if self.sensors.get(name) != value:
                self.sensors[name] = value
                self.touch()

    def on_request(self):
        with self.lock:
            con = self.fetch("coordinator/requests")
            if con is None:
                return
            try:
                req = json.loads(con)
                profile = req.get("profile", self.profile)
                if profile not in RULES["profiles"]:
                    raise ValueError("沒有這個 profile: %s" % profile)
                if profile != self.profile or req.get("reset"):
                    self.coord.reset()
                    self.arrival = {}
                self.profile = profile
                self.adaptive = bool(req.get("adaptive", self.adaptive))
            except (ValueError, AttributeError) as e:
                log("ipe", "忽略格式錯誤的請求 %r (%s)" % (con, e))
                return
            log("ipe", "收到請求: profile=%s adaptive=%s" % (self.profile, self.adaptive))
            self.signature = None
            self.touch()

    def touch(self):
        now = time.time()
        self.dirty_since = self.dirty_since or now
        self.last_event = now
        self.wake.set()

    # ---- 決策 --------------------------------------------------------------
    def evaluate(self, started=None):
        with self.lock:
            if not self.sensors:
                return
            t0 = time.time()
            rules = RULES["profiles"][self.profile]["rules"]
            fired, graph = semantics.fired_rules(rules, self.sensors)
            for r in fired:
                self.arrival.setdefault(r["id"], t0)
            self.arrival = dict((k, v) for k, v in self.arrival.items() if k in [r["id"] for r in fired])
            p_max = self.sensors.get("power_limit")
            current_on = frozenset(d for d, s in self.commanded.items() if s == "ON")
            selected, weights = self.coord.decide(fired, self.sensors, POWER, p_max, t0,
                                                  self.adaptive, current_on)
            solve_ms = (time.time() - t0) * 1000.0
            chosen = set(r["id"] for r in selected)
            desired = dict((d, "OFF") for d in RULES["devices"])
            for r in selected:
                if r["action"] == "ON":
                    desired[r["device"]] = "ON"

            signature = (self.profile, self.adaptive, tuple(sorted(self.sensors.items())),
                         tuple(sorted(chosen)))
            if not self.adaptive:
                unchanged = signature == self.signature
            else:  # 自適應模式定時重算，只有結果改變才記錄
                unchanged = signature == self.signature
            if unchanged and all(self.commanded.get(d) == s for d, s in desired.items()):
                return

            sent = []
            for dev, state in sorted(desired.items()):
                if self.commanded.get(dev) == state:
                    continue    # 重複指令不再送
                res = MN.put_content("%s/actuators/%s/cmd" % (MN_BASE, dev), state)
                if res.ok:
                    self.commanded[dev] = state
                    sent.append({"device": dev, "action": state})
                else:
                    log("ipe", "指令派送失敗 %s=%s (稍後重試): %r" % (dev, state, res))
            record = self.build_record(rules, fired, chosen, selected, weights, p_max, sent)
            record["solve_ms"] = round(solve_ms, 2)
            record["end_to_end_ms"] = round((time.time() - (started or t0)) * 1000.0, 1)
            self.signature = signature
            self.publish(record, graph)
            self.show(record)

    def build_record(self, rules, fired, chosen, selected, weights, p_max, sent):
        fired_ids = set(r["id"] for r in fired)
        locked = set(r["id"] for r in fired if r.get("safety"))
        rows = []
        for r in rules:
            rid = r["id"]
            if rid not in fired_ids:
                status = "idle"
            elif rid in chosen:
                status = "selected"
            elif any(s["device"] == r["device"] and s["action"] == r["action"] for s in selected):
                status = "merged"
            elif any(solver.conflicts(r, s) for s in selected):
                status = "conflict"
            else:
                status = "waiting"
            rows.append({"id": rid, "name": r["name"], "device": r["device"], "action": r["action"],
                         "w": weights.get(rid, r["weight"]), "p": POWER[r["device"]] if r["action"] == "ON" else 0,
                         "safety": rid in locked or bool(r.get("safety")), "status": status})
        clash = set((r["device"], r["action"]) for r in fired)
        self.seq += 1
        return {"seq": self.seq, "time": time.strftime("%H:%M:%S"), "profile": self.profile,
                "title": RULES["profiles"][self.profile]["title"], "adaptive": self.adaptive,
                "engine": semantics.ENGINE, "sensors": self.sensors, "p_max": p_max,
                "rules": rows, "edges": solver.conflict_edges(fired),
                "objective": round(sum(weights[i] for i in chosen), 2),
                "power": solver.load_of(selected, POWER),
                "power_if_all": solver.load_of([r for r in fired if r["action"] == "ON"], POWER),
                "devices": dict(self.commanded), "commands": sent, "naive_requests": len(fired),
                "conflicting_devices": sorted(d for d in RULES["devices"]
                                              if (d, "ON") in clash and (d, "OFF") in clash)}

    def publish(self, record, graph):
        text = json.dumps(record)   # 純 ASCII，避免 CSE 端中文亂碼
        res = MN.put_content(MN_BASE + "/coordinator/decisions", text)
        if not res.ok:
            log("ipe", "寫入 MN 決策紀錄失敗: %r" % res)
        if CFG["use_in_cse"]:
            res = MN.put_content(IN_BASE + "/dashboard/decisions", text)
            if not res.ok:
                log("ipe", "經 MN 轉送到 IN 失敗 (不影響控制): %r" % res)
        if graph is not None:
            ttl = base64.b64encode(semantics.to_turtle(graph).encode("utf-8")).decode("ascii")
            MN.create(MN_BASE + "/coordinator/semantics", 4,
                      {"m2m:cin": {"cnf": "text/turtle:1", "con": ttl}})

    def show(self, d):
        icons = {"selected": "✔ 執行", "merged": "✔ 併入", "conflict": "✘ 衝突", "waiting": "… 等待"}
        log("ipe", "決策 #%(seq)s profile=%(profile)s adaptive=%(adaptive)s" % d)
        for r in d["rules"]:
            if r["status"] != "idle":
                print("          %s %-4s W=%-6s %4sW  %-12s %s %s" % (
                    r["id"], r["action"], r["w"], r["p"], r["device"], icons[r["status"]], r["name"]))
        print("          衝突邊=%s  總權重=%s  功率=%sW/%sW  送出指令=%s  (%.1f ms)" % (
            d["edges"], d["objective"], d["power"], d["p_max"],
            [c["device"] + ":" + c["action"] for c in d["commands"]], d["solve_ms"]), flush=True)

    # ---- 主迴圈 ------------------------------------------------------------
    def on_notify(self, path):
        parts = path.strip("/").split("/")
        if parts[1:2] == ["sensor"] and len(parts) == 3:
            self.on_sensor(parts[2])
        elif parts[1:] == ["requests"]:
            self.on_request()

    def run(self):
        common.start_notify_server(CFG["bind_host"], CFG["ipe_port"],
                                   lambda p: threading.Thread(target=self.on_notify, args=(p,)).start())
        log("ipe", "啟動完成，通知埠 %s，語意引擎 %s" % (CFG["ipe_port"], semantics.ENGINE))
        next_poll, next_tick, ready = 0.0, 0.0, None
        while True:
            self.wake.wait(0.2)
            self.wake.clear()
            now = time.time()
            if now >= next_poll:   # 訂閱失效時的備援
                next_poll = now + CFG["poll_interval_s"]
                ok = MN.retrieve(MN_BASE + "/coordinator/requests").ok
                if ok != ready:
                    ready = ok
                    log("ipe", "資源樹就緒" if ok else "等待資源樹 (請啟動 CSE 並執行 setup_cse.py) ...")
                    if ok:  # 資源樹可能剛重建，重新下指令
                        self.commanded, self.seen, self.signature = {}, {}, None
                if ready:
                    self.on_request()
                    for name in RULES["sensors"]:
                        self.on_sensor(name)
            if self.dirty_since and now - self.last_event >= CFG["debounce_s"]:
                started, self.dirty_since = self.dirty_since, None
                self.evaluate(started)
                next_tick = now + 1.0
            elif self.adaptive and ready and not self.dirty_since and now >= next_tick:
                next_tick = now + 1.0
                self.evaluate()


if __name__ == "__main__":
    try:
        SemanticIPE().run()
    except KeyboardInterrupt:
        pass
