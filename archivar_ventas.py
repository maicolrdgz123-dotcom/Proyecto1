import sys

from modulo_ventas.archive_service import archive_due_sales


def main():
    cantidad = archive_due_sales()
    print(f"Proceso completado. Ventas archivadas: {cantidad}.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"No se completó el archivado: {error}", file=sys.stderr)
        raise SystemExit(1) from error
