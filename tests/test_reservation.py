"""Unit-тесты бизнес-правил и операций бронирования."""
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tablebook_app import reservation


class ReservationValidationTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime.fromisoformat("2026-12-25T18:00:00+03:00")
        self.end = datetime.fromisoformat("2026-12-25T20:00:00+03:00")

    def test_valid_booking_data_is_accepted(self):
        reservation.validate_reservation_data("Иван", "+79991234567", self.start, self.end, 3)

    def test_end_must_be_after_start(self):
        with self.assertRaisesRegex(ValueError, "позже начала"):
            reservation.validate_reservation_data("Иван", "+79991234567", self.end, self.start, 2)

    def test_timezone_is_required(self):
        naive = datetime(2026, 12, 25, 18)
        with self.assertRaisesRegex(ValueError, "часовой пояс"):
            reservation.validate_reservation_data("Иван", "+79991234567", naive, self.end, 2)

    def test_guest_count_must_be_positive(self):
        with self.assertRaisesRegex(ValueError, "положительным"):
            reservation.validate_reservation_data("Иван", "+79991234567", self.start, self.end, 0)

    @patch.object(reservation, "connect")
    def test_create_reservation_inserts_guest_and_booking(self, connect_mock):
        conn, cursor = MagicMock(), MagicMock()
        connect_mock.return_value.__enter__.return_value = conn
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [{"guest_id": 7}, {"reservation_id": 42, "status": "pending"}]
        result = reservation.create_reservation(
            "Иван", "+79991234567", None, self.start, self.end, 2, 5
        )
        self.assertEqual(result["reservation_id"], 42)
        self.assertEqual(cursor.execute.call_count, 2)
        self.assertIn("INSERT INTO guests", cursor.execute.call_args_list[0].args[0])
        self.assertIn("INSERT INTO reservations", cursor.execute.call_args_list[1].args[0])

    @patch.object(reservation, "connect")
    def test_delete_guest_returns_true_when_row_deleted(self, connect_mock):
        conn, cursor = MagicMock(), MagicMock()
        connect_mock.return_value.__enter__.return_value = conn
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cursor
        cursor.rowcount = 1
        self.assertTrue(reservation.delete_guest(7))
        cursor.execute.assert_called_once_with("DELETE FROM guests WHERE guest_id = %s", (7,))


if __name__ == "__main__":
    unittest.main()
