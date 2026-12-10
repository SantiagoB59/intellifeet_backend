from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required
from models import AuditoriaMovimiento
from sqlalchemy import desc

auditoria_bp = Blueprint('auditoria', __name__)


@auditoria_bp.route('', methods=['GET'])
@jwt_required()
def listar_movimientos():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 50, type=int)
    per_page = min(max(per_page, 1), 200)

    q = AuditoriaMovimiento.query

    usuario_id = request.args.get('usuario_id', type=int)
    modulo = request.args.get('modulo')
    accion = request.args.get('accion')
    entidad = request.args.get('entidad')
    fecha_desde = request.args.get('fecha_desde')
    fecha_hasta = request.args.get('fecha_hasta')
    texto = request.args.get('q')

    if usuario_id:
        q = q.filter(AuditoriaMovimiento.usuario_id == usuario_id)
    if modulo:
        q = q.filter(AuditoriaMovimiento.modulo == modulo)
    if accion:
        q = q.filter(AuditoriaMovimiento.accion == accion.upper())
    if entidad:
        q = q.filter(AuditoriaMovimiento.entidad == entidad)
    if fecha_desde:
        q = q.filter(AuditoriaMovimiento.fecha >= fecha_desde)
    if fecha_hasta:
        q = q.filter(AuditoriaMovimiento.fecha <= fecha_hasta + ' 23:59:59')
    if texto:
        like = f"%{texto}%"
        q = q.filter(
            (AuditoriaMovimiento.descripcion.ilike(like)) |
            (AuditoriaMovimiento.usuario_nombre.ilike(like)) |
            (AuditoriaMovimiento.usuario_username.ilike(like)) |
            (AuditoriaMovimiento.entidad.ilike(like)) |
            (AuditoriaMovimiento.ruta.ilike(like))
        )

    pagination = q.order_by(desc(AuditoriaMovimiento.fecha), desc(AuditoriaMovimiento.id)).paginate(
        page=page, per_page=per_page, error_out=False
    )

    return jsonify({
        'items': [m.to_dict() for m in pagination.items],
        'total': pagination.total,
        'page': pagination.page,
        'pages': pagination.pages,
        'per_page': per_page,
    })
