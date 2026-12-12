"""Create the first TableBook administrator without storing a plain password."""

from getpass import getpass

import psycopg

from connection import connect
from security import hash_password


def main() -> None:
    full_name = input("Имя администратора: ").strip()
    login = input("Логин (не менее 3 символов): ").strip()
    password = getpass("Пароль: ")
    confirmation = getpass("Повторите пароль: ")

    if len(full_name) < 2:
        raise SystemExit("Укажите имя администратора.")
    if len(login) < 3:
        raise SystemExit("Логин должен содержать не менее 3 символов.")
    if len(password) < 10:
        raise SystemExit("Пароль должен содержать не менее 10 символов.")
    if password != confirmation:
        raise SystemExit("Пароли не совпадают.")

    try:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO administrators (full_name, login, password_hash)
                       VALUES (%s, %s, %s)""",
                    (full_name, login, hash_password(password)),
                )
    except psycopg.errors.UniqueViolation:
        raise SystemExit("Администратор с таким логином уже существует.") from None

    print(f"Администратор «{full_name}» создан. Пароль в базе хранится только в виде хеша.")


if __name__ == "__main__":
    main()
