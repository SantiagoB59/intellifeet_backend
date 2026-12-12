from flask import Blueprint, request, jsonify
from models import (
    db,
    Maquinaria,
    MaquinariaPlanItem,
    PlanItem,
    MaquinariaMantenimiento,
    codigo_tipo_mantenimiento
)

from datetime import date

from utils.auth import proteger_blueprint_por_roles

maquinaria_plan_bp = Blueprint(
    'maquinaria_plan',
    __name__
)

proteger_blueprint_por_roles(
    maquinaria_plan_bp,
    ("admin", "administrador", "supervisor", "mecanico"),
    "Los operadores no pueden administrar planes de mantenimiento."
)

# =========================================
# CREAR PLAN
# =========================================
@maquinaria_plan_bp.route(
    '/maquinaria/<int:maquinaria_id>/plan',
    methods=['POST']
)
def crear_plan(maquinaria_id):

    data = request.get_json()

    maquinaria = Maquinaria.query.get_or_404(maquinaria_id)

    horometro_base = int(
        maquinaria.horometro_actual or 0
    )

    plan_item_id = data.get('plan_item_id')

    plan_item = (
        PlanItem.query.get(plan_item_id)
        if plan_item_id else None
    )

    # =====================================
    # CORRECTIVO: SIN PROGRAMACIÓN
    # =====================================

    es_correctivo = (
        codigo_tipo_mantenimiento(
            plan_item.tipo_mantenimiento
            if plan_item else None
        ) == 'CR'
    )

    frecuencia_horas = data.get('frecuencia_horas')

    if not es_correctivo and not frecuencia_horas:
        return jsonify({
            "error": "frecuencia_horas es requerida"
        }), 400

    if es_correctivo:
        try:
            ultima_horas = float(
                data.get('horometro_realizado')
                or maquinaria.horometro_actual
                or 0
            )
        except (TypeError, ValueError):
            ultima_horas = maquinaria.horometro_actual or 0

        try:
            ultima_fecha = date.fromisoformat(
                str(data.get('fecha_realizado'))[:10]
            )
        except (TypeError, ValueError):
            ultima_fecha = date.today()
    else:
        ultima_horas = horometro_base
        ultima_fecha = date.today()

    mpi = MaquinariaPlanItem(
        maquinaria_id=maquinaria.id,

        plan_item_id=plan_item_id,

        frecuencia_horas=(
            None if es_correctivo
            else int(frecuencia_horas)
        ),

        alerta_horas=(
            None if es_correctivo
            else int(data.get('alerta_horas', 20))
        ),

        horas_base=horometro_base,

        ultima_horas=ultima_horas,

        ultima_fecha=ultima_fecha,

        activo=True
    )

    db.session.add(mpi)
    db.session.commit()

    return jsonify(mpi.to_dict()), 201


# =========================================
# OBTENER PLANES
# =========================================
@maquinaria_plan_bp.route(
    '/maquinaria/<int:maquinaria_id>/plan',
    methods=['GET']
)
def obtener_planes(maquinaria_id):

    items = MaquinariaPlanItem.query.filter_by(
        maquinaria_id=maquinaria_id,
        activo=True
    ).all()

    return jsonify([
        i.to_dict()
        for i in items
    ])


# =========================================
# ALERTAS
# =========================================
@maquinaria_plan_bp.route(
    '/maquinaria/alertas',
    methods=['GET']
)
def alertas():

    items = MaquinariaPlanItem.query.filter_by(
        activo=True
    ).all()

    response = []

    for i in items:

        restantes = i.calcular_horas_restantes()

        if restantes is None:
            continue

        if restantes <= i.alerta_horas:

            response.append({
                "maquinaria_id": i.maquinaria_id,

                "codigo": (
                    i.maquinaria.codigo
                    if i.maquinaria else None
                ),

                "estado": i.calcular_estado(),

                "horometro_actual": (
                    i.maquinaria.horometro_actual
                    if i.maquinaria else 0
                ),

                "horas_programadas": i.calcular_horas_programadas(),

                "horas_restantes": restantes,

                "plan_item": (
                    i.plan_item.to_dict()
                    if i.plan_item else None
                )
            })

    return jsonify(response)


# =========================================
# COMPLETAR MANTENIMIENTO
# =========================================
# =========================================
# COMPLETAR MANTENIMIENTO
# =========================================
@maquinaria_plan_bp.route(
    '/maquinaria/plan/<int:id>/completar',
    methods=['PUT']
)
def completar(id):

    mpi = MaquinariaPlanItem.query.get_or_404(id)

    maquinaria = Maquinaria.query.get_or_404(
        mpi.maquinaria_id
    )

    # =========================================
    # DATOS RECIBIDOS
    # =========================================

    data = request.get_json() or {}

    # =========================================
    # TIPO DE MANTENIMIENTO
    # =========================================

    es_correctivo = (
        mpi.plan_item
        and codigo_tipo_mantenimiento(
            mpi.plan_item.tipo_mantenimiento
        ) == 'CR'
    )

    horas_programadas = data.get(
        'horas_programadas'
    )

    # =========================================
    # VALIDAR HORAS PROGRAMADAS
    # =========================================

    if horas_programadas is None and not es_correctivo:

        # Si no viene desde frontend,
        # buscamos la primera ocurrencia pendiente
        ocurrencias = mpi.calcular_ocurrencias()

        realizadas = {
            m.horas_programadas
            for m in MaquinariaMantenimiento.query.filter_by(
                maquinaria_id=mpi.maquinaria_id,
                maquinaria_plan_item_id=mpi.id,
                completado=True
            ).all()
            if m.horas_programadas is not None
        }

        pendientes = [
            h for h in ocurrencias
            if h not in realizadas
        ]

        if not pendientes:

            return jsonify({
                "error": "No hay ocurrencias pendientes para completar"
            }), 400

        horas_programadas = pendientes[0]

    # =========================================
    # VALIDAR QUE LA OCURRENCIA PERTENEZCA AL PLAN
    # =========================================

    if horas_programadas is not None:

        horas_programadas = int(horas_programadas)

        ocurrencias = mpi.calcular_ocurrencias()

        if horas_programadas not in ocurrencias:

            return jsonify({
                "error": (
                    "La hora programada no corresponde "
                    "a una ocurrencia válida del plan"
                )
            }), 400

        # =========================================
        # VERIFICAR SI YA FUE COMPLETADA
        # =========================================

        existente = MaquinariaMantenimiento.query.filter_by(
            maquinaria_id=mpi.maquinaria_id,
            maquinaria_plan_item_id=mpi.id,
            horas_programadas=horas_programadas,
            completado=True
        ).first()

        if existente:

            return jsonify({
                "error": "Esta ocurrencia ya fue completada",
                "mantenimiento": existente.to_dict()
            }), 409

    # =========================================
    # HORAS REALES
    # =========================================

    horas_actuales = (
        maquinaria.horometro_actual or 0
    )

    # =========================================
    # CREAR MANTENIMIENTO
    # =========================================

    mantenimiento = MaquinariaMantenimiento(

        maquinaria_id=mpi.maquinaria_id,

        maquinaria_plan_item_id=mpi.id,

        plan_item_id=mpi.plan_item_id,

        fecha=date.today(),

        # Horas reales en las que se hizo
        horas=horas_actuales,

        # Horas en las que estaba programado
        horas_programadas=horas_programadas,

        tipo=codigo_tipo_mantenimiento(
            data.get('tipo')
            or (
                mpi.plan_item.tipo_mantenimiento
                if mpi.plan_item
                else None
            )
        ),

        completado=True
    )

    db.session.add(mantenimiento)

    # =========================================
    # ACTUALIZAR ÚLTIMA EJECUCIÓN
    # =========================================

    # Un correctivo no reinicia el ciclo del plan.
    if not es_correctivo:

        mpi.ultima_horas = horas_actuales
        mpi.ultima_fecha = date.today()

    # IMPORTANTE:
    # NO modificar horas_base
    #
    # horas_base sigue siendo la hora desde la cual nacio el plan.

    # CORRECTIVO: no vuelve a pedirse
    if es_correctivo:
        mpi.activo = False

    db.session.commit()

    # =========================================
    # RESPUESTA
    # =========================================

    return jsonify({
        "message": "Mantenimiento registrado",
        "mantenimiento": mantenimiento.to_dict()
    }), 201


# =========================================
# EDITAR PLAN MAQUINARIA
# =========================================
@maquinaria_plan_bp.route(
    '/maquinaria/plan/<int:id>',
    methods=['PUT']
)
def actualizar_plan(id):

    mpi = MaquinariaPlanItem.query.get_or_404(id)

    data = request.get_json(silent=True) or {}

    es_correctivo = (
        mpi.plan_item
        and codigo_tipo_mantenimiento(
            mpi.plan_item.tipo_mantenimiento
        ) == 'CR'
    )

    if not es_correctivo:

        try:
            frecuencia_horas = int(
                data.get(
                    'frecuencia_horas',
                    mpi.frecuencia_horas or 0
                ) or 0
            )

            alerta_horas = int(
                data.get(
                    'alerta_horas',
                    mpi.alerta_horas or 0
                ) or 0
            )

        except (TypeError, ValueError):
            return jsonify({
                "error": "Los valores de frecuencia y alerta deben ser numéricos"
            }), 400

        if frecuencia_horas <= 0:
            return jsonify({
                "error": "La frecuencia debe ser mayor a cero"
            }), 400

        if alerta_horas < 0:
            return jsonify({
                "error": "La alerta no puede ser negativa"
            }), 400

        mpi.frecuencia_horas = frecuencia_horas
        mpi.alerta_horas = alerta_horas

    else:
        if 'frecuencia_horas' in data:
            mpi.frecuencia_horas = data.get('frecuencia_horas')

        if 'alerta_horas' in data:
            mpi.alerta_horas = data.get('alerta_horas')

        if (
            'horometro_realizado' in data
            or 'ultima_horas' in data
        ):
            valor = data.get(
                'horometro_realizado',
                data.get('ultima_horas')
            )

            try:
                mpi.ultima_horas = float(valor)
            except (TypeError, ValueError):
                pass

        if data.get('fecha_realizado'):
            try:
                mpi.ultima_fecha = date.fromisoformat(
                    str(data.get('fecha_realizado'))[:10]
                )
            except (TypeError, ValueError):
                pass

    db.session.commit()

    return jsonify(mpi.to_dict()), 200


# =========================================
# ELIMINAR PLAN MAQUINARIA
# =========================================
@maquinaria_plan_bp.route(
    '/maquinaria/plan/<int:id>',
    methods=['DELETE']
)
def eliminar_plan(id):

    mpi = MaquinariaPlanItem.query.get_or_404(id)

    # Se conserva el histórico de mantenimientos: el plan se
    # desactiva y deja de aparecer en la programación.
    mpi.activo = False

    db.session.commit()

    return jsonify({
        "message": "Plan de mantenimiento eliminado correctamente"
    }), 200