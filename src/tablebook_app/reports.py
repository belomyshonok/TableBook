"""Отчётные выборки консольного клиента TableBook."""
from .utils import fetch, print_rows, parse_datetime

def report_available_tables() -> None:
    """Показать активные столики, свободные в заданном интервале."""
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
    """Вывести полный список бронирований из представления базы данных."""
    print_rows(fetch("SELECT reservation_id, starts_at, ends_at, guest_name, phone, table_number, zone_name, guest_count, status FROM v_reservations ORDER BY starts_at"))


def report_guest_search() -> None:
    """Найти бронирования по части имени гостя или телефона."""
    query = input("Имя или телефон (часть значения): ").strip()
    pattern = f"%{query}%"
    print_rows(fetch("SELECT reservation_id, starts_at, guest_name, phone, table_number, zone_name, guest_count, status FROM v_reservations WHERE guest_name ILIKE %s OR phone ILIKE %s ORDER BY starts_at DESC", (pattern, pattern)))


def report_reservations_by_date() -> None:
    """Вывести бронирования, начало которых приходится на выбранную дату."""
    day = input("Дата (ГГГГ-ММ-ДД): ").strip()
    print_rows(fetch("SELECT reservation_id, starts_at, guest_name, table_number, zone_name, guest_count, status FROM v_reservations WHERE starts_at::date = %s::date ORDER BY starts_at, table_number", (day,)))


def report_zone_statistics() -> None:
    """Рассчитать активные брони по зонам и вывести текстовую диаграмму."""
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
    """Показать количество броней и относительную загрузку каждого столика."""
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
    """Вывести историю изменения статусов выбранного бронирования."""
    reservation_id = int(input("Номер бронирования: "))
    print_rows(fetch("SELECT old_status, new_status, changed_at, reason FROM reservation_status_history WHERE reservation_id = %s ORDER BY changed_at", (reservation_id,)))
