# -*- coding: utf-8 -*-
"""健康檢查：python3 scripts/check.py   哪一步壞了、要怎麼修。"""
import os
import socket
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ipe"))
import common   # noqa: E402
import onem2m   # noqa: E402

CFG = common.load_config()
BAD = []


def report(ok, what, fix=""):
    print(("  [ OK ] " if ok else "  [FAIL] ") + what + ("" if ok else "\n         -> " + fix))
    if not ok:
        BAD.append(what)


def port_open(url_or_port):
    if isinstance(url_or_port, int):
        host, port = "127.0.0.1", url_or_port
    else:
        host, port = url_or_port.split("//")[1].split("/")[0].split(":")
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect((host, int(port)))
        return True
    except (OSError, ValueError):
        return False
    finally:
        s.close()


print("1. Python 套件")
try:
    import rdflib
    report(True, "rdflib %s (SPARQL 語意引擎)" % rdflib.__version__)
except ImportError:
    report(False, "rdflib 未安裝", "pip install -r requirements.txt (目前會退回簡易判斷)")

print("2. 服務埠")
report(port_open(CFG["in"]["url"]), "IN-CSE %s" % CFG["in"]["url"], "啟動 IN-CSE (第一個啟動)")
report(port_open(CFG["mn"]["url"]), "MN-CSE %s" % CFG["mn"]["url"], "啟動 MN-CSE (IN 之後)")
report(port_open(CFG["nodered_url"]), "Node-RED %s" % CFG["nodered_url"], "sh scripts/start_nodered.sh")
report(port_open(CFG["ipe_port"]), "Semantic IPE :%s" % CFG["ipe_port"], "sh scripts/start_demo.sh，看 logs/ipe.log")
report(port_open(CFG["sim_port"]), "模擬器 :%s" % CFG["sim_port"], "sh scripts/start_demo.sh，看 logs/sim.log")

admin = CFG["admin_originator"]
mn = onem2m.Client(CFG["mn"]["url"], admin, CFG["rvi"])
inc = onem2m.Client(CFG["in"]["url"], admin, CFG["rvi"])
MN, IN = common.base(CFG, "mn"), common.base(CFG, "in")

print("3. oneM2M")
r = inc.retrieve(IN)
report(r.ok, "IN-CSE CSEBase (%s)" % IN, "回應 %r；檢查 admin_originator 與 cse_id/cse_name" % r)
r = mn.retrieve(MN)
report(r.ok, "MN-CSE CSEBase (%s)" % MN, "回應 %r" % r)
r = inc.retrieve(IN + "/" + CFG["mn"]["cse_id"])
if not r.ok:
    r = inc.retrieve(IN + "/" + CFG["mn"]["cse_name"])
report(r.ok, "MN 已向 IN 註冊 (remoteCSE)", "先開 IN 再開 MN；看 MN 的 log 是否 Successfully registered")
r = mn.retrieve(IN + "/dashboard", originator=common.ORIGINATORS["dashboard"])
report(r.ok, "MN -> IN 轉送 (Mcc)", "註冊失敗時，可把 config.json 的 use_in_cse 設為 false 先跑 (回應 %r)" % r)

print("4. 資源樹")
for path, label in [("/sensors", "AE sensors"), ("/actuators", "AE actuators"), ("/coordinator", "AE coordinator")]:
    r = mn.retrieve(MN + path)
    report(r.ok, "MN " + label, "python3 setup/setup_cse.py")
for path, label in [("/sensors/temperature", "感測資料"), ("/coordinator/decisions", "IPE 決策紀錄")]:
    report(mn.latest(MN + path) is not None, label + "已寫入", "確認模擬器/IPE 在執行，看 logs/")
if CFG["use_in_cse"]:
    report(inc.latest(IN + "/dashboard/decisions") is not None, "決策紀錄已同步到 IN-CSE",
           "看 logs/ipe.log 是否有『轉送到 IN 失敗』")

print("\n" + ("全部正常，可以 Demo！" if not BAD else "有 %d 項需要處理。" % len(BAD)))
sys.exit(1 if BAD else 0)
