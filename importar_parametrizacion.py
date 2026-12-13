# -*- coding: utf-8 -*-
"""
Carga la plantilla maestra de parametrizacion del sistema.

Uso:
    python importar_parametrizacion.py "ruta\\Plantilla_Parametrizacion_IntelliFleet.xlsx" --validar
    python importar_parametrizacion.py "ruta\\Plantilla_Parametrizacion_IntelliFleet.xlsx"

Opciones:
    --validar   Solo valida. No escribe en la base de datos.
    --json      Imprime el resultado completo en JSON.

La empresa no se registra en este archivo: cada despliegue ya es una
instalacion independiente. El script usa la misma conexion de la aplicacion
(variable DATABASE_URL del archivo .env). No inicia el scheduler ni los sockets.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from flask import Flask

from config import Config
from extensions import db
from services.importador_parametrizacion_service import (
    importar_parametrizacion_service,
)


def crear_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    return app


def imprimir_resultado(resultado, mostrar_json=False):
    if mostrar_json:
        print(json.dumps(resultado, indent=2, ensure_ascii=False, default=str))
        return

    print()
    print("=" * 72)
    print("RESULTADO DE LA IMPORTACION")
    print("=" * 72)

    if resultado.get("simulado"):
        print("MODO: VALIDACION (no se escribio nada)")
    else:
        print("MODO: CARGA REAL")

    print(f"Errores: {resultado.get('total_errores', 0)}")
    print(f"Advertencias: {resultado.get('total_advertencias', 0)}")

    errores = resultado.get("errores") or []
    if errores:
        print()
        print("ERRORES:")
        for error in errores:
            ubicacion = []
            if error.get("hoja"):
                ubicacion.append(str(error["hoja"]))
            if error.get("fila"):
                ubicacion.append(f"fila {error['fila']}")
            if error.get("columna"):
                ubicacion.append(str(error["columna"]))
            prefijo = " / ".join(ubicacion)
            print(f"  - {prefijo}: {error.get('mensaje')}")

    advertencias = resultado.get("advertencias") or []
    if advertencias:
        print()
        print("ADVERTENCIAS:")
        for advertencia in advertencias:
            ubicacion = []
            if advertencia.get("hoja"):
                ubicacion.append(str(advertencia["hoja"]))
            if advertencia.get("fila"):
                ubicacion.append(f"fila {advertencia['fila']}")
            prefijo = " / ".join(ubicacion)
            print(f"  - {prefijo}: {advertencia.get('mensaje')}")

    resumen = resultado.get("resumen") or {}
    if resumen:
        print()
        print("RESUMEN:")
        for clave, valores in resumen.items():
            creados = valores.get("creados", 0)
            actualizados = valores.get("actualizados", 0)
            print(
                f"  - {clave}: {creados} creado(s), "
                f"{actualizados} actualizado(s)"
            )

    print()
    if resultado.get("ok"):
        if resultado.get("simulado"):
            print("VALIDACION OK: el archivo esta listo para cargar.")
        else:
            print("OK: la parametrizacion quedo cargada y lista para operar.")
    else:
        print("NO SE GUARDO NADA. Corrija los errores y vuelva a intentar.")
    print("=" * 72)


def main():
    parser = argparse.ArgumentParser(
        description="Importa la plantilla maestra de parametrizacion en IntelliFleet."
    )
    parser.add_argument("archivo", help="Ruta del archivo .xlsx")
    parser.add_argument(
        "--validar",
        action="store_true",
        help="Solo valida el archivo, sin escribir en la base de datos.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Imprime el resultado completo en JSON.",
    )
    args = parser.parse_args()

    archivo = Path(args.archivo)
    if not archivo.exists():
        print(f"No existe el archivo: {archivo}")
        return 2

    if not archivo.suffix.lower() in (".xlsx", ".xlsm"):
        print("El archivo debe ser .xlsx o .xlsm")
        return 2

    app = crear_app()

    with app.app_context():
        resultado = importar_parametrizacion_service(
            str(archivo),
            simular=args.validar,
        )

    imprimir_resultado(resultado, mostrar_json=args.json)
    return 0 if resultado.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
