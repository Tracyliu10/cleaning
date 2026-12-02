import json
import hmac
import os
import secrets
import time
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DB = ROOT / "orders.sqlite3"
ACCOUNTS = json.loads(os.environ.get("CLEANING_ACCOUNTS", "{}"))
SESSIONS = {}
TYPES = ("长租退租", "直销短租", "Airbnb")
LAYOUTS = ("single room", "studio", "1b1b", "2b1b", "2b2b", "3b2b", "4b2b", "4b3b")
TEAMS = ("北区清洁组", "南区清洁组")
NEXT = {"已排班": "清洁中", "清洁中": "待验收"}
with sqlite3.connect(DB) as db:
    db.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, content, kind="application/json"):
        if kind == "application/json":
            content = json.dumps(content, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def session(self):
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        entry = SESSIONS.get(token)
        if entry and entry["expires"] > time.monotonic():
            return entry
        SESSIONS.pop(token, None)
        return {}

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self.reply(200, (ROOT / "index.html").read_bytes(), "text/html")
        elif path == "/orders":
            session = self.session()
            role = session.get("role")
            if not role:
                self.reply(401, {"error": "请先登录"})
                return
            with sqlite3.connect(DB) as db:
                orders = [dict(json.loads(body), id=id) for id, body in
                          db.execute("SELECT id, body FROM orders ORDER BY id DESC")]
            if role == "team":
                orders = [order for order in orders if order["team"] == session["team"]]
            for order in orders:
                if role != "ops":
                    order.pop("receipt", None)
                if role in ("team", "viewer"):
                    order.pop("phone", None)
                    order.pop("price", None)
                if role == "cm" and order["role"] == "tenant":
                    order.pop("price", None)
            self.reply(200, orders)
        else:
            self.reply(404, {"error": "页面不存在"})

    def do_POST(self):
        try:
            size = int(self.headers["Content-Length"])
            if size < 1 or size > 7_000_000:
                raise ValueError("提交内容过大")
            data = json.loads(self.rfile.read(size))
            if self.path == "/login":
                username = data["username"]
                account = ACCOUNTS.get(username, {})
                if (account.get("role") not in ("cm", "ops", "team", "viewer")
                        or account.get("role") != data["role"]
                        or not account.get("password")
                        or not hmac.compare_digest(account["password"].encode(), data["password"].encode())):
                    self.reply(401, {"error": "账号或密码有误"})
                    return
                token = secrets.token_urlsafe(32)
                SESSIONS[token] = dict(username=username, role=account["role"],
                                       team=account.get("team"), expires=time.monotonic() + 28800)
                self.reply(200, {"token": token, "team": account.get("team")})
                return
            if self.path == "/logout":
                SESSIONS.pop(self.headers.get("Authorization", "").removeprefix("Bearer "), None)
                self.reply(200, {})
                return
            session = self.session()
            if self.path == "/update":
                role = session.get("role")
                action = data["action"]
                allowed = {"ops": ("派工", "更新异常", "验收通过", "要求返工"),
                           "cm": ("添加 CM 备注",), "team": ("团队进度",)}
                if action not in allowed.get(role, ()):
                    self.reply(403, {"error": "当前账号无权执行此操作"})
                    return
                if role == "team":
                    data["team"] = session["team"]
                data["author"] = session["username"]
            with sqlite3.connect(DB, isolation_level=None) as db:
                db.execute("BEGIN IMMEDIATE")
                if self.path == "/orders":
                    order = self.create_order(data)
                    id = db.execute("INSERT INTO orders(body) VALUES (?)",
                                    (json.dumps(order),)).lastrowid
                elif self.path == "/update":
                    id = int(data["id"])
                    row = db.execute("SELECT body FROM orders WHERE id = ?", (id,)).fetchone()
                    if not row:
                        raise ValueError("订单不存在")
                    order = json.loads(row[0])
                    self.update_order(order, data)
                    if data["action"] == "派工":
                        for (body,) in db.execute("SELECT body FROM orders WHERE id != ?", (id,)):
                            other = json.loads(body)
                            if (other["team"] == order["team"] and
                                    other["status"] in ("已排班", "清洁中") and
                                    order["start"] < other["end"] and other["start"] < order["end"]):
                                raise ValueError("该团队已有重叠的作业安排")
                    db.execute("UPDATE orders SET body = ? WHERE id = ?", (json.dumps(order), id))
                else:
                    raise ValueError("操作不存在")
                db.commit()
            self.reply(200, {"id": id})
        except (ValueError, TypeError, KeyError, InvalidOperation) as exc:
            self.reply(400, {"error": str(exc) or "请检查输入"})

    @staticmethod
    def create_order(data):
        role, kind = data["role"], data["type"]
        if kind not in TYPES or role not in ("tenant", "cm") or (role == "tenant" and kind != TYPES[0]):
            raise ValueError("请选择可提交的订单类型")
        fields = ("property", "region", "checkout", "checkin", "requirements", "notes", "layout", "phone")
        order = {key: str(data.get(key, "")).strip() for key in fields}
        for key in ("property", "region", "checkout", "layout", "phone"):
            if not order[key]:
                raise ValueError("请填写房源、区域、可进场时间、户型和租客联系电话")
        if order["layout"] not in LAYOUTS:
            raise ValueError("请选择有效户型")
        start = datetime.fromisoformat(order["checkout"])
        if kind != TYPES[0]:
            if not order["checkin"] or not order["requirements"]:
                raise ValueError("短租单须填写下一位住客入住时间和清洁要求")
            if datetime.fromisoformat(order["checkin"]) <= start:
                raise ValueError("入住时间须晚于退房时间")
        order.update(role=role, type=kind, status="待派单", team="", start="", end="", history=[], issue="")
        if kind != "Airbnb":
            amount = Decimal(data["price"])
            if not amount.is_finite() or not 0 < amount <= 999999 or amount != round(amount, 2):
                raise ValueError("请填写有效的商定金额")
            order["price"] = format(amount, ".2f")
        if role == "tenant":
            receipt = data.get("receipt", "")
            if not receipt.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")):
                raise ValueError("请上传 PNG、JPEG 或 WebP 付款截图")
            order["receipt"] = receipt
        return order

    @staticmethod
    def update_order(order, data):
        action = data["action"]
        if action == "添加 CM 备注" and order["role"] == "tenant":
            note = data["text"].strip()
            if not note or len(note) > 1000:
                raise ValueError("请输入 1 至 1000 字的备注")
            order.setdefault("cmNotes", []).append({
                "text": note, "author": data["author"], "at": datetime.now(timezone.utc).isoformat()
            })
        elif action == "派工" and order["status"] in ("待派单", "已排班", "待返工"):
            team, start, end = (data[key] for key in ("team", "start", "end"))
            if team not in TEAMS:
                raise ValueError("请选择团队")
            start, end = (datetime.fromisoformat(value) for value in (start, end))
            if end <= start or start < datetime.fromisoformat(order["checkout"]):
                raise ValueError("作业时段须在可进场时间之后")
            if order["checkin"] and end > datetime.fromisoformat(order["checkin"]):
                raise ValueError("计划完工晚于下次入住")
            order.update(team=team, start=data["start"], end=data["end"], status="已排班")
        elif action == "团队进度" and order["status"] in NEXT and data.get("team") == order["team"]:
            order["status"] = NEXT[order["status"]]
        elif action in ("验收通过", "要求返工") and order["status"] == "待验收":
            order["status"] = {"验收通过": "已完成", "要求返工": "待返工"}[action]
        elif action == "更新异常":
            order["issue"] = data["issue"]
        else:
            raise ValueError("当前状态无法执行这项操作")
        order["history"].append({"action": action, "at": datetime.now(timezone.utc).isoformat()})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print("http://127.0.0.1:8765", flush=True)
    server.serve_forever()
