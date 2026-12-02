from flask import render_template

from modulo_temperatura_humedad import temperatura_humedad_bp


@temperatura_humedad_bp.get("/")
def inicio():
    return render_template("temperatura_humedad/inicio.html")

