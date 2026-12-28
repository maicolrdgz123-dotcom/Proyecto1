import sys

from modulo_ventas.archive_service import purge_expired_sales


def main():
    resultado = purge_expired_sales()
    print(
        f"Proceso completado. Ventas eliminadas: {resultado['ventas']}. "
        f"ZIP eliminados: {resultado['zips']}."
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"No se completó la depuración: {error}", file=sys.stderr)
        raise SystemExit(1) from error
