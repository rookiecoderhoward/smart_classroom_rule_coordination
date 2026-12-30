# -*- coding: utf-8 -*-
"""一鍵建立資源樹：ACP -> AE -> container -> subscription (可重複執行)。

用法：python3 setup/setup_cse.py
請先啟動 IN-CSE、MN-CSE；訂閱要成功，IPE / 模擬器 / Node-RED 也要先啟動。
OM2M 若使用 dbReset=true，重啟 CSE 後資源全部清空，重跑本程式即可。
"""
import io
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ipe"))
import common            # noqa: E402
import onem2m            # noqa: E402
from common import log   # noqa: E402

CFG = common.load_config()
RULES = common.read_json(common.RULES_PATH)
ADMIN = CFG["admin_originator"]
MN = onem2m.Client(CFG["mn"]["url"], ADMIN, CFG["rvi"])
IN = onem2m.Client(CFG["in"]["url"], ADMIN, CFG["rvi"])
MN_BASE, IN_BASE = common.base(CFG, "mn"), common.base(CFG, "in")
EXISTS = (4105, 4117)
FAILED = []


def who(role):
    """同一身分在跨 CSE 轉送後可能被表示成不同字串，全部列入。"""
    o = common.ORIGINATORS[role]
    return [o, "/%s/%s" % (CFG["mn"]["cse_id"], o), "/%s/%s" % (CFG["in"]["cse_id"], o)]


def fail(what, res):
    FAILED.append(what)
    log("setup", "失敗 %s -> %r" % (what, res))


def make(client, parent, ty, key, body, optional=()):
    """建立資源；已存在就取回。optional 屬性若 CSE 不支援 (400) 會拿掉重試。"""
    res = client.create(parent, ty, {"m2m:" + key: body})
    if res.rsc in (4000, 5000, 5001) and optional:
        slim = dict((k, v) for k, v in body.items() if k not in optional)
        res = client.create(parent, ty, {"m2m:" + key: slim})
    path = parent + "/" + body["rn"]
    if res.rsc in EXISTS or res.rsc == 4103 and client.retrieve(path).ok:
        res = client.retrieve(path)
    if not res.ok:
        fail(path, res)
        return None
    return res.get(key) or {}


def acp(client, base, name, grants):
    """grants: [(originator 清單, acop)]；admin 永遠保留 63。"""
    acr = [{"acor": [ADMIN], "acop": 63}] + [{"acor": o, "acop": n} for o, n in grants]
    body = {"rn": name, "pv": {"acr": acr}, "pvs": {"acr": [{"acor": [ADMIN], "acop": 63}]}}
    res = make(client, base, 1, "acp", body)
    if res is None:
        return None
    client.update(base + "/" + name, {"m2m:acp": {"pv": body["pv"]}})  # 規則有改時同步
    return res.get("ri")


def ae(client, base, rn, role, acpi):
    origin = common.ORIGINATORS[role]
    body = {"rn": rn, "api": "Nsc." + rn, "rr": True, "srv": [CFG["rvi"]],
            "lbl": ["smart-classroom", role], "acpi": [acpi]}
    path = base + "/" + rn
    res = client.retrieve(path)
    if not res.ok:
        res = client.create(base, 2, {"m2m:ae": body}, originator=origin)
        if res.rsc in (4000, 5000, 5001):
            body.pop("srv")
            res = client.create(base, 2, {"m2m:ae": body}, originator=origin)
        if res.rsc == 4103:  # 有些 CSE 不允許陌生 originator 註冊
            res = client.create(base, 2, {"m2m:ae": body})
        if not res.ok:
            return fail(path, res)
    info = res.get("ae") or {}
    aei = info.get("aei")
    if aei and aei.split("/")[-1] != origin:
        log("setup", "注意: %s 的 AE-ID 是 %s (預期 %s)；若出現 4103 請回報" % (rn, aei, origin))
    if acpi not in (info.get("acpi") or []):
        up = client.update(path, {"m2m:ae": {"acpi": [acpi]}})
        if not up.ok:
            up = client.update(path, {"m2m:ae": {"acpi": [acpi]}}, originator=origin)
        if not up.ok:
            fail(path + " (acpi)", up)


def cnt(client, parent, rn, acpi, mni=20):
    body = {"rn": rn, "acpi": [acpi], "mni": mni, "mbs": 1000000, "mia": 86400}
    make(client, parent, 3, "cnt", body, optional=("mbs", "mia"))


def sub(client, container, rn, url):
    """不同版本的 CSE 支援的屬性不同，由完整到最精簡依序嘗試。"""
    full = {"rn": rn, "nu": [url], "nct": 1, "enc": {"net": [3]}, "exc": 1000000}
    variants = [full,
                dict((k, v) for k, v in full.items() if k != "exc"),
                {"rn": rn, "nu": [url], "nct": 2}]
    for body in variants:
        res = client.create(container, 23, {"m2m:sub": body})
        if res.rsc not in (4000, 5000, 5001):
            break
    if not res.ok and res.rsc not in EXISTS:
        fail("訂閱 %s -> %s (接收端有啟動嗎？沒有訂閱時程式仍會用輪詢運作)" % (container, url), res)


def ensure_token():
    """第一次執行時產生 config.json 與隨機 API token (不寫死在程式裡)。"""
    path = os.environ.get("SC_CONFIG", common.CONFIG_PATH)
    cfg = common.read_json(path if os.path.exists(path) else common.EXAMPLE_PATH)
    if not cfg.get("app_token"):
        cfg["app_token"] = uuid.uuid4().hex[:8]
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(cfg, indent=2, ensure_ascii=False))
    return cfg["app_token"]


def main():
    token = ensure_token()
    checks = [("MN-CSE", MN, MN_BASE)] + ([("IN-CSE", IN, IN_BASE)] if CFG["use_in_cse"] else [])
    for label, client, base in checks:
        res = client.retrieve(base)
        if not res.ok:
            log("setup", "無法存取 %s (%s): %r" % (label, client.url, res))
            sys.exit("請確認 CSE 已啟動，以及 config/config.json 的 admin_originator / url。")
        log("setup", "%s 連線正常 (%s)" % (label, base))

    log("setup", "建立 MN-CSE 的 ACP / AE / container ...")
    a = {}
    for role in ("sensors", "actuators", "ipe"):
        a[role] = acp(MN, MN_BASE, "acp-ae-" + role, [(who(role), 34)])
    a["sensor"] = acp(MN, MN_BASE, "acp-sensor-data", [(who("sensors"), 3), (who("ipe"), 2)])
    a["control"] = acp(MN, MN_BASE, "acp-control", [(who("dashboard"), 1), (who("sensors"), 2)])
    a["cmd"] = acp(MN, MN_BASE, "acp-actuator-cmd", [(who("ipe"), 3), (who("actuators"), 2)])
    a["state"] = acp(MN, MN_BASE, "acp-actuator-state", [(who("actuators"), 3), (who("ipe"), 2)])
    a["request"] = acp(MN, MN_BASE, "acp-requests", [(who("dashboard"), 1), (who("ipe"), 2)])
    a["decision"] = acp(MN, MN_BASE, "acp-decisions", [(who("ipe"), 3), (who("dashboard"), 2)])
    if None in a.values():
        sys.exit("ACP 建立失敗，請看上面的錯誤訊息。")

    ae(MN, MN_BASE, "sensors", "sensors", a["sensors"])
    ae(MN, MN_BASE, "actuators", "actuators", a["actuators"])
    ae(MN, MN_BASE, "coordinator", "ipe", a["ipe"])
    for s in RULES["sensors"]:
        cnt(MN, MN_BASE + "/sensors", s, a["sensor"])
    cnt(MN, MN_BASE + "/sensors", "control", a["control"])
    for d in RULES["devices"]:
        cnt(MN, MN_BASE + "/actuators", d, a["actuators"])
        cnt(MN, MN_BASE + "/actuators/" + d, "cmd", a["cmd"])
        cnt(MN, MN_BASE + "/actuators/" + d, "state", a["state"])
    cnt(MN, MN_BASE + "/coordinator", "requests", a["request"])
    cnt(MN, MN_BASE + "/coordinator", "decisions", a["decision"], mni=100)
    cnt(MN, MN_BASE + "/coordinator", "semantics", a["decision"], mni=10)

    if CFG["use_in_cse"]:
        log("setup", "建立 IN-CSE 的儀表板 AE (IN-AE) ...")
        ae_acp = acp(IN, IN_BASE, "acp-ae-dashboard", [(who("dashboard"), 34)])
        log_acp = acp(IN, IN_BASE, "acp-cloud-decisions", [(who("ipe"), 1), (who("dashboard"), 2)])
        ae(IN, IN_BASE, "dashboard", "dashboard", ae_acp)
        cnt(IN, IN_BASE + "/dashboard", "decisions", log_acp, mni=100)

    log("setup", "建立訂閱 (subscription) ...")
    ipe = "http://%s:%s/notify" % (CFG["notify_host"], CFG["ipe_port"])
    sim = "http://%s:%s/notify" % (CFG["notify_host"], CFG["sim_port"])
    for s in RULES["sensors"]:
        sub(MN, MN_BASE + "/sensors/" + s, "sub-ipe", "%s/sensor/%s" % (ipe, s))
    sub(MN, MN_BASE + "/coordinator/requests", "sub-ipe", ipe + "/requests")
    sub(MN, MN_BASE + "/sensors/control", "sub-sim", sim + "/control")
    for d in RULES["devices"]:
        sub(MN, MN_BASE + "/actuators/%s/cmd" % d, "sub-sim", "%s/cmd/%s" % (sim, d))
    if CFG["use_in_cse"]:
        sub(IN, IN_BASE + "/dashboard/decisions", "sub-dash", CFG["nodered_url"] + "/onem2m/decision")

    if FAILED:
        log("setup", "完成，但有 %d 項失敗 (見上方)。" % len(FAILED))
        sys.exit(1)
    log("setup", "全部完成！儀表板 %s/dashboard  控制 token = %s" % (CFG["nodered_url"], token))


if __name__ == "__main__":
    main()
