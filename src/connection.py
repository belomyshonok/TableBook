"""PostgreSQL connection setup for TableBook."""

import os

import psycopg
from dotenv import load_dotenv


load_dotenv()


def connect() -> psycopg.Connection:
    """Open a connection using DATABASE_URL from the environment or .env."""
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise RuntimeError("Не задан DATABASE_URL. Скопируйте .env.example в .env и укажите параметры PostgreSQL.")
    return psycopg.connect(dsn)
