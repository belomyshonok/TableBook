"""Write and verify the local PostgreSQL connection without echoing the password."""

from getpass import getpass
from pathlib import Path
from urllib.parse import quote

import psycopg


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"


def main() -> None:
    user = input("Пользователь PostgreSQL [postgres]: ").strip() or "postgres"
    password = getpass("Пароль PostgreSQL (ввод скрыт): ")
    if not password:
        raise SystemExit("Пароль не может быть пустым.")

    dsn = f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@127.0.0.1:5432/tablebook"
    try:
        with psycopg.connect(dsn, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            database = cur.fetchone()[0]
    except psycopg.Error as exc:
        raise SystemExit(f"Подключение не выполнено: {exc}") from None

    ENV_FILE.write_text(f"DATABASE_URL={dsn}\n", encoding="utf-8")
    print(f"Подключение сохранено локально и проверено: база {database}.")


if __name__ == "__main__":
    main()
