import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv


def _parse_args():
    parser = argparse.ArgumentParser(description="Backend local de Proyecto Padre.")
    parser.add_argument("--env-file")
    parser.add_argument("--log-file")
    return parser.parse_args()


def _load_configuration(args):
    if args.env_file:
        env_path = Path(args.env_file).expanduser().resolve()
        if not env_path.is_file():
            raise FileNotFoundError(f"No existe el archivo de configuración: {env_path}")
        os.environ["DROGUERIA_ENV_FILE"] = str(env_path)
        load_dotenv(env_path, override=False)
    else:
        load_dotenv()

    log_path = None
    if args.log_file:
        log_path = Path(args.log_file).expanduser().resolve()
        log_path.parent.mkdir(parents=True, exist_ok=True)
    return log_path


def main():
    args = _parse_args()
    log_path = _load_configuration(args)
    if log_path:
        log_handle = log_path.open("a", encoding="utf-8", buffering=1)
        sys.stdout = log_handle
        sys.stderr = log_handle

    from init_db import main as initialize_database

    initialize_database()

    from waitress import serve

    from app import app

    port = int(os.getenv("PORT", "5000"))
    serve(app, host="127.0.0.1", port=port, threads=8)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"No se pudo iniciar Proyecto Padre: {error}", file=sys.stderr)
        raise SystemExit(1) from error
