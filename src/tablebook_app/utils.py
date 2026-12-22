"""Вспомогательные функции ввода, вывода и работы с PostgreSQL."""
from datetime import datetime
from psycopg.rows import dict_row
from connection import connect


def fetch(sql: str, params: tuple = ()) -> list[dict]:
    """Выполнить параметризованный SELECT и вернуть строки-словари."""
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def print_rows(rows: list[dict]) -> None:
    """Вывести результаты запроса в консоль."""
    if not rows:
        print("Записей не найдено.")
        return
    for row in rows:
        print(" | ".join(f"{key}: {value}" for key, value in row.items()))


def parse_datetime(prompt: str) -> datetime:
    """Запросить дату/время ISO 8601 с обязательным часовым поясом."""
    value = input(prompt + " (ISO 8601, например 2026-12-20T19:00:00+03:00): ").strip()
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Укажите часовой пояс, например +03:00.")
    return result
