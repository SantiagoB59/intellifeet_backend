from flask import Blueprint, request, jsonify
from flask_jwt_extended import get_jwt, jwt_required

from services.importador_service import (
    importar_excel_service
)
from services.importador_parametrizacion_service import (
    importar_parametrizacion_service
)

importador_bp = Blueprint(
    'importador',
    __name__
)


# ==========================
# IMPORTAR EXCEL (LEGADO)
# ==========================
@importador_bp.route(
    '',
    methods=['POST']
)
def importar_excel():

    try:

        archivo = request.files.get('file')

        if not archivo:
            return jsonify({
                "error": "Archivo requerido"
            }), 400

        resultado = importar_excel_service(archivo)

        return jsonify({
            "success": True,
            "message": "Importación completada",
            "resultado": resultado
        })

    except Exception as error:

        return jsonify({
            "success": False,
            "error": str(error)
        }), 500


# ==========================================================
# IMPORTAR PARAMETRIZACION COMPLETA (PLANTILLA MAESTRA)
# ==========================================================
@importador_bp.route(
    '/parametrizacion',
    methods=['POST']
)
@jwt_required()
def importar_parametrizacion():

    # Solo un administrador puede cargar o actualizar la parametrizacion.
    claims = get_jwt() or {}
    rol = str(claims.get('rol') or '').strip().lower()

    if rol not in ('admin', 'administrador'):
        return jsonify({
            "ok": False,
            "errores": [{
                "hoja": "",
                "fila": 0,
                "columna": "",
                "mensaje": "Solo un administrador puede importar la parametrizacion."
            }],
            "advertencias": [],
            "resumen": {},
            "total_errores": 1,
            "total_advertencias": 0
        }), 403

    archivo = request.files.get('file')

    if not archivo:
        return jsonify({
            "ok": False,
            "errores": [{
                "hoja": "",
                "fila": 0,
                "columna": "",
                "mensaje": "Archivo requerido (campo file)."
            }],
            "advertencias": [],
            "resumen": {},
            "total_errores": 1,
            "total_advertencias": 0
        }), 400

    simular = str(
        request.args.get('validar')
        or request.form.get('validar')
        or ''
    ).strip().lower() in ('1', 'true', 'si', 'sí', 'yes')

    resultado = importar_parametrizacion_service(
        archivo,
        simular=simular,
        usuario={
            "id": claims.get('sub'),
            "username": claims.get('username'),
            "rol": claims.get('rol'),
        }
    )

    return jsonify(resultado), (200 if resultado.get('ok') else 400)
