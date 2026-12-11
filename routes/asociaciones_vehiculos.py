# ============================================================
# AS-BUILT
# RUTAS - ASOCIACIONES CABEZOTE / VEHÍCULO NO AUTOMOTOR
# ============================================================

from flask import Blueprint, request, jsonify
from sqlalchemy import or_

from extensions import db

from models import (
    AsociacionVehiculo,
    Vehiculo
)

from services.asociaciones_vehiculos_service import (
    ahora,
    obtener_asociacion_activa_cabezote,
    obtener_asociacion_activa_no_automotor,
    propagar_kilometraje_cabezote
)


asociaciones_vehiculos_bp = Blueprint(
    "asociaciones_vehiculos",
    __name__
)


def _error(mensaje, status=400):
    return jsonify({"error": mensaje}), status


def _vehiculo_opcion(vehiculo):
    return {
        "id": vehiculo.id,
        "placa": vehiculo.placa,
        "tipo_vehiculo": (
            vehiculo.tipo_vehiculo.nombre
            if vehiculo.tipo_vehiculo else None
        ),
        "es_automotor": (
            vehiculo.tipo_vehiculo.es_automotor
            if vehiculo.tipo_vehiculo else None
        ),
        "marca": vehiculo.marca,
        "modelo": vehiculo.modelo,
        "km_actual": vehiculo.km_actual or 0
    }


def _es_tractomula(vehiculo):
    """
    Solo las tractomulas pueden actuar como cabezote en este flujo.
    Se incluyen Tractomula y Mini-Tractomula del catálogo.
    """

    if not vehiculo or not vehiculo.tipo_vehiculo:
        return False

    nombre = (
        vehiculo.tipo_vehiculo.nombre
        or ""
    ).strip().upper()

    return (
        vehiculo.tipo_vehiculo.es_automotor
        and "TRACT" in nombre
    )


# ============================================================
# OPCIONES PARA EL FORMULARIO
# ============================================================

@asociaciones_vehiculos_bp.get("/opciones")
def opciones():

    automotores = (
        Vehiculo.query
        .filter(Vehiculo.activo.is_(True))
        .order_by(Vehiculo.placa.asc())
        .all()
    )

    automotores = [
        vehiculo
        for vehiculo in automotores
        if _es_tractomula(vehiculo)
    ]

    no_automotores = (
        Vehiculo.query
        .filter(Vehiculo.activo.is_(True))
        .order_by(Vehiculo.placa.asc())
        .all()
    )

    no_automotores = [
        vehiculo
        for vehiculo in no_automotores
        if (
            vehiculo.tipo_vehiculo
            and not vehiculo.tipo_vehiculo.es_automotor
        )
    ]

    return jsonify({
        "automotores": [
            _vehiculo_opcion(v)
            for v in automotores
        ],
        "no_automotores": [
            _vehiculo_opcion(v)
            for v in no_automotores
        ],
        "asociaciones_activas": [
            a.to_dict()
            for a in (
                AsociacionVehiculo.query
                .filter(AsociacionVehiculo.activo.is_(True))
                .order_by(AsociacionVehiculo.fecha_inicio.desc())
                .all()
            )
        ]
    })


# ============================================================
# LISTAR ASOCIACIONES
# ============================================================

@asociaciones_vehiculos_bp.get("")
def listar():

    activo = request.args.get("activo")

    query = AsociacionVehiculo.query

    if activo in ["1", "true", "True"]:
        query = query.filter(
            AsociacionVehiculo.activo.is_(True)
        )

    elif activo in ["0", "false", "False"]:
        query = query.filter(
            AsociacionVehiculo.activo.is_(False)
        )

    asociaciones = (
        query
        .order_by(
            AsociacionVehiculo.activo.desc(),
            AsociacionVehiculo.fecha_inicio.desc(),
            AsociacionVehiculo.id.desc()
        )
        .all()
    )

    return jsonify([
        asociacion.to_dict()
        for asociacion in asociaciones
    ])


# ============================================================
# CREAR ASOCIACIÓN
# ============================================================

@asociaciones_vehiculos_bp.post("")
def crear():

    data = request.get_json(silent=True) or {}

    try:
        cabezote_id = int(data.get("cabezote_id"))
        no_automotor_id = int(data.get("no_automotor_id"))
    except (TypeError, ValueError):
        return _error(
            "Debe seleccionar el cabezote y el vehículo no automotor."
        )

    if cabezote_id == no_automotor_id:
        return _error(
            "El cabezote y el vehículo no automotor deben ser diferentes."
        )

    cabezote = Vehiculo.query.get(cabezote_id)
    no_automotor = Vehiculo.query.get(no_automotor_id)

    if not cabezote:
        return _error("El cabezote seleccionado no existe.", 404)

    if not no_automotor:
        return _error(
            "El vehículo no automotor seleccionado no existe.",
            404
        )

    if not _es_tractomula(cabezote):
        return _error(
            "El cabezote debe ser una tractomula."
        )

    if (
        not no_automotor.tipo_vehiculo
        or no_automotor.tipo_vehiculo.es_automotor
    ):
        return _error(
            "El vehículo seleccionado debe ser de tipo no automotor."
        )

    km_inicial = data.get("km_cabezote_inicial")

    if km_inicial in [None, ""]:
        km_inicial = cabezote.km_actual or 0

    try:
        km_inicial = float(km_inicial)
    except (TypeError, ValueError):
        return _error(
            "La lectura inicial del cabezote no es válida."
        )

    if km_inicial < 0:
        return _error(
            "La lectura inicial del cabezote no puede ser negativa."
        )

    # Un cabezote y un no automotor solo pueden tener una
    # asociación activa a la vez.
    asociaciones_abiertas = (
        AsociacionVehiculo.query
        .filter(
            AsociacionVehiculo.activo.is_(True),
            or_(
                AsociacionVehiculo.cabezote_id == cabezote.id,
                AsociacionVehiculo.no_automotor_id == no_automotor.id
            )
        )
        .all()
    )

    for asociacion in asociaciones_abiertas:
        asociacion.activo = False
        asociacion.fecha_fin = ahora()

    asociacion = AsociacionVehiculo(
        cabezote_id=cabezote.id,
        no_automotor_id=no_automotor.id,
        activo=True,
        fecha_inicio=ahora(),
        usuario_id=data.get("usuario_id"),
        lugar=data.get("lugar"),
        observaciones=data.get("observaciones"),
        km_cabezote_inicial=km_inicial,
        ultima_lectura_cabezote=km_inicial,
        km_no_automotor_inicial=no_automotor.km_actual or 0,
        km_acumulados=0
    )

    db.session.add(asociacion)
    db.session.commit()

    return jsonify({
        "message": "Asociación creada correctamente.",
        "asociacion": asociacion.to_dict()
    }), 201


# ============================================================
# ACTUALIZAR LUGAR / OBSERVACIONES
# ============================================================

@asociaciones_vehiculos_bp.put("/<int:asociacion_id>")
def actualizar(asociacion_id):

    asociacion = AsociacionVehiculo.query.get(asociacion_id)

    if not asociacion:
        return _error("La asociación no existe.", 404)

    data = request.get_json(silent=True) or {}

    if "lugar" in data:
        asociacion.lugar = data.get("lugar")

    if "observaciones" in data:
        asociacion.observaciones = data.get("observaciones")

    db.session.commit()

    return jsonify(asociacion.to_dict())


# ============================================================
# DESASOCIAR
# ============================================================

@asociaciones_vehiculos_bp.put("/<int:asociacion_id>/desasociar")
def desasociar(asociacion_id):

    asociacion = AsociacionVehiculo.query.get(asociacion_id)

    if not asociacion:
        return _error("La asociación no existe.", 404)

    if not asociacion.activo:
        return jsonify({
            "message": "La asociación ya estaba cerrada.",
            "asociacion": asociacion.to_dict()
        })

    asociacion.activo = False
    asociacion.fecha_fin = ahora()

    db.session.commit()

    return jsonify({
        "message": "Vehículo desasociado correctamente.",
        "asociacion": asociacion.to_dict()
    })


# ============================================================
# ASOCIACIÓN ACTIVA DE UN CABEZOTE
# ============================================================

@asociaciones_vehiculos_bp.get("/cabezote/<int:cabezote_id>/activa")
def activa_por_cabezote(cabezote_id):

    asociacion = obtener_asociacion_activa_cabezote(
        cabezote_id
    )

    if not asociacion:
        return jsonify(None)

    return jsonify(asociacion.to_dict())


# ============================================================
# SINCRONIZAR MANUALMENTE
#
# Útil si el cabezote ya tenía una lectura registrada y se
# asoció después, o si se necesita corregir el acumulado.
# ============================================================

@asociaciones_vehiculos_bp.post("/sincronizar")
def sincronizar():

    data = request.get_json(silent=True) or {}

    cabezote = Vehiculo.query.get(
        data.get("cabezote_id")
    )

    if not cabezote:
        return _error("El cabezote no existe.", 404)

    lectura = data.get("lectura")

    if lectura in [None, ""]:
        lectura = cabezote.km_actual

    resultado = propagar_kilometraje_cabezote(
        cabezote,
        lectura
    )

    if not resultado:
        return _error(
            "El cabezote no tiene una asociación activa.",
            404
        )

    db.session.commit()

    return jsonify(resultado)


# ============================================================
# CONSULTAR ASOCIACIÓN ACTIVA DE UN NO AUTOMOTOR
# ============================================================

@asociaciones_vehiculos_bp.get("/no-automotor/<int:no_automotor_id>/activa")
def activa_por_no_automotor(no_automotor_id):

    asociacion = obtener_asociacion_activa_no_automotor(
        no_automotor_id
    )

    if not asociacion:
        return jsonify(None)

    return jsonify(asociacion.to_dict())
