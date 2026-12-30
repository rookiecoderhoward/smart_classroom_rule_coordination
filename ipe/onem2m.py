# -*- coding: utf-8 -*-
"""極簡 oneM2M HTTP/JSON client (只用標準函式庫，OM2M 與 ACME 皆可)。"""
import json
import urllib.error
import urllib.request
import uuid

HTTP_TO_RSC = {200: 2000, 201: 2001, 400: 4000, 403: 4103, 404: 4004, 409: 4105}
# 不經過系統代理伺服器 (VM 若設了 http_proxy，localhost 會連不到)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Response(object):
    def __init__(self, rsc, body, text=""):
        self.rsc, self.body, self.text = rsc, body, text

    @property
    def ok(self):
        return 2000 <= self.rsc < 3000

    def get(self, short_name):
        return (self.body or {}).get("m2m:" + short_name)

    def __repr__(self):
        return "RSC=%s %s" % (self.rsc, self.text[:200])


class Client(object):
    def __init__(self, url, originator, rvi="3", timeout=8):
        self.url, self.originator, self.rvi, self.timeout = url.rstrip("/"), originator, rvi, timeout

    def request(self, method, path, body=None, ty=None, originator=None):
        headers = {"X-M2M-Origin": originator or self.originator,
                   "X-M2M-RI": uuid.uuid4().hex[:12],
                   "X-M2M-RVI": self.rvi,
                   "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json" + (";ty=%d" % ty if ty else "")
        req = urllib.request.Request("%s/~/%s" % (self.url, path.lstrip("/")),
                                     data=data, headers=headers, method=method)
        try:
            with _OPENER.open(req, timeout=self.timeout) as res:
                status, hdr, raw = res.getcode(), res.headers, res.read()
        except urllib.error.HTTPError as e:
            status, hdr, raw = e.code, e.headers, e.read()
        except (urllib.error.URLError, OSError) as e:
            return Response(0, None, "連線失敗: %s" % e)
        text = raw.decode("utf-8", "replace")
        try:
            parsed = json.loads(text) if text.strip() else None
        except ValueError:
            parsed = None
        rsc = hdr.get("X-M2M-RSC")
        return Response(int(rsc) if rsc else HTTP_TO_RSC.get(status, status), parsed, text)

    def create(self, parent, ty, body, originator=None):
        return self.request("POST", parent, body, ty, originator)

    def retrieve(self, path, originator=None):
        return self.request("GET", path, originator=originator)

    def update(self, path, body, originator=None):
        return self.request("PUT", path, body, originator=originator)

    def put_content(self, container, content, originator=None):
        # 中文一律轉成 \uXXXX (純 ASCII)，避免部分 CSE 以錯誤編碼儲存而變亂碼
        con = content if isinstance(content, str) else json.dumps(content)
        return self.create(container, 4, {"m2m:cin": {"cnf": "text/plain:0", "con": con}}, originator)

    def latest(self, container, originator=None):
        """回傳最新 contentInstance (dict)；沒有資料或失敗回 None。"""
        res = self.retrieve(container + "/la", originator)
        return res.get("cin") if res.ok else None
