import os

from dotenv import load_dotenv
from flask import Flask, redirect, url_for

load_dotenv()


def create_app():
    app = Flask(__name__)
    app.config.from_object("config.Config")

    from modulo_inventario import inventario_bp
    from modulo_temperatura_humedad import temperatura_humedad_bp

    app.register_blueprint(inventario_bp)
    app.register_blueprint(temperatura_humedad_bp)

    @app.get("/")
    def inicio():
        return redirect(url_for("inventario.lista"))

    @app.get("/health")
    def health():
        return {"status": "ok"}, 200

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
    )

