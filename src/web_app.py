"""Local browser interface for TableBook, implemented with Python's stdlib."""

from __future__ import annotations

import json
import secrets
import threading
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import psycopg
from psycopg.rows import dict_row

from connection import connect
from security import verify_password


WEB_DIR = Path(__file__).resolve().parent / "web"
SESSIONS: dict[str, dict] = {}
SESSIONS_LOCK = threading.Lock()
ALLOWED_STATUSES = {"pending", "confirmed", "cancelled", "completed", "no_show"}


def json_default(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def as_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Время должно содержать часовой пояс.")
    return parsed


class TableBookHandler(BaseHTTPRequestHandler):
    server_version = "TableBook/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    def _send(self, status: int, body: bytes, content_type: str, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=json_default).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra_headers)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 1_000_000:
            raise ValueError("Пустой или слишком большой запрос.")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Ожидался JSON-объект.")
        return payload

    def _session_token(self) -> str | None:
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        item = cookie.get("tablebook_session")
        return item.value if item else None

    def _admin(self) -> dict | None:
        token = self._session_token()
        if not token:
            return None
        with SESSIONS_LOCK:
            return SESSIONS.get(token)

    def _require_admin(self) -> dict | None:
        admin = self._admin()
        if not admin:
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "Войдите как администратор."})
        return admin

    def do_GET(self) -> None:
        path = urlparse(self.path)
        if path.path in ("/", "/index.html"):
            try:
                body = (WEB_DIR / "index.html").read_bytes()
                self._send(HTTPStatus.OK, body, "text/html; charset=utf-8")
            except OSError:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Не найден файл веб-интерфейса."})
            return

        try:
            if path.path == "/api/layout":
                with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """SELECT t.table_id, t.table_number, t.capacity, t.map_x, t.map_y,
                                  t.is_active, z.zone_id, z.name AS zone_name, z.display_order
                             FROM restaurant_tables t JOIN restaurant_zones z USING (zone_id)
                            ORDER BY z.display_order, z.name, t.table_number"""
                    )
                    self._json(HTTPStatus.OK, {"tables": cur.fetchall()})
                return
            if path.path == "/api/admin/reservations":
                if not self._require_admin():
                    return
                with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """SELECT reservation_id, starts_at, ends_at, guest_name, phone,
                                  table_number, zone_name, guest_count, status
                             FROM v_reservations ORDER BY starts_at DESC LIMIT 300"""
                    )
                    self._json(HTTPStatus.OK, {"reservations": cur.fetchall()})
                return
            if path.path == "/api/admin/history":
                if not self._require_admin():
                    return
                query = parse_qs(path.query)
                reservation_id = int(query.get("reservation_id", [""])[0])
                with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """SELECT h.old_status, h.new_status, h.changed_at, h.reason, a.full_name AS administrator
                             FROM reservation_status_history h
                             LEFT JOIN administrators a ON a.administrator_id = h.changed_by_admin_id
                            WHERE h.reservation_id = %s ORDER BY h.changed_at""",
                        (reservation_id,),
                    )
                    self._json(HTTPStatus.OK, {"history": cur.fetchall()})
                return
            if path.path == "/api/admin/tables":
                if not self._require_admin():
                    return
                with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """SELECT t.table_id, t.table_number, t.capacity, t.is_active, t.map_x, t.map_y,
                                  t.zone_id, z.name AS zone_name
                             FROM restaurant_tables t JOIN restaurant_zones z USING (zone_id)
                            ORDER BY z.display_order, t.table_number"""
                    )
                    tables = cur.fetchall()
                    cur.execute("SELECT zone_id, name FROM restaurant_zones ORDER BY display_order, name")
                    zones = cur.fetchall()
                self._json(HTTPStatus.OK, {"tables": tables, "zones": zones})
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "Страница не найдена."})
        except (ValueError, psycopg.Error) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            payload = self._read_json()
            if path == "/api/available":
                starts, ends, guest_count = as_datetime(payload["starts_at"]), as_datetime(payload["ends_at"]), int(payload["guest_count"])
                if ends <= starts or guest_count < 1:
                    raise ValueError("Проверьте время посещения и число гостей.")
                with connect() as conn, conn.cursor() as cur:
                    cur.execute(
                        """SELECT t.table_id
                             FROM restaurant_tables t
                            WHERE t.is_active AND t.capacity >= %s
                              AND NOT EXISTS (
                                  SELECT 1 FROM reservations r
                                   WHERE r.table_id = t.table_id
                                     AND r.status IN ('pending', 'confirmed')
                                     AND tstzrange(r.starts_at, r.ends_at, '[)') && tstzrange(%s, %s, '[)')
                              )""",
                        (guest_count, starts, ends),
                    )
                    available = [row[0] for row in cur.fetchall()]
                self._json(HTTPStatus.OK, {"available_table_ids": available})
                return

            if path == "/api/reservations":
                starts, ends = as_datetime(payload["starts_at"]), as_datetime(payload["ends_at"])
                guest_count = int(payload["guest_count"])
                table_id = int(payload["table_id"])
                full_name = str(payload.get("full_name", "")).strip()
                phone = str(payload.get("phone", "")).strip()
                email = str(payload.get("email", "")).strip() or None
                if len(full_name) < 2 or len(phone) < 5:
                    raise ValueError("Введите имя и контактный телефон.")
                if ends <= starts or guest_count < 1:
                    raise ValueError("Проверьте время посещения и число гостей.")
                with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """SELECT 1 FROM restaurant_tables t
                            WHERE t.table_id = %s AND t.is_active AND t.capacity >= %s
                              AND NOT EXISTS (
                                  SELECT 1 FROM reservations r
                                   WHERE r.table_id = t.table_id
                                     AND r.status IN ('pending', 'confirmed')
                                     AND tstzrange(r.starts_at, r.ends_at, '[)') && tstzrange(%s, %s, '[)')
                              )""",
                        (table_id, guest_count, starts, ends),
                    )
                    if not cur.fetchone():
                        raise ValueError("Столик уже недоступен. Обновите список свободных мест.")
                    cur.execute(
                        """INSERT INTO guests (full_name, phone, email)
                           VALUES (%s, %s, %s)
                           ON CONFLICT (phone) DO UPDATE
                             SET full_name = EXCLUDED.full_name,
                                 email = COALESCE(EXCLUDED.email, guests.email)
                           RETURNING guest_id""",
                        (full_name, phone, email),
                    )
                    guest_id = cur.fetchone()["guest_id"]
                    cur.execute(
                        """INSERT INTO reservations (guest_id, table_id, starts_at, ends_at, guest_count)
                           VALUES (%s, %s, %s, %s, %s)
                           RETURNING reservation_id, status""",
                        (guest_id, table_id, starts, ends, guest_count),
                    )
                    reservation = cur.fetchone()
                self._json(HTTPStatus.CREATED, {"reservation": reservation})
                return

            if path == "/api/login":
                login, password = str(payload.get("login", "")).strip(), str(payload.get("password", ""))
                with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """SELECT administrator_id, full_name, login, password_hash, role
                             FROM administrators WHERE login = %s AND is_active""",
                        (login,),
                    )
                    admin = cur.fetchone()
                if not admin or not verify_password(password, admin["password_hash"]):
                    self._json(HTTPStatus.UNAUTHORIZED, {"error": "Неверный логин или пароль."})
                    return
                token = secrets.token_urlsafe(32)
                with SESSIONS_LOCK:
                    SESSIONS[token] = {"administrator_id": admin["administrator_id"], "full_name": admin["full_name"], "login": admin["login"], "role": admin["role"]}
                self._json(
                    HTTPStatus.OK,
                    {"admin": {"full_name": admin["full_name"], "role": admin["role"]}},
                    {"Set-Cookie": f"tablebook_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800"},
                )
                return

            if path == "/api/logout":
                token = self._session_token()
                if token:
                    with SESSIONS_LOCK:
                        SESSIONS.pop(token, None)
                self._json(HTTPStatus.OK, {"ok": True}, {"Set-Cookie": "tablebook_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})
                return

            if path == "/api/admin/status":
                admin = self._require_admin()
                if not admin:
                    return
                reservation_id = int(payload["reservation_id"])
                status = str(payload["status"])
                if status not in ALLOWED_STATUSES:
                    raise ValueError("Недопустимый статус бронирования.")
                with connect() as conn, conn.cursor() as cur:
                    cur.execute(
                        """UPDATE reservations SET status = %s, changed_by_admin_id = %s
                            WHERE reservation_id = %s""",
                        (status, admin["administrator_id"], reservation_id),
                    )
                    if cur.rowcount == 0:
                        raise ValueError("Бронирование не найдено.")
                self._json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/admin/tables":
                if not self._require_admin():
                    return
                table_id = int(payload["table_id"])
                zone_id = int(payload["zone_id"])
                capacity = int(payload["capacity"])
                map_x, map_y = int(payload["map_x"]), int(payload["map_y"])
                is_active = bool(payload["is_active"])
                if capacity < 1 or map_x < 0 or map_y < 0:
                    raise ValueError("Вместимость должна быть больше нуля, координаты — неотрицательными.")
                with connect() as conn, conn.cursor() as cur:
                    cur.execute(
                        """SELECT max(guest_count) FROM reservations
                            WHERE table_id = %s AND status IN ('pending', 'confirmed')
                              AND ends_at > CURRENT_TIMESTAMP""",
                        (table_id,),
                    )
                    max_reserved = cur.fetchone()[0]
                    if max_reserved and capacity < max_reserved:
                        raise ValueError(f"Нельзя уменьшить вместимость ниже {max_reserved}: есть действующие брони.")
                    cur.execute(
                        """UPDATE restaurant_tables
                              SET zone_id = %s, capacity = %s, is_active = %s, map_x = %s, map_y = %s
                            WHERE table_id = %s""",
                        (zone_id, capacity, is_active, map_x, map_y, table_id),
                    )
                    if cur.rowcount == 0:
                        raise ValueError("Столик не найден.")
                self._json(HTTPStatus.OK, {"ok": True})
                return

            self._json(HTTPStatus.NOT_FOUND, {"error": "Маршрут не найден."})
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc) or "Некорректный запрос."})
        except psycopg.errors.ExclusionViolation:
            self._json(HTTPStatus.CONFLICT, {"error": "На это время столик уже забронирован. Обновите список свободных мест."})
        except psycopg.Error as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def main() -> None:
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            database = cur.fetchone()[0]
    except Exception as exc:
        raise SystemExit(f"Не удалось подключиться к PostgreSQL: {exc}") from None

    server = ThreadingHTTPServer(("127.0.0.1", 8765), TableBookHandler)
    url = "http://127.0.0.1:8765"
    print(f"TableBook подключён к базе {database}. Откройте {url}; остановка: Ctrl+C.")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nTableBook остановлен.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
