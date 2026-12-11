# ============================================================
# AS-BUILT
# SERVICIO - ASOCIACIÓN CABEZOTE / VEHÍCULO NO AUTOMOTOR
#
# Regla:
#   El cabezote es el que tiene odómetro y hace el preoperacional.
#   Cada vez que se registra su lectura final de kilometraje, la
#   diferencia recorrida se acumula en el vehículo no automotor
#   que tenga asociado (remolque, tanque, cama alta, etc.).
# ============================================================

from datetime import datetime
from zoneinfo import ZoneInfo

from extensions import db

from models import (
    AsociacionVehiculo,
    Vehiculo
)


BOGOTA = ZoneInfo("America/Bogota")


def ahora():
    return datetime.now(BOGOTA)


def obtener_asociacion_activa_cabezote(cabezote_id):
    if not cabezote_id:
        return None

    return (
        AsociacionVehiculo.query
        .filter(
            AsociacionVehiculo.cabezote_id == cabezote_id,
            AsociacionVehiculo.activo.is_(True)
        )
        .order_by(
            AsociacionVehiculo.fecha_inicio.desc(),
            AsociacionVehiculo.id.desc()
        )
        .first()
    )


def obtener_asociacion_activa_no_automotor(no_automotor_id):
    if not no_automotor_id:
        return None

    return (
        AsociacionVehiculo.query
        .filter(
            AsociacionVehiculo.no_automotor_id == no_automotor_id,
            AsociacionVehiculo.activo.is_(True)
        )
        .order_by(
            AsociacionVehiculo.fecha_inicio.desc(),
            AsociacionVehiculo.id.desc()
        )
        .first()
    )


def propagar_kilometraje_cabezote(
    cabezote,
    lectura_km,
    inspeccion_id=None
):
    """
    Suma al vehículo no automotor la diferencia de kilometraje
    registrada por el cabezote en el preoperacional.

    No hace commit: se deja a la transacción que llama para que
    la inspección y el kilometraje se guarden juntos.
    """

    if not cabezote or lectura_km is None:
        return None

    if not cabezote.tipo_vehiculo:
        return None

    nombre_tipo = (
        cabezote.tipo_vehiculo.nombre
        or ""
    ).strip().upper()

    # Solo las tractomulas pueden ser cabezote de este flujo.
    if (
        not cabezote.tipo_vehiculo.es_automotor
        or "TRACT" not in nombre_tipo
    ):
        return None

    asociacion = obtener_asociacion_activa_cabezote(
        cabezote.id
    )

    if not asociacion:
        return None

    no_automotor = asociacion.no_automotor

    if not no_automotor:
        return None

    try:
        lectura = float(lectura_km)
    except (TypeError, ValueError):
        return None

    ultima = asociacion.ultima_lectura_cabezote

    if ultima is None:
        asociacion.ultima_lectura_cabezote = lectura
        return {
            "delta": 0,
            "asociacion_id": asociacion.id,
            "no_automotor_id": no_automotor.id,
            "km_anterior": no_automotor.km_actual or 0,
            "km_nuevo": no_automotor.km_actual or 0
        }

    try:
        ultima = float(ultima)
    except (TypeError, ValueError):
        asociacion.ultima_lectura_cabezote = lectura
        return None

    delta = lectura - ultima

    # Si el odómetro fue reemplazado o corregido, no se suma un
    # valor negativo: solo se reajusta la base para el próximo tramo.
    if delta < 0:
        asociacion.ultima_lectura_cabezote = lectura
        return {
            "delta": 0,
            "asociacion_id": asociacion.id,
            "no_automotor_id": no_automotor.id,
            "km_anterior": no_automotor.km_actual or 0,
            "km_nuevo": no_automotor.km_actual or 0,
            "reajuste": True
        }

    if delta == 0:
        asociacion.ultima_lectura_cabezote = lectura
        return {
            "delta": 0,
            "asociacion_id": asociacion.id,
            "no_automotor_id": no_automotor.id,
            "km_anterior": no_automotor.km_actual or 0,
            "km_nuevo": no_automotor.km_actual or 0
        }

    km_anterior = float(no_automotor.km_actual or 0)

    km_nuevo = int(round(km_anterior + delta))

    no_automotor.km_actual = km_nuevo

    asociacion.km_acumulados = (
        float(asociacion.km_acumulados or 0)
        + delta
    )

    asociacion.ultima_lectura_cabezote = lectura

    return {
        "delta": delta,
        "asociacion_id": asociacion.id,
        "no_automotor_id": no_automotor.id,
        "no_automotor_placa": no_automotor.placa,
        "km_anterior": km_anterior,
        "km_nuevo": km_nuevo,
        "inspeccion_id": inspeccion_id
    }
