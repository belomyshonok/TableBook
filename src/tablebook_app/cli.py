"""Интерфейс командной строки TableBook."""
import psycopg
from connection import connect
from .reports import (
    report_available_tables, report_all_reservations, report_guest_search,
    report_reservations_by_date, report_zone_statistics, report_table_load,
    report_status_history,
)
from .reservation import create_reservation, change_reservation_status, delete_guest
from .utils import parse_datetime, print_rows


def create_reservation_interactive() -> None:
    """Собрать параметры брони, показать доступные места и сохранить выбор."""
    full_name = input("Имя гостя: ").strip()
    phone = input("Телефон: ").strip()
    email = input("Email (можно оставить пустым): ").strip() or None
    start, end = parse_datetime("Начало"), parse_datetime("Окончание")
    people = int(input("Количество гостей: "))
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT t.table_id, t.table_number, t.capacity, z.name AS zone_name
                 FROM restaurant_tables t JOIN restaurant_zones z USING (zone_id)
                WHERE t.is_active AND t.capacity >= %s
                  AND NOT EXISTS (
                    SELECT 1 FROM reservations r WHERE r.table_id = t.table_id
                      AND r.status IN ('pending', 'confirmed')
                      AND tstzrange(r.starts_at, r.ends_at, '[)') && tstzrange(%s, %s, '[)')
                  ) ORDER BY t.capacity, z.display_order, t.table_number""",
            (people, start, end))
        tables = cur.fetchall()
    if not tables:
        print("Подходящих свободных столиков нет.")
        return
    print_rows([dict(zip(("table_id","table_number","capacity","zone_name"), row)) for row in tables])
    number = int(input("Номер выбранного столика: "))
    selected = next((row for row in tables if row[1] == number), None)
    if selected is None:
        print("Столик отсутствует в списке доступных.")
        return
    result = create_reservation(full_name, phone, email, start, end, people, selected[0])
    print(f"Бронирование №{result['reservation_id']} создано, статус: {result['status']}.")


def change_status_interactive() -> None:
    """Запросить номер брони и новый статус."""
    reservation_id = int(input("Номер бронирования: "))
    status = input("Новый статус (pending/confirmed/cancelled/completed/no_show): ").strip()
    print("Статус изменён." if change_reservation_status(reservation_id, status)
          else "Бронирование не найдено.")


def delete_guest_interactive() -> None:
    """Удалить гостя; вывести понятное сообщение при наличии связанных броней."""
    guest_id = int(input("ID гостя для удаления: "))
    try:
        print("Гость удалён." if delete_guest(guest_id) else "Гость не найден.")
    except psycopg.errors.ForeignKeyViolation:
        print("Нельзя удалить гостя: с ним связаны бронирования.")


MENU = {
    "1": ("Свободные столики", report_available_tables),
    "2": ("Все бронирования", report_all_reservations),
    "3": ("Поиск по гостю", report_guest_search),
    "4": ("Бронирования за дату", report_reservations_by_date),
    "5": ("Статистика и диаграмма по зонам", report_zone_statistics),
    "6": ("Загрузка столиков за период", report_table_load),
    "7": ("История статусов бронирования", report_status_history),
    "8": ("Создать бронирование", create_reservation_interactive),
    "9": ("Изменить статус бронирования", change_status_interactive),
    "10": ("Удалить гостя без связанных броней", delete_guest_interactive),
}


def main() -> None:
    """Проверить подключение и запустить цикл консольного меню."""
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT current_database(), current_user")
            database, user = cur.fetchone()
        print(f"TableBook подключён к базе {database} (пользователь {user}).")
    except Exception as exc:
        print(f"Не удалось подключиться: {exc}")
        return
    while True:
        print("\\n".join(f"{key}. {label}" for key, (label, _) in MENU.items()))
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
