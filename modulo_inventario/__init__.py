from flask import Blueprint

inventario_bp = Blueprint(
    "inventario",
    __name__,
    url_prefix="/inventario",
    template_folder="templates",
)

from modulo_inventario import routes  # noqa: E402,F401

