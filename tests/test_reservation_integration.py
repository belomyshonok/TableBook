"""Интеграционные тесты TableBook с настоящей PostgreSQL.

Перед запуском установите DATABASE_URL так, чтобы он указывал
на отдельную тестовую базу tablebook_test. Тесты намеренно
отказываются работать с любой другой базой данных.
"""

import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

# Позволяет импортировать connection.py из каталога src.
SRC_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_DIR))

from connection import connect
from tablebook_app import reservation


class ReservationIntegrationTests(unittest.TestCase):
    """Проверка бизнес-операций и ограничений на реальной PostgreSQL."""

    @classmethod
    def setUpClass(cls):
        """Убедиться, что подключение ведёт именно к тестовой базе."""
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            database_name = cur.fetchone()[0]

        if database_name != "tablebook_test":
            raise unittest.SkipTest(
                "Интеграционные тесты разрешены только для базы "
                "'tablebook_test'. Сейчас выбрана база "
                f"'{database_name}'. Установите DATABASE_URL для тестовой БД."
            )

    def setUp(self):
        """Подготовить уникального гостя и свободный будущий интервал."""
        token = uuid.uuid4().hex
        self.phone = f"+7999{token[:7]}"
        self.guest_name = f"Тестовый гость {token[:6]}"

        # Случайное время в будущем снижает вероятность пересечения
        # с данными, которые уже могут находиться в тестовой базе.
        offset_seconds = int(token[7:13], 16) % 86400
        self.starts_at = (
            datetime.now(timezone.utc)
            + timedelta(days=180, seconds=offset_seconds)
        ).replace(microsecond=0)
        self.ends_at = self.starts_at + timedelta(hours=2)

        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_id, capacity
                FROM restaurant_tables
                WHERE table_number = 1 AND is_active = TRUE
                """
            )
            table = cur.fetchone()

        if table is None:
            self.fail(
                "В tablebook_test не найден активный столик № 1. "
                "Проверьте, что database/seed.sql был выполнен."
            )

        self.table_id, self.table_capacity = table
        if self.table_capacity < 2:
            self.fail("Для интеграционных тестов столик № 1 должен вмещать минимум 2 гостей.")

    def tearDown(self):
        """Удалить созданные тестом брони и гостя."""
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT guest_id FROM guests WHERE phone = %s",
                (self.phone,),
            )
            guest = cur.fetchone()

            if guest is not None:
                guest_id = guest[0]
                cur.execute(
                    "DELETE FROM reservations WHERE guest_id = %s",
                    (guest_id,),
                )
                cur.execute(
                    "DELETE FROM guests WHERE guest_id = %s",
                    (guest_id,),
                )

    def _create_reservation(self, guest_count=2, starts_at=None, ends_at=None):
        """Создать бронь тестового гостя через прикладную функцию."""
        return reservation.create_reservation(
            self.guest_name,
            self.phone,
            "integration-test@example.test",
            starts_at or self.starts_at,
            ends_at or self.ends_at,
            guest_count,
            self.table_id,
        )

    def _get_guest_id(self):
        """Получить идентификатор тестового гостя из PostgreSQL."""
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT guest_id FROM guests WHERE phone = %s",
                (self.phone,),
            )
            row = cur.fetchone()

        self.assertIsNotNone(row, "Тестовый гость не найден в PostgreSQL.")
        return row[0]

    def test_create_reservation_persists_guest_and_booking(self):
        """Создание брони сохраняет гостя и бронирование в двух таблицах."""
        result = self._create_reservation()

        self.assertIn("reservation_id", result)
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*)
                FROM reservations r
                JOIN guests g ON g.guest_id = r.guest_id
                WHERE g.phone = %s
                """,
                (self.phone,),
            )
            self.assertEqual(cur.fetchone()[0], 1)

    def test_existing_guest_is_reused(self):
        """Повторная бронь того же телефона не создаёт второго гостя."""
        self._create_reservation()
        self._create_reservation(
            starts_at=self.starts_at + timedelta(hours=3),
            ends_at=self.ends_at + timedelta(hours=3),
        )

        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM guests WHERE phone = %s",
                (self.phone,),
            )
            self.assertEqual(cur.fetchone()[0], 1)

            cur.execute(
                """
                SELECT COUNT(*)
                FROM reservations r
                JOIN guests g ON g.guest_id = r.guest_id
                WHERE g.phone = %s
                """,
                (self.phone,),
            )
            self.assertEqual(cur.fetchone()[0], 2)

    def test_status_change_is_saved_and_added_to_history(self):
        """Смена статуса сохраняется и фиксируется триггером в истории."""
        result = self._create_reservation()
        reservation_id = result["reservation_id"]

        changed = reservation.change_reservation_status(
            reservation_id, "confirmed"
        )
        self.assertTrue(changed)

        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT status FROM reservations WHERE reservation_id = %s",
                (reservation_id,),
            )
            self.assertEqual(cur.fetchone()[0], "confirmed")

            cur.execute(
                """
                SELECT COUNT(*)
                FROM reservation_status_history
                WHERE reservation_id = %s
                """,
                (reservation_id,),
            )
            # Одна запись создаётся при INSERT, вторая — при смене статуса.
            self.assertEqual(cur.fetchone()[0], 2)

    def test_overlapping_active_reservation_is_rejected_by_postgres(self):
        """Ограничение PostgreSQL запрещает пересечение активных броней."""
        self._create_reservation()

        with self.assertRaises(psycopg.errors.ExclusionViolation):
            self._create_reservation(
                starts_at=self.starts_at + timedelta(minutes=30),
                ends_at=self.ends_at + timedelta(hours=1),
            )

    def test_table_capacity_is_enforced_by_postgres_trigger(self):
        """Триггер PostgreSQL запрещает число гостей выше вместимости."""
        with self.assertRaises(psycopg.errors.RaiseException):
            self._create_reservation(guest_count=self.table_capacity + 1)

    def test_guest_with_reservation_cannot_be_deleted(self):
        """Внешний ключ запрещает удалить гостя с существующей бронью."""
        self._create_reservation()

        with self.assertRaises(psycopg.errors.RestrictViolation):
            reservation.delete_guest(self._get_guest_id())

    def test_guest_without_reservations_can_be_deleted(self):
        """Гость без бронирований успешно удаляется из PostgreSQL."""
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO guests (full_name, phone, email)
                VALUES (%s, %s, %s)
                """,
                (self.guest_name, self.phone, "integration-test@example.test"),
            )

        guest_id = self._get_guest_id()
        self.assertTrue(reservation.delete_guest(guest_id))

        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM guests WHERE guest_id = %s",
                (guest_id,),
            )
            self.assertEqual(cur.fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
