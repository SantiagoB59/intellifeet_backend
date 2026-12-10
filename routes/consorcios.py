# ============================================================
# AS-BUILT
# RUTAS - CONSORCIOS
# ============================================================

import os
import uuid

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from extensions import db
from models import Consorcio
from utils.auth import obtener_usuario_actual
from services.control_diario_service import (
    obtener_usuario,
    validar_rol_admin
)


consorcios_bp = Blueprint(
    "consorcios",
    __name__
)

UPLOAD_FOLDER = os.path.join(
    "uploads",
    "consorcios"
)

ALLOWED_LOGO_EXTENSIONS = {
    "png",
    "jpg",
    "jpeg"
}

MAX_LOGO_SIZE = 4 * 1024 * 1024


def _usuario_actual():
    datos = obtener_usuario_actual()

    if not datos:
        return None

    return obtener_usuario(datos.get("id"))


def _solo_admin(usuario):
    return validar_rol_admin(usuario)


def _limpiar(valor):
    if valor is None:
        return None

    texto = str(valor).strip()

    return texto or None


def _extension_permitida(nombre):
    if not nombre or "." not in nombre:
        return False

    extension = nombre.rsplit(".", 1)[1].lower()

    return extension in ALLOWED_LOGO_EXTENSIONS


def _guardar_logo(archivo):
    if not archivo or not getattr(archivo, "filename", None):
        return None

    if not _extension_permitida(archivo.filename):
        raise ValueError(
            "El logo debe ser PNG, JPG o JPEG."
        )

    try:
        archivo.stream.seek(0, os.SEEK_END)
        tamano = archivo.stream.tell()
        archivo.stream.seek(0)

        if tamano > MAX_LOGO_SIZE:
            raise ValueError(
                "El logo no puede superar los 4 MB."
            )
    except (OSError, AttributeError):
        pass

    extension = archivo.filename.rsplit(".", 1)[1].lower()

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

    nombre_archivo = f"{uuid.uuid4().hex}.{extension}"
    ruta_fisica = os.path.join(UPLOAD_FOLDER, nombre_archivo)

    archivo.save(ruta_fisica)

    return {
        "logo_path": f"consorcios/{nombre_archivo}",
        "logo_nombre": archivo.filename,
        "ruta_fisica": ruta_fisica
    }


def _eliminar_logo(ruta):
    if not ruta:
        return

    try:
        ruta_fisica = os.path.join(
            "uploads",
            str(ruta).replace("\\", "/")
        )

        if os.path.exists(ruta_fisica):
            os.remove(ruta_fisica)
    except OSError:
        pass


def _datos_formulario():
    return request.form if request.form else (request.get_json(silent=True) or {})


@consorcios_bp.get("")
@jwt_required()
def listar():

    usuario = _usuario_actual()

    if not usuario:
        return jsonify({"error": "Usuario no encontrado"}), 404

    solo_activos = str(
        request.args.get("activos", "")
    ).lower() in ("1", "true", "si", "sí")

    query = Consorcio.query

    if solo_activos:
        query = query.filter(Consorcio.activo.is_(True))

    consorcios = query.order_by(
        Consorcio.nombre.asc()
    ).all()

    return jsonify([
        c.to_dict()
        for c in consorcios
    ]), 200


@consorcios_bp.get("/<int:consorcio_id>")
@jwt_required()
def obtener(consorcio_id):

    if not _usuario_actual():
        return jsonify({"error": "Usuario no encontrado"}), 404

    consorcio = Consorcio.query.get(consorcio_id)

    if not consorcio:
        return jsonify({"error": "Consorcio no encontrado"}), 404

    return jsonify(consorcio.to_dict()), 200


@consorcios_bp.post("")
@jwt_required()
def crear():

    usuario = _usuario_actual()

    if not usuario:
        return jsonify({"error": "Usuario no encontrado"}), 404

    if not _solo_admin(usuario):
        return jsonify({
            "error": "No tiene permisos para administrar consorcios"
        }), 403

    datos = _datos_formulario()

    nombre = _limpiar(datos.get("nombre"))

    if not nombre:
        return jsonify({"error": "El nombre es obligatorio"}), 400

    if Consorcio.query.filter_by(nombre=nombre).first():
        return jsonify({
            "error": "Ya existe un consorcio con ese nombre"
        }), 400

    logo_info = None

    try:
        logo_info = _guardar_logo(request.files.get("logo"))

        consorcio = Consorcio(
            nombre=nombre,
            nit=_limpiar(datos.get("nit")),
            direccion=_limpiar(datos.get("direccion")),
            ciudad=_limpiar(datos.get("ciudad")),
            telefono=_limpiar(datos.get("telefono")),
            email=_limpiar(datos.get("email")),
            logo_path=logo_info["logo_path"] if logo_info else None,
            logo_nombre=logo_info["logo_nombre"] if logo_info else None,
            activo=True
        )

        db.session.add(consorcio)
        db.session.commit()

        return jsonify(consorcio.to_dict()), 201

    except ValueError as e:
        db.session.rollback()

        if logo_info:
            _eliminar_logo(logo_info["logo_path"])

        return jsonify({"error": str(e)}), 400

    except Exception as e:
        db.session.rollback()

        if logo_info:
            _eliminar_logo(logo_info["logo_path"])

        return jsonify({
            "error": "No fue posible crear el consorcio",
            "detail": str(e)
        }), 500


@consorcios_bp.put("/<int:consorcio_id>")
@jwt_required()
def actualizar(consorcio_id):

    usuario = _usuario_actual()

    if not usuario:
        return jsonify({"error": "Usuario no encontrado"}), 404

    if not _solo_admin(usuario):
        return jsonify({
            "error": "No tiene permisos para administrar consorcios"
        }), 403

    consorcio = Consorcio.query.get(consorcio_id)

    if not consorcio:
        return jsonify({"error": "Consorcio no encontrado"}), 404

    datos = _datos_formulario()

    nombre = _limpiar(datos.get("nombre"))

    if not nombre:
        return jsonify({"error": "El nombre es obligatorio"}), 400

    existente = Consorcio.query.filter(
        Consorcio.nombre == nombre,
        Consorcio.id != consorcio_id
    ).first()

    if existente:
        return jsonify({
            "error": "Ya existe un consorcio con ese nombre"
        }), 400

    logo_anterior = consorcio.logo_path
    logo_info = None

    try:
        logo_info = _guardar_logo(request.files.get("logo"))

        consorcio.nombre = nombre
        consorcio.nit = _limpiar(datos.get("nit"))
        consorcio.direccion = _limpiar(datos.get("direccion"))
        consorcio.ciudad = _limpiar(datos.get("ciudad"))
        consorcio.telefono = _limpiar(datos.get("telefono"))
        consorcio.email = _limpiar(datos.get("email"))

        if "activo" in datos:
            consorcio.activo = str(
                datos.get("activo")
            ).lower() in ("1", "true", "si", "sí")

        if logo_info:
            consorcio.logo_path = logo_info["logo_path"]
            consorcio.logo_nombre = logo_info["logo_nombre"]

        db.session.commit()

        if logo_info and logo_anterior:
            _eliminar_logo(logo_anterior)

        return jsonify(consorcio.to_dict()), 200

    except ValueError as e:
        db.session.rollback()

        if logo_info:
            _eliminar_logo(logo_info["logo_path"])

        return jsonify({"error": str(e)}), 400

    except Exception as e:
        db.session.rollback()

        if logo_info:
            _eliminar_logo(logo_info["logo_path"])

        return jsonify({
            "error": "No fue posible actualizar el consorcio",
            "detail": str(e)
        }), 500


@consorcios_bp.delete("/<int:consorcio_id>")
@jwt_required()
def eliminar(consorcio_id):

    usuario = _usuario_actual()

    if not usuario:
        return jsonify({"error": "Usuario no encontrado"}), 404

    if not _solo_admin(usuario):
        return jsonify({
            "error": "No tiene permisos para administrar consorcios"
        }), 403

    consorcio = Consorcio.query.get(consorcio_id)

    if not consorcio:
        return jsonify({"error": "Consorcio no encontrado"}), 404

    # Se conserva el histórico de tanqueos e inspecciones.
    consorcio.activo = False

    db.session.commit()

    return jsonify({
        "message": "Consorcio desactivado correctamente"
    }), 200
