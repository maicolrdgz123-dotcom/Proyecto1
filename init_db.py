from pathlib import Path

from dotenv import load_dotenv

from db import get_connection

load_dotenv()


def main():
    schema_path = Path(__file__).parent / "database" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")

    with get_connection() as connection:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(schema)

    print("Tablas creadas o verificadas correctamente.")


if __name__ == "__main__":
    main()

