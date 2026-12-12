from flask import Blueprint, request, jsonify
from models import (
    db,
    Vehiculo,
    VehiculoPlanItem,
    PlanItem,
    Mantenimiento,
    codigo_tipo_mantenimiento
)

from datetime import date

from utils.auth import proteger_blueprint_por_roles

mantenimiento_plan_bp = Blueprint(
    'mantenimiento_plan',
    __name__
)

proteger_blueprint_por_roles(
    mantenimiento_plan_bp,
    ("admin", "administrador", "supervisor", "mecanico"),
    "Los operadores no pueden administrar planes de mantenimiento."
)

# =========================================
# 📌 1. CREAR PLAN VEHÍCULO
# =========================================
@mantenimiento_plan_bp.route(
    '/vehiculos/<int:vehiculo_id>/plan',
    methods=['POST']
)
def crear_plan_vehiculo(vehiculo_id):

    data = request.get_json()

    vehiculo = Vehiculo.query.get_or_404(
        vehiculo_id
    )
    
    # =====================================
# 🔥 INICIALIZAR CONTROL GPS
# =====================================

    if vehiculo.km_base_control is None:
        vehiculo.km_base_control = vehiculo.km_actual or 0

    if vehiculo.km_gps_inicial is None:
        vehiculo.km_gps_inicial = vehiculo.km_gps or 0

    plan_item_id = data.get('plan_item_id')

    if not plan_item_id:
        return jsonify({
            "error": "plan_item_id requerido"
        }), 400

    plan_item = PlanItem.query.get_or_404(
        plan_item_id
    )

    # =====================================
    # CORRECTIVO: SIN PROGRAMACIÓN
    # =====================================

    es_correctivo = (
        codigo_tipo_mantenimiento(
            plan_item.tipo_mantenimiento
        ) == 'CR'
    )

    if es_correctivo:
        try:
            ultimo_km = int(float(
                data.get('kilometraje_realizado')
                or vehiculo.km_actual
                or 0
            ))
        except (TypeError, ValueError):
            ultimo_km = vehiculo.km_actual or 0

        try:
            ultima_fecha = date.fromisoformat(
                str(data.get('fecha_realizado'))[:10]
            )
        except (TypeError, ValueError):
            ultima_fecha = date.today()
    else:
        ultimo_km = vehiculo.km_actual or 0
        ultima_fecha = date.today()

    vpi = VehiculoPlanItem(

        vehiculo_id=vehiculo.id,

        plan_item_id=plan_item.id,

        tipo_control=(
            data.get('tipo_control')
            or plan_item.tipo_control
        ),

        frecuencia_valor=(
            None if es_correctivo
            else (
                data.get('frecuencia_valor')
                or plan_item.frecuencia_valor
            )
        ),

        alerta_valor=(
            None if es_correctivo
            else (
                data.get('alerta_valor')
                or plan_item.alerta_valor
            )
        ),

        ultimo_km=ultimo_km,
        ultima_fecha=ultima_fecha,

        activo=True
    )

    db.session.add(vpi)
    db.session.commit()

    return jsonify(
        vpi.to_dict()
    ), 201


# =========================================
# 📌 2. OBTENER PLAN VEHÍCULO
# =========================================
@mantenimiento_plan_bp.route(
    '/vehiculos/<int:vehiculo_id>/plan',
    methods=['GET']
)
def get_plan_vehiculo(vehiculo_id):

    Vehiculo.query.get_or_404(
        vehiculo_id
    )

    items = VehiculoPlanItem.query.filter_by(
        vehiculo_id=vehiculo_id,
        activo=True
    ).all()

    return jsonify([
        i.to_dict()
        for i in items
    ])


# =========================================
# 📌 3. ALERTAS
# =========================================
@mantenimiento_plan_bp.route(
    '/mantenimientos/alertas',
    methods=['GET']
)
def alertas():

    items = VehiculoPlanItem.query.filter_by(
        activo=True
    ).all()

    alertas = []

    for item in items:

        estado = item.calcular_estado()

        if estado in ['PENDIENTE', 'VENCIDO']:

            data = item.to_dict()

            alertas.append({

                "vehiculo_id": item.vehiculo_id,

                "placa": (
                    item.vehiculo.placa
                    if item.vehiculo else None
                ),

                "estado": estado,

                "tipo_control": item.tipo_control,

                "restante": data.get(
                    'restante'
                ),

                "programado": data.get(
                    'programado'
                ),

                "plan_item": data.get(
                    'plan_item'
                )
            })

    return jsonify(alertas)


# =========================================
# 📌 4. COMPLETAR MANTENIMIENTO
# =========================================
@mantenimiento_plan_bp.route(
    '/plan/<int:id>/completar',
    methods=['PUT']
)
def completar(id):

    vpi = VehiculoPlanItem.query.get_or_404(
        id
    )

    vehiculo = Vehiculo.query.get(
        vpi.vehiculo_id
    )

    km_actual = (
        vehiculo.km_actual or 0
    )

    mantenimiento = Mantenimiento(

        vehiculo_id=vpi.vehiculo_id,

        plan_item_id=vpi.plan_item_id,

        vehiculo_plan_item_id=vpi.id,

        fecha=date.today(),

        km=km_actual,

        tipo=codigo_tipo_mantenimiento(
            vpi.plan_item.tipo_mantenimiento
            if vpi.plan_item else None
        )
    )

    db.session.add(
        mantenimiento
    )

    # =====================================
    # CORRECTIVO: NO REINICIA CICLO
    # =====================================

    es_correctivo = (
        (vpi.plan_item and vpi.plan_item.tipo_mantenimiento == 'CORRECTIVO')
        or codigo_tipo_mantenimiento(
            vpi.plan_item.tipo_mantenimiento if vpi.plan_item else None
        ) == 'CR'
    )

    # =====================================
    # 🔥 REINICIAR CICLO
    # =====================================

    if not es_correctivo:

        if vpi.tipo_control == 'KM':
            vpi.ultimo_km = km_actual

        if vpi.tipo_control == 'DIAS':
            vpi.ultima_fecha = date.today()

    # CORRECTIVO: no vuelve a pedirse
    if es_correctivo:
        vpi.activo = False

    db.session.commit()

    return jsonify({
        "msg": "Mantenimiento registrado correctamente"
    })


# =========================================
# 📌 5. PLAN ITEMS CATÁLOGO
# =========================================
@mantenimiento_plan_bp.route(
    '/plan-items',
    methods=['GET']
)
def get_plan_items():

    items = PlanItem.query.filter_by(
        activo=True
    ).all()

    return jsonify([
        i.to_dict()
        for i in items
    ])


# =========================================
# 📌 6. EDITAR PLAN VEHÍCULO
# =========================================
@mantenimiento_plan_bp.route(
    '/plan/<int:id>',
    methods=['PUT']
)
def actualizar_plan(id):

    vpi = VehiculoPlanItem.query.get_or_404(id)

    data = request.get_json(silent=True) or {}

    es_correctivo = (
        vpi.plan_item
        and codigo_tipo_mantenimiento(
            vpi.plan_item.tipo_mantenimiento
        ) == 'CR'
    )

    if not es_correctivo:

        tipo_control = data.get(
            'tipo_control',
            vpi.tipo_control
        )

        if tipo_control not in ('KM', 'DIAS'):
            return jsonify({
                "error": "tipo_control inválido"
            }), 400

        try:
            frecuencia_valor = int(
                data.get(
                    'frecuencia_valor',
                    vpi.frecuencia_valor or 0
                ) or 0
            )

            alerta_valor = int(
                data.get(
                    'alerta_valor',
                    vpi.alerta_valor or 0
                ) or 0
            )

        except (TypeError, ValueError):
            return jsonify({
                "error": "Los valores de frecuencia y alerta deben ser numéricos"
            }), 400

        if frecuencia_valor <= 0:
            return jsonify({
                "error": "La frecuencia debe ser mayor a cero"
            }), 400

        if alerta_valor < 0:
            return jsonify({
                "error": "La alerta no puede ser negativa"
            }), 400

        vpi.tipo_control = tipo_control
        vpi.frecuencia_valor = frecuencia_valor
        vpi.alerta_valor = alerta_valor

    else:
        if 'tipo_control' in data:
            vpi.tipo_control = data.get('tipo_control') or 'KM'

        if 'frecuencia_valor' in data:
            vpi.frecuencia_valor = data.get('frecuencia_valor')

        if 'alerta_valor' in data:
            vpi.alerta_valor = data.get('alerta_valor')

        if (
            'kilometraje_realizado' in data
            or 'ultimo_km' in data
        ):
            valor = data.get(
                'kilometraje_realizado',
                data.get('ultimo_km')
            )

            try:
                vpi.ultimo_km = int(float(valor))
            except (TypeError, ValueError):
                pass

        if data.get('fecha_realizado'):
            try:
                vpi.ultima_fecha = date.fromisoformat(
                    str(data.get('fecha_realizado'))[:10]
                )
            except (TypeError, ValueError):
                pass

    db.session.commit()

    return jsonify(vpi.to_dict()), 200


# =========================================
# 📌 7. ELIMINAR PLAN VEHÍCULO
# =========================================
@mantenimiento_plan_bp.route(
    '/plan/<int:id>',
    methods=['DELETE']
)
def eliminar_plan(id):

    vpi = VehiculoPlanItem.query.get_or_404(id)

    # Se conserva el histórico de mantenimientos: el plan se
    # desactiva y deja de aparecer en la programación.
    vpi.activo = False

    db.session.commit()

    return jsonify({
        "message": "Plan de mantenimiento eliminado correctamente"
    }), 200