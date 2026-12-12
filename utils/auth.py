from flask import jsonify, request
from flask_jwt_extended import (
    get_jwt,
    get_jwt_identity,
    verify_jwt_in_request
)


def obtener_usuario_actual():
    """
    Obtiene el usuario autenticado desde el JWT.
    """

    identity = get_jwt_identity()
    claims = get_jwt()

    if not identity:
        return None

    try:
        usuario_id = int(identity)
    except (TypeError, ValueError):
        return None

    return {
        "id": usuario_id,
        "username": claims.get("username"),
        "rol": claims.get("rol")
    }


def proteger_blueprint_por_roles(
    blueprint,
    roles_permitidos,
    mensaje="No tienes permiso para realizar esta acción."
):
    """
    Protege todas las rutas de un blueprint por rol.

    Se usa para impedir que los operadores accedan a los módulos
    administrativos de mantenimiento.
    """

    roles = tuple(
        str(rol).strip().lower()
        for rol in roles_permitidos
    )

    @blueprint.before_request
    def _validar_rol():

        if request.method == "OPTIONS":
            return None

        verify_jwt_in_request()

        claims = get_jwt() or {}
        rol = str(claims.get("rol") or "").strip().lower()

        if rol not in roles:
            return jsonify({
                "success": False,
                "error": mensaje
            }), 403

        return None