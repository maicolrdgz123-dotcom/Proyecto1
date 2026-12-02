import os
from contextlib import contextmanager

import psycopg2
from dotenv import load_dotenv

load_dotenv()


@contextmanager
def get_connection():
    """Abre una conexión PostgreSQL y la cierra al salir del bloque."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "Falta DATABASE_URL. Copia .env.example a .env y configura PostgreSQL."
        )

    connection = psycopg2.connect(database_url)
    try:
        yield connection
    finally:
        connection.close()

