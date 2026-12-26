"""Arma la carpeta del paquete MSIX:  python tienda/preparar_paquete.py <carpeta del programa> <destino>

La identidad sale de estas variables (los valores los da Partner Center, en Identidad del producto):
TIENDA_NOMBRE_PAQUETE, TIENDA_EDITOR_ID, TIENDA_EDITOR, TIENDA_NOMBRE_VISIBLE
"""
import os
import re
import shutil
import sys
from xml.sax.saxutils import escape

AQUI = os.path.dirname(os.path.abspath(__file__))


def version():
    with open(os.path.join(AQUI, "..", "programa", "luces_app.py"), encoding="utf-8") as f:
        return re.search(r'^VERSION = "(\d+\.\d+\.\d+)"', f.read(), re.M).group(1)


def main(origen, destino):
    datos = {
        "NOMBRE_PAQUETE": os.environ.get("TIENDA_NOMBRE_PAQUETE") or "Prueba.OzRGB",
        "EDITOR_ID": os.environ.get("TIENDA_EDITOR_ID") or "CN=Prueba",
        "EDITOR": os.environ.get("TIENDA_EDITOR") or "Prueba",
        "NOMBRE_VISIBLE": os.environ.get("TIENDA_NOMBRE_VISIBLE") or "OzRGB",
        "VERSION": version(),
    }
    shutil.rmtree(destino, ignore_errors=True)
    shutil.copytree(origen, destino)
    shutil.copytree(os.path.join(AQUI, "Assets"), os.path.join(destino, "Assets"))
    with open(os.path.join(AQUI, "AppxManifest.xml"), encoding="utf-8") as f:
        texto = f.read()
    for clave, valor in datos.items():
        texto = texto.replace("@%s@" % clave, escape(valor, {'"': "&quot;"}))
    with open(os.path.join(destino, "AppxManifest.xml"), "w", encoding="utf-8") as f:
        f.write(texto)
    if datos["NOMBRE_PAQUETE"].startswith("Prueba."):
        print("Falta la identidad de Partner Center: este paquete es solo de prueba.")
    print("Paquete preparado, version", datos["VERSION"])


if __name__ == "__main__":
    main(*sys.argv[1:3])
