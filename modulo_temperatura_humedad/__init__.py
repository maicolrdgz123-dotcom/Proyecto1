from flask import Blueprint

temperatura_humedad_bp = Blueprint(
    "temperatura_humedad",
    __name__,
    url_prefix="/temperatura-humedad",
    template_folder="templates",
)

from modulo_temperatura_humedad import routes  # noqa: E402,F401

