"""Бизнес-операции создания и изменения бронирований TableBook."""
from datetime import datetime
from connection import connect
from psycopg.rows import dict_row

ALLOWED_STATUSES = {"pending", "confirmed", "cancelled", "completed", "no_show"}


def validate_reservation_data(full_name: str, phone: str, starts_at: datetime,
                              ends_at: datetime, guest_count: int) -> None:
    """Проверить контактные данные, часовой пояс, интервал и число гостей."""
    if len(full_name.strip()) < 2 or len(phone.strip()) < 5:
        raise ValueError("Введите имя гостя и корректный контактный телефон.")
    if starts_at.tzinfo is None or ends_at.tzinfo is None:
        raise ValueError("Время должно содержать часовой пояс.")
    if ends_at <= starts_at:
        raise ValueError("Окончание бронирования должно быть позже начала.")
    if guest_count < 1:
        raise ValueError("Количество гостей должно быть положительным.")


def create_reservation(full_name: str, phone: str, email: str | None,
                       starts_at: datetime, ends_at: datetime, guest_count: int,
                       table_id: int) -> dict:
    """Сохранить гостя и бронь одной транзакцией и вернуть номер заявки."""
    validate_reservation_data(full_name, phone, starts_at, ends_at, guest_count)
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """INSERT INTO guests (full_name, phone, email)
               VALUES (%s, %s, %s)
               ON CONFLICT (phone) DO UPDATE SET full_name = EXCLUDED.full_name,
                 email = COALESCE(EXCLUDED.email, guests.email)
               RETURNING guest_id""", (full_name.strip(), phone.strip(), email or None))
        guest_id = cur.fetchone()["guest_id"]
        cur.execute(
            """INSERT INTO reservations (guest_id, table_id, starts_at, ends_at, guest_count)
               VALUES (%s, %s, %s, %s, %s)
               RETURNING reservation_id, status""",
            (guest_id, table_id, starts_at, ends_at, guest_count))
        return cur.fetchone()


def change_reservation_status(reservation_id: int, status: str) -> bool:
    """Изменить статус брони; вернуть False, если номер не найден."""
    if status not in ALLOWED_STATUSES:
        raise ValueError("Недопустимый статус бронирования.")
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE reservations SET status = %s WHERE reservation_id = %s",
                    (status, reservation_id))
        return cur.rowcount > 0


def delete_guest(guest_id: int) -> bool:
    """Удалить гостя без связанных броней; внешние ключи защищают историю."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM guests WHERE guest_id = %s", (guest_id,))
        return cur.rowcount > 0
