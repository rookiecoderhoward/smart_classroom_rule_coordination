# -*- coding: utf-8 -*-
"""模擬感測器 (AE: sensors) 與致動器 (AE: actuators)。

終端機可直接輸入指令 (App / Node-RED 掛掉時的備援)：
  a | b | n            情境 A (衝突) / 情境 B (供電上限) / 正常
  set temperature 40   改單一感測值
  show                 顯示目前狀態
"""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ipe"))
import common            # noqa: E402
import onem2m            # noqa: E402
from common import log   # noqa: E402

CFG = common.load_config()
RULES = common.read_json(common.RULES_PATH)
MN_BASE = common.base(CFG, "mn")
SENSOR = onem2m.Client(CFG["mn"]["url"], common.ORIGINATORS["sensors"], CFG["rvi"])
ACT = onem2m.Client(CFG["mn"]["url"], common.ORIGINATORS["actuators"], CFG["rvi"])

KEYS = ["temperature", "humidity", "occupancy", "co2", "illuminance",
        "power_usage", "power_limit", "heater_request"]
SCENARIOS = {
    "normal": dict(zip(KEYS, [25, 55, 0, 450, 500, 500, 3000, 0])),
    "A":      dict(zip(KEYS, [32, 85, 0, 500, 50, 3500, 3000, 0])),
    "B":      dict(zip(KEYS, [32, 85, 25, 1200, 50, 1000, 3000, 1])),
}


class Simulator(object):
    def __init__(self):
        self.values = dict(SCENARIOS["normal"])
        self.states = dict((d, "OFF") for d in RULES["devices"])
        self.seen = {}
        self.lock = threading.RLock()

    def publish(self, names):
        for name in names:
            res = SENSOR.put_content("%s/sensors/%s" % (MN_BASE, name), str(self.values[name]))
            if not res.ok:
                log("sim", "感測值上傳失敗 %s: %r" % (name, res))
                return
        log("sim", "上傳感測值 " + "  ".join("%s=%s" % (n, self.values[n]) for n in names))

    def apply(self, order):
        """order: {"scenario": "A"} 或 {"set": {"temperature": 40}}"""
        with self.lock:
            if "scenario" in order:
                if order["scenario"] not in SCENARIOS:
                    return log("sim", "沒有這個情境: %s" % order["scenario"])
                self.values = dict(SCENARIOS[order["scenario"]])
                log("sim", "切換情境 %s" % order["scenario"])
                self.publish(KEYS)
            elif "set" in order:
                changed = []
                for name, value in order["set"].items():
                    if name in self.values:
                        self.values[name] = value
                        changed.append(name)
                self.publish(changed)

    def fetch(self, client, rel):
        cin = client.latest("%s/%s" % (MN_BASE, rel))
        if not cin or self.seen.get(rel) == cin.get("ri"):
            return None
        self.seen[rel] = cin.get("ri")
        return cin.get("con")

    def on_control(self):
        with self.lock:
            con = self.fetch(SENSOR, "sensors/control")
            if con is None:
                return
            try:
                self.apply(json.loads(con))
            except (ValueError, TypeError, AttributeError) as e:
                log("sim", "忽略格式錯誤的控制指令 %r (%s)" % (con, e))

    def on_command(self, dev):
        with self.lock:
            con = self.fetch(ACT, "actuators/%s/cmd" % dev) if dev in self.states else None
            if con is None:
                return
            if con not in ("ON", "OFF"):
                return log("sim", "忽略未知指令 %s=%r" % (dev, con))
            old, self.states[dev] = self.states[dev], con
            ACT.put_content("%s/actuators/%s/state" % (MN_BASE, dev), con)
            if old != con:
                load = sum(RULES["devices"][d]["power"] for d, s in self.states.items() if s == "ON")
                log("actuator", "%s %s -> %s   (受控設備總功率 %dW)" % (
                    RULES["devices"][dev]["name"], old, con, load))

    def on_notify(self, path):
        parts = path.strip("/").split("/")
        if parts[1:] == ["control"]:
            self.on_control()
        elif parts[1:2] == ["cmd"] and len(parts) == 3:
            self.on_command(parts[2])

    def poll_forever(self):
        ready = None
        while True:
            ok = SENSOR.retrieve(MN_BASE + "/sensors").ok
            if ok != ready:
                ready = ok
                log("sim", "資源樹就緒" if ok else "等待資源樹 (請啟動 CSE 並執行 setup_cse.py) ...")
                if ok:
                    self.seen = {}
                    latest = SENSOR.latest(MN_BASE + "/sensors/temperature")
                    if latest is None:      # 全新的資源樹：放入初始值
                        with self.lock:
                            self.publish(KEYS)
            if ready:
                self.on_control()
                for dev in self.states:
                    self.on_command(dev)
            time.sleep(CFG["poll_interval_s"])

    def console(self):
        for line in iter(sys.stdin.readline, ""):
            words = line.split()
            if not words:
                continue
            key = words[0].lower()
            if key in ("a", "b", "n"):
                name = {"a": "A", "b": "B", "n": "normal"}[key]
                if name != "normal":
                    request_profile(name)
                self.apply({"scenario": name})
            elif key == "set" and len(words) == 3:
                try:
                    self.apply({"set": {words[1]: float(words[2])}})
                except ValueError:
                    print("數值格式錯誤")
            elif key == "show":
                print(json.dumps({"sensors": self.values, "devices": self.states}, ensure_ascii=False))
            else:
                print(__doc__)

    def run(self):
        common.start_notify_server(CFG["bind_host"], CFG["sim_port"],
                                   lambda p: threading.Thread(target=self.on_notify, args=(p,)).start())
        log("sim", "啟動完成，通知埠 %s (輸入 a / b / n / set / show)" % CFG["sim_port"])
        threading.Thread(target=self.poll_forever, daemon=True).start()
        self.console()
        while True:          # 沒有鍵盤輸入 (背景執行) 時繼續服務
            time.sleep(3600)


def request_profile(profile):
    """終端機備援模式下，順便切換 IPE 的規則組 (正常路徑是由儀表板送出)。"""
    client = onem2m.Client(CFG["mn"]["url"], common.ORIGINATORS["dashboard"], CFG["rvi"])
    client.put_content(MN_BASE + "/coordinator/requests", {"profile": profile})


if __name__ == "__main__":
    try:
        Simulator().run()
    except KeyboardInterrupt:
        pass
