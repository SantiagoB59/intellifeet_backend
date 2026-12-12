import re
import threading
import time
from collections import defaultdict, deque
from threading import Thread

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required

from extensions import db
from models import SolicitudDemo
from services.solicitud_demo_service import (
    enviar_confirmacion,
    enviar_correo_solicitud,
)


solicitudes_demo_bp = Blueprint(
    'solicitudes_demo',
    __name__
)


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

ESTADOS = {"nuevo", "contactado", "descartado", "cliente"}

# Límite simple en memoria: máximo 5 envíos cada 10 minutos por IP.
_envios_por_ip = defaultdict(deque)
_lock = threading.Lock()


def _permitido(ip: str) -> bool:
    ahora = time.time()

    with _lock:
        cola = _envios_por_ip[ip]

        while cola and ahora - cola[0] > 600:
            cola.popleft()

        if len(cola) >= 5:
            return False

        # Evita dobles clics o envíos repetidos inmediatos.
        if cola and ahora - cola[-1] < 10:
            return False

        cola.append(ahora)

        # Limpieza básica para no crecer indefinidamente.
        if len(_envios_por_ip) > 2000:
            for clave in list(_envios_por_ip.keys())[:1000]:
                if not _envios_por_ip[clave]:
                    del _envios_por_ip[clave]

        return True


def _campo(data, nombre: str, max_len: int = 255) -> str:
    valor = data.get(nombre)
    if valor is None:
        return ''
    return str(valor).strip()[:max_len]


def _entero(valor):
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None


def _ip_cliente() -> str:
    reenviada = request.headers.get('X-Forwarded-For', '')
    if reenviada:
        # nginx agrega la IP real al final de la cadena.
        return reenviada.split(',')[-1].strip()
    return request.remote_addr or 'desconocida'


def _enviar_correos_en_segundo_plano(solicitud: SolicitudDemo):
    """El lead ya está guardado; el correo no debe bloquear la respuesta."""
    app = current_app._get_current_object()

    def tarea():
        with app.app_context():
            try:
                enviar_correo_solicitud(solicitud)
            except Exception:
                app.logger.exception(
                    "No se pudo enviar el correo de la solicitud %s. "
                    "El lead quedó guardado y visible en el panel.",
                    solicitud.id
                )
                app.logger.info(
                    "Datos del lead %s: %s",
                    solicitud.id,
                    solicitud.to_dict()
                )

            try:
                enviar_confirmacion(solicitud)
            except Exception:
                app.logger.exception(
                    "No se pudo enviar la confirmación de la solicitud %s",
                    solicitud.id
                )

    Thread(target=tarea, daemon=True).start()


@solicitudes_demo_bp.route(
    '/api/public/solicitud-demo',
    methods=['POST'],
    strict_slashes=False
)
def crear_solicitud_demo():
    data = request.get_json(silent=True) or request.form

    # Honeypot: los bots suelen rellenar campos ocultos.
    if _campo(data, 'sitio_web'):
        return jsonify({"success": True}), 200

    nombre = _campo(data, 'nombre', 150)
    empresa = _campo(data, 'empresa', 150)
    email = _campo(data, 'email', 150).lower()
    telefono = _campo(data, 'telefono', 50)
    tipo_operacion = _campo(data, 'tipoOperacion', 100)
    mensaje = _campo(data, 'mensaje', 4000)
    cantidad = _entero(data.get('cantidad'))

    faltantes = [
        etiqueta for etiqueta, valor in (
            ("nombre", nombre),
            ("empresa", empresa),
            ("correo", email),
            ("teléfono", telefono),
        ) if not valor
    ]

    if faltantes:
        return jsonify({
            "error": "Faltan datos obligatorios: " + ", ".join(faltantes)
        }), 400

    if not EMAIL_RE.match(email):
        return jsonify({
            "error": "El correo electrónico no es válido."
        }), 400

    if cantidad is not None and (cantidad < 0 or cantidad > 100000):
        cantidad = None

    # Solo se cuenta como envío cuando la solicitud es válida.
    ip = _ip_cliente()

    if not _permitido(ip):
        return jsonify({
            "error": "Recibimos varias solicitudes seguidas. "
                     "Espera unos minutos o escríbenos por WhatsApp."
        }), 429

    solicitud = SolicitudDemo(
        nombre=nombre,
        empresa=empresa,
        email=email,
        telefono=telefono,
        cantidad_vehiculos=cantidad,
        tipo_operacion=tipo_operacion or None,
        mensaje=mensaje or None,
        estado='nuevo',
        origen=_campo(data, 'origen', 100) or 'landing',
        ip=ip,
        user_agent=_campo(request.headers, 'User-Agent', 255) or None,
    )

    try:
        db.session.add(solicitud)
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "No se pudo guardar la solicitud de demo"
        )
        return jsonify({
            "error": "No pudimos registrar la solicitud. "
                     "Intenta de nuevo o escríbenos por WhatsApp."
        }), 500

    # El lead ya quedó guardado: si el correo falla, no se pierde.
    try:
        db.session.refresh(solicitud)
        db.session.expunge(solicitud)
    except Exception:
        pass

    _enviar_correos_en_segundo_plano(solicitud)

    return jsonify({
        "success": True,
        "message": "Solicitud recibida. Te contactaremos muy pronto.",
        "id": solicitud.id,
    }), 201


@solicitudes_demo_bp.route(
    '/api/solicitudes-demo',
    methods=['GET'],
    strict_slashes=False
)
@jwt_required()
def listar_solicitudes_demo():
    estado = request.args.get('estado')

    query = SolicitudDemo.query

    if estado:
        query = query.filter(SolicitudDemo.estado == estado)

    solicitudes = (
        query.order_by(SolicitudDemo.created_at.desc())
        .limit(300)
        .all()
    )

    return jsonify([s.to_dict() for s in solicitudes])


@solicitudes_demo_bp.route(
    '/api/solicitudes-demo/<int:solicitud_id>',
    methods=['PUT'],
    strict_slashes=False
)
@jwt_required()
def actualizar_solicitud_demo(solicitud_id):
    data = request.get_json(silent=True) or {}
    estado = str(data.get('estado', '')).strip().lower()

    if estado not in ESTADOS:
        return jsonify({
            "error": "Estado no válido. Usa: " + ", ".join(sorted(ESTADOS))
        }), 400

    solicitud = db.session.get(SolicitudDemo, solicitud_id)

    if not solicitud:
        return jsonify({"error": "Solicitud no encontrada"}), 404

    solicitud.estado = estado
    db.session.commit()

    return jsonify(solicitud.to_dict())
