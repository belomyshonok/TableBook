"""Small console client for the TableBook PostgreSQL database."""

from datetime import datetime

import psycopg
from psycopg.rows import dict_row

from connection import connect


def fetch(sql: str, params: tuple = ()) -> list[dict]:
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            return cur.fetchall()


def print_rows(rows: list[dict]) -> None:
    if not rows:
        print("Записей не найдено.")
        return
    for row in rows:
        print(" | ".join(f"{key}: {value}" for key, value in row.items()))


def parse_datetime(prompt: str) -> datetime:
    value = input(prompt + " (ISO 8601, например 2026-12-20T19:00:00+03:00): ").strip()
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("Укажите часовой пояс, например +03:00.")
    return result


def report_available_tables() -> None:
    start = parse_datetime("Начало")
    end = parse_datetime("Окончание")
    people = int(input("Количество гостей: "))
    rows = fetch(
        """SELECT t.table_number, z.name AS zone, t.capacity, t.map_x, t.map_y
             FROM restaurant_tables t JOIN restaurant_zones z USING (zone_id)
            WHERE t.is_active AND t.capacity >= %s
              AND NOT EXISTS (
                  SELECT 1 FROM reservations r
                   WHERE r.table_id = t.table_id AND r.status IN ('pending', 'confirmed')
                     AND tstzrange(r.starts_at, r.ends_at, '[)') && tstzrange(%s, %s, '[)')
              )
            ORDER BY t.capacity, z.display_order, t.table_number""",
        (people, start, end),
    )
    print_rows(rows)


def report_all_reservations() -> None:
    print_rows(fetch("SELECT reservation_id, starts_at, ends_at, guest_name, phone, table_number, zone_name, guest_count, status FROM v_reservations ORDER BY starts_at"))


def report_guest_search() -> None:
    query = input("Имя или телефон (часть значения): ").strip()
    pattern = f"%{query}%"
    print_rows(fetch("SELECT reservation_id, starts_at, guest_name, phone, table_number, zone_name, guest_count, status FROM v_reservations WHERE guest_name ILIKE %s OR phone ILIKE %s ORDER BY starts_at DESC", (pattern, pattern)))


def report_reservations_by_date() -> None:
    day = input("Дата (ГГГГ-ММ-ДД): ").strip()
    print_rows(fetch("SELECT reservation_id, starts_at, guest_name, table_number, zone_name, guest_count, status FROM v_reservations WHERE starts_at::date = %s::date ORDER BY starts_at, table_number", (day,)))


def report_zone_statistics() -> None:
    rows = fetch(
        """SELECT z.name AS zone,
                  count(r.reservation_id) FILTER (WHERE r.status IN ('pending', 'confirmed')) AS active_bookings,
                  coalesce(sum(r.guest_count) FILTER (WHERE r.status IN ('pending', 'confirmed')), 0) AS guests
             FROM restaurant_zones z
             LEFT JOIN restaurant_tables t USING (zone_id)
             LEFT JOIN reservations r ON r.table_id = t.table_id
            GROUP BY z.zone_id, z.name, z.display_order
            ORDER BY z.display_order, z.name"""
    )
    print_rows(rows)
    peak = max((int(row["active_bookings"]) for row in rows), default=0)
    print("\nДиаграмма активных броней по зонам")
    for row in rows:
        count = int(row["active_bookings"])
        bar = "█" * (count if peak == 0 else max(1, round(24 * count / peak))) if count else ""
        print(f"{row['zone']:<20} {bar} {count}")


def report_table_load() -> None:
    start = parse_datetime("Начало периода")
    end = parse_datetime("Окончание периода")
    print_rows(fetch(
        """SELECT t.table_number, z.name AS zone, count(r.reservation_id) AS bookings,
                  coalesce(sum(r.guest_count), 0) AS guests,
                  round(100.0 * count(r.reservation_id) /
                    nullif((SELECT max(table_bookings) FROM (
                              SELECT count(*) AS table_bookings
                                FROM reservations r2
                               WHERE r2.starts_at < %s AND r2.ends_at > %s
                                 AND r2.status IN ('pending', 'confirmed')
                               GROUP BY r2.table_id
                            ) loads), 0), 1) AS relative_load_percent
             FROM restaurant_tables t JOIN restaurant_zones z USING (zone_id)
             LEFT JOIN reservations r ON r.table_id = t.table_id
                  AND r.starts_at < %s AND r.ends_at > %s
                  AND r.status IN ('pending', 'confirmed')
            GROUP BY t.table_id, t.table_number, z.name
            ORDER BY bookings DESC, t.table_number""",
        (end, start, end, start),
    ))


def report_status_history() -> None:
    reservation_id = int(input("Номер бронирования: "))
    print_rows(fetch("SELECT old_status, new_status, changed_at, reason FROM reservation_status_history WHERE reservation_id = %s ORDER BY changed_at", (reservation_id,)))


def create_reservation() -> None:
    full_name = input("Имя гостя: ").strip()
    phone = input("Телефон: ").strip()
    email = input("Email (можно оставить пустым): ").strip() or None
    start = parse_datetime("Начало")
    end = parse_datetime("Окончание")
    people = int(input("Количество гостей: "))
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """SELECT table_id, table_number, capacity, zone_name FROM (
                       SELECT t.table_id, t.table_number, t.capacity, z.name AS zone_name,
                              z.display_order
                         FROM restaurant_tables t JOIN restaurant_zones z USING (zone_id)
                        WHERE t.is_active AND t.capacity >= %s
                          AND NOT EXISTS (
                              SELECT 1 FROM reservations r
                               WHERE r.table_id = t.table_id AND r.status IN ('pending', 'confirmed')
                                 AND tstzrange(r.starts_at, r.ends_at, '[)') && tstzrange(%s, %s, '[)')
                          )
                   ) available ORDER BY capacity, display_order, table_number""",
                (people, start, end),
            )
            tables = cur.fetchall()
            if not tables:
                print("Подходящих свободных столиков нет.")
                return
            print_rows(tables)
            table_number = int(input("Номер выбранного столика: "))
            selected = next((t for t in tables if t["table_number"] == table_number), None)
            if selected is None:
                print("Столик отсутствует в списке доступных.")
                return
            cur.execute(
                """INSERT INTO guests (full_name, phone, email)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (phone) DO UPDATE SET full_name = EXCLUDED.full_name,
                                                      email = COALESCE(EXCLUDED.email, guests.email)
                   RETURNING guest_id""",
                (full_name, phone, email),
            )
            guest_id = cur.fetchone()["guest_id"]
            cur.execute(
                """INSERT INTO reservations (guest_id, table_id, starts_at, ends_at, guest_count)
                   VALUES (%s, %s, %s, %s, %s) RETURNING reservation_id, status""",
                (guest_id, selected["table_id"], start, end, people),
            )
            reservation = cur.fetchone()
    print(f"Бронирование №{reservation['reservation_id']} создано, статус: {reservation['status']}.")


def change_reservation_status() -> None:
    reservation_id = int(input("Номер бронирования: "))
    status = input("Новый статус (pending/confirmed/cancelled/completed/no_show): ").strip()
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE reservations SET status = %s WHERE reservation_id = %s", (status, reservation_id))
            changed = cur.rowcount
    print("Статус изменён." if changed else "Бронирование не найдено.")


def delete_guest() -> None:
    guest_id = int(input("ID гостя для удаления: "))
    try:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM guests WHERE guest_id = %s", (guest_id,))
                changed = cur.rowcount
        print("Гость удалён." if changed else "Гость не найден.")
    except psycopg.errors.ForeignKeyViolation:
        print("Нельзя удалить гостя: с ним связаны бронирования. Сначала выполните политику хранения/анонимизации данных.")


MENU = {
    "1": ("Свободные столики", report_available_tables),
    "2": ("Все бронирования", report_all_reservations),
    "3": ("Поиск по гостю", report_guest_search),
    "4": ("Бронирования за дату", report_reservations_by_date),
    "5": ("Статистика и диаграмма по зонам", report_zone_statistics),
    "6": ("Загрузка столиков за период", report_table_load),
    "7": ("История статусов бронирования", report_status_history),
    "8": ("Создать бронирование", create_reservation),
    "9": ("Изменить статус бронирования", change_reservation_status),
    "10": ("Удалить гостя без связанных броней", delete_guest),
}


def main() -> None:
    try:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_database(), current_user")
                database, user = cur.fetchone()
        print(f"TableBook подключён к базе {database} (пользователь {user}).")
    except Exception as exc:
        print(f"Не удалось подключиться: {exc}")
        return

    while True:
        print("\n".join(f"{key}. {label}" for key, (label, _) in MENU.items()))
        print("0. Выход")
        choice = input("Выберите действие: ").strip()
        if choice == "0":
            return
        action = MENU.get(choice)
        if action is None:
            print("Неизвестный пункт меню.")
            continue
        try:
            action[1]()
        except (ValueError, psycopg.Error) as exc:
            print(f"Операция не выполнена: {exc}")


if __name__ == "__main__":
    main()
