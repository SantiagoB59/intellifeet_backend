from extensions import db


def finalizar_viaje(viaje, km_fin, observaciones=None):

    viaje.km_fin = km_fin
    viaje.observaciones = observaciones

    viaje.km_recorrido = km_fin - viaje.km_inicio
    viaje.estado = "FINALIZADO"

    # Actualizar únicamente el remolque.
    # No se baja el kilometraje si el remolque ya tiene un
    # acumulado mayor por la asociación con el cabezote.
    if viaje.remolque:
        viaje.remolque.km_actual = max(
            viaje.remolque.km_actual or 0,
            km_fin or 0
        )

    db.session.commit()

    return viaje