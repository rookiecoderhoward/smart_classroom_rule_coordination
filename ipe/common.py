# -*- coding: utf-8 -*-
"""設定檔、資源樹路徑、通知接收伺服器 (IPE / 模擬器 / setup 共用)。"""
import io
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config", "config.json")
EXAMPLE_PATH = os.path.join(ROOT, "config", "config.example.json")
RULES_PATH = os.path.join(ROOT, "ipe", "rules.json")

# 各模組自己的 originator (不共用 admin)
ORIGINATORS = {"sensors": "CSensors", "actuators": "CActuators",
               "ipe": "CIpe", "dashboard": "CDashboard"}


def read_json(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def load_config():
    path = os.environ.get("SC_CONFIG", CONFIG_PATH)
    cfg = read_json(EXAMPLE_PATH)
    if os.path.exists(path):
        cfg.update(read_json(path))
    cfg["admin_originator"] = os.environ.get("OM2M_ADMIN", cfg["admin_originator"])
    return cfg


def base(cfg, which):
    """回傳 'mn-cse/mn-name' 這種 SP-relative 前綴。"""
    return "%s/%s" % (cfg[which]["cse_id"], cfg[which]["cse_name"])


def log(tag, msg):
    line = "%s [%s] %s\n" % (time.strftime("%H:%M:%S"), tag, msg)
    sys.stdout.write(line)
    sys.stdout.flush()


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_notify_server(host, port, callback):
    """接收 <subscription> 通知。只用 URL path 判斷是哪個 container 有新資料，
    收到後再 GET <container>/la，因此 OM2M 用 JSON 或 XML 送通知都能運作。"""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
            self.send_response(200)
            self.send_header("X-M2M-RSC", "2000")
            self.send_header("X-M2M-RI", self.headers.get("X-M2M-RI") or "notify")
            self.send_header("X-M2M-RVI", self.headers.get("X-M2M-RVI") or "3")
            self.send_header("Content-Length", "0")
            self.end_headers()
            verification = '"vrq"' in body or "verificationRequest" in body or '"m2m:vrq"' in body
            if not verification:
                callback(self.path)

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = _Server((host, port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
