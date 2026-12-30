# -*- coding: utf-8 -*-
"""端對端測試 (系統全部啟動後執行)：python3 tests/e2e_test.py

經 Node-RED API 下指令，檢查整條 oneM2M 路徑的結果、延遲與存取控制。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ipe"))
import common   # noqa: E402
import onem2m   # noqa: E402

CFG = common.load_config()
API = CFG["nodered_url"]
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
FAILED = []


def http(path, data=None, token=None):
    headers = {"Content-Type": "text/plain"}
    if token is not None:
        headers["X-API-Key"] = token
    req = urllib.request.Request(API + path, data=data.encode() if data else None, headers=headers)
    try:
        with OPEN.open(req, timeout=10) as res:
            return res.getcode(), res.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")


def command(cmd):
    code, text = http("/api/cmd", cmd, CFG["app_token"])
    if code != 200:
        print("  指令 %s 失敗: %s %s" % (cmd, code, text))


def wait_for(check, timeout=25):
    start = time.time()
    d = None
    while time.time() - start < timeout:
        d = json.loads(http("/api/state")[1]).get("latest")
        if d and check(d):
            return d, time.time() - start
        time.sleep(0.2)
    return None, d


def expect(label, check):
    d, extra = wait_for(check)
    if d:
        print("  [PASS] %-46s %.1f 秒" % (label, extra))
    else:
        FAILED.append(label)
        print("  [FAIL] %s\n         最後結果: %s" % (label, json.dumps(extra, ensure_ascii=False)[:600]))


def check(label, ok, detail=""):
    print("  [%s] %s %s" % ("PASS" if ok else "FAIL", label, "" if ok else detail))
    if not ok:
        FAILED.append(label)


def chosen(d):
    return sorted(r["id"] for r in d["rules"] if r["status"] == "selected")


def on(d):
    return sorted(k for k, v in d["devices"].items() if v == "ON")


print("功能測試")
command("B"); time.sleep(3); command("normal"); time.sleep(3)
expect("正常狀態：沒有規則觸發、裝置全關", lambda d: not chosen(d) and not on(d))
command("A")
expect("情境 A：選 R2,R3,R5、總權重 15、只開照明",
       lambda d: d["profile"] == "A" and chosen(d) == ["R2", "R3", "R5"] and d["objective"] == 15 and on(d) == ["light"])
command("B")
expect("情境 B：選 R1,R2,R4、權重 24、2300 W",
       lambda d: d["profile"] == "B" and chosen(d) == ["R1", "R2", "R4"] and d["objective"] == 24 and d["power"] == 2300
       and on(d) == ["ac", "light", "ventilation"])
command("limit2000")
expect("限電 2000 W：改選 R2,R3,R4、1600 W",
       lambda d: d["p_max"] == 2000 and chosen(d) == ["R2", "R3", "R4"] and d["power"] == 1600)
command("limit3000")
expect("恢復 3000 W", lambda d: d["p_max"] == 3000 and d["power"] == 2300)
command("adaptive_on")
expect("自適應：熱水器等待後取得資源 (約 16 秒)", lambda d: d["adaptive"] and "R5" in chosen(d))
command("temp40")
expect("高溫 40°C：冷氣升級為硬性限制並開啟",
       lambda d: d["sensors"]["temperature"] == 40 and "ac" in on(d)
       and any(r["id"] == "R1" and r["safety"] for r in d["rules"]))
command("normal")
expect("恢復正常", lambda d: not on(d))

print("存取控制與錯誤處理 (W13)")
check("錯誤 token 被拒絕 (401)", http("/api/cmd", "A", "wrong")[0] == 401)
check("不認得的指令被拒絕 (400)", http("/api/cmd", "rm -rf", CFG["app_token"])[0] == 400)
base = common.base(CFG, "mn")
url = CFG["mn"]["url"]
as_who = lambda who: onem2m.Client(url, who, CFG["rvi"])
r = as_who("CStranger").retrieve(base + "/sensors/temperature/la")
check("陌生身分不能讀感測資料 (4103)", r.rsc == 4103, repr(r))
r = as_who("CActuators").put_content(base + "/actuators/ac/cmd", "ON")
check("致動器身分不能偽造控制指令 (4103)", r.rsc == 4103, repr(r))
r = as_who("CIpe").put_content(base + "/sensors/temperature", "99")
check("IPE 身分不能偽造感測值 (4103)", r.rsc == 4103, repr(r))
r = as_who("CDashboard").put_content(base + "/actuators/ac/cmd", "ON")
check("儀表板身分不能繞過 IPE 直接控制 (4103)", r.rsc == 4103, repr(r))
command("A")
wait_for(lambda d: d["profile"] == "A" and d["objective"] == 15)
as_who("CSensors").put_content(base + "/sensors/temperature", "abc")
time.sleep(4)
d = json.loads(http("/api/state")[1])["latest"]
check("異常感測值 'abc' 被忽略、系統不中斷", d["sensors"]["temperature"] == 32, str(d["sensors"]))
command("normal")

print("\n" + ("全部通過！" if not FAILED else "失敗 %d 項" % len(FAILED)))
sys.exit(1 if FAILED else 0)
