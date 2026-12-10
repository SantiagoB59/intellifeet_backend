import json
import re
from datetime import datetime
from flask import request, has_request_context
from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity, get_jwt
from extensions import db
from models import AuditoriaMovimiento, Usuario


SENSITIVE_KEYS = {'password', 'password_hash', 'token', 'refresh_token', 'authorization', 'secret'}


def _safe_json(value):
    if value is None:
        return None
    try:
        def default(o):
            if hasattr(o, 'isoformat'):
                return o.isoformat()
            return str(o)
        text = json.dumps(value, ensure_ascii=False, default=default)
        if len(text) > 10000:
            return text[:10000] + '... [truncado]'
        return text
    except Exception:
        try:
            text = str(value)
            return text[:10000]
        except Exception:
            return None


def _sanitize(data):
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            if str(k).lower() in SENSITIVE_KEYS:
                out[k] = '***'
            else:
                out[k] = _sanitize(v)
        return out
    if isinstance(data, list):
        return [_sanitize(x) for x in data]
    return data


def _obtener_usuario_actual_safe():
    try:
        verify_jwt_in_request(optional=True)
        identity = get_jwt_identity()
        if identity is None:
            return None
        claims = get_jwt() or {}
        usuario_id = None
        try:
            usuario_id = int(identity)
        except Exception:
            if isinstance(identity, dict):
                usuario_id = identity.get('id')
        usuario = Usuario.query.get(usuario_id) if usuario_id else None
        return {
            'id': usuario_id,
            'nombre': (usuario.nombre if usuario else None) or claims.get('nombre'),
            'username': (usuario.username if usuario else None) or claims.get('username') or claims.get('sub'),
            'rol': (usuario.rol.nombre if usuario and usuario.rol else None) or claims.get('rol'),
        }
    except Exception:
        return None


def inferir_accion(metodo):
    m = (metodo or '').upper()
    if m == 'POST':
        return 'CREAR'
    if m in ('PUT', 'PATCH'):
        return 'ACTUALIZAR'
    if m == 'DELETE':
        return 'ELIMINAR'
    return m or 'MOVIMIENTO'


def inferir_modulo(path):
    path = (path or '').strip('/')
    parts = path.split('/')
    # /api/<modulo>/...
    if len(parts) >= 2 and parts[0] == 'api':
        return parts[1]
    return parts[0] if parts else None


MODULOS_LEGIBLES = {
    'auth': 'Sesión',
    'vehiculos': 'Vehículos',
    'maquinaria': 'Maquinaria',
    'tanqueos': 'Tanqueos',
    'consorcios': 'Consorcios',
    'asociaciones-vehiculos': 'Asociaciones de vehículos',
    'inspecciones': 'Preoperacionales',
    'mantenimientos': 'Mantenimientos',
    'mantenimiento_plan': 'Planes de mantenimiento',
    'usuarios': 'Usuarios',
    'activo-operador': 'Asignación de activos',
    'control-diario': 'Control diario',
    'viajes': 'Viajes',
    'alertas': 'Alertas',
    'reportes': 'Reportes',
    'plan-items': 'Catálogo de mantenimientos',
    'auditoria': 'Auditoría',
}

RUTAS_EXCLUIDAS = (
    '/api/auditoria',
    '/uploads/',
    '/static/',
    '/api/test',
)

ACCIONES_GET_DESCARGABLES = (
    '/pdf',
    '/excel',
    '/export',
    '/download',
    '/descargar',
    '/formato',
)


def _debe_auditar():
    """Define qué peticiones se registran en auditoría."""

    if not has_request_context():
        return False

    metodo = (request.method or '').upper()
    ruta = request.path or ''

    if metodo == 'OPTIONS':
        return False

    if not ruta.startswith('/api/'):
        return False

    if any(ruta.startswith(prefijo) for prefijo in RUTAS_EXCLUIDAS):
        return False

    # El panel de alertas flotantes consulta cada pocos segundos.
    if metodo == 'GET' and ruta.startswith('/api/alertas'):
        return False

    if metodo in ('POST', 'PUT', 'PATCH', 'DELETE'):
        return True

    if metodo == 'GET':
        ruta_lower = ruta.lower()
        return any(
            token in ruta_lower
            for token in ACCIONES_GET_DESCARGABLES
        )

    return False


def _payload_request():
    """Obtiene los datos enviados, sin archivos binarios."""

    datos = None

    try:
        if request.is_json:
            datos = request.get_json(silent=True)
        elif request.form:
            datos = request.form.to_dict(flat=True)
        elif request.args:
            datos = request.args.to_dict(flat=True)
    except Exception:
        datos = None

    try:
        archivos = [
            archivo.filename
            for archivo in request.files.values()
            if getattr(archivo, 'filename', None)
        ]

        if archivos:
            datos = dict(datos or {})
            datos['_archivos'] = archivos
    except Exception:
        pass

    return datos


def _datos_entidad(ruta):
    """Infiere módulo y entidad desde la URL."""

    partes = [p for p in (ruta or '').split('/') if p]

    if partes and partes[0] == 'api':
        partes = partes[1:]

    if not partes:
        return None, None, None

    modulo = partes[0]
    resto = partes[1:]
    entidad_id = None

    palabras_no_id = {
        'activas', 'estadisticas', 'metricas', 'mis-tanqueos',
        'mis-activos', 'mi-plantilla', 'alertas', 'export',
        'excel', 'pdf', 'reportes', 'login', 'register',
        'validar', 'rechazar', 'completar', 'resolver',
        'iniciar', 'finalizar', 'sincronizar', 'historial',
    }

    if resto:
        candidato = resto[0]

        if candidato.lower() not in palabras_no_id:
            if re.match(r'^[A-Za-z0-9_-]{1,80}$', candidato):
                entidad_id = candidato

    return modulo, modulo, entidad_id


def _usuario_para_request(ruta):
    """Para login/registro, intenta obtener el usuario del cuerpo."""

    if ruta not in ('/api/auth/login', '/api/auth/register'):
        return None

    payload = _payload_request() or {}
    username = (
        payload.get('username')
        or payload.get('usuario')
        or payload.get('correo')
        or payload.get('email')
    )

    if not username:
        return None

    usuario = Usuario.query.filter_by(username=username).first()

    if usuario:
        return {
            'id': usuario.id,
            'nombre': usuario.nombre,
            'username': usuario.username,
            'rol': usuario.rol.nombre if usuario.rol else None,
        }

    return {
        'id': None,
        'nombre': username,
        'username': username,
        'rol': None,
    }


def registrar_desde_request(response):
    """Registra automáticamente las acciones HTTP."""

    if not _debe_auditar():
        return None

    try:
        ruta = request.path or ''
        metodo = (request.method or '').upper()
        modulo, entidad, entidad_id = _datos_entidad(ruta)

        ruta_lower = ruta.lower()

        es_descarga = (
            metodo == 'GET'
            or 'reporte' in ruta_lower
            or any(
                token in ruta_lower
                for token in ACCIONES_GET_DESCARGABLES
            )
        )

        if ruta == '/api/auth/login':
            accion = 'LOGIN'
        elif ruta == '/api/auth/register':
            accion = 'REGISTRO'
        elif es_descarga:
            accion = 'DESCARGAR'
        else:
            accion = inferir_accion(metodo)

        nombre_modulo = MODULOS_LEGIBLES.get(modulo, modulo or 'Sistema')

        descripcion = f"{accion} en {nombre_modulo}"

        if entidad_id:
            descripcion += f" #{entidad_id}"

        if response is not None and response.status_code >= 400:
            descripcion += f" (fallido HTTP {response.status_code})"

        datos = _payload_request()

        return registrar_movimiento(
            accion=accion,
            modulo=modulo,
            entidad=entidad,
            entidad_id=entidad_id,
            descripcion=descripcion,
            datos_despues=datos,
            usuario=_usuario_para_request(ruta),
            status_code=(
                response.status_code
                if response is not None
                else None
            ),
        )
    except Exception:
        return None


def asegurar_tabla_auditoria():
    """Crea la tabla de auditoría si no existe."""

    try:
        AuditoriaMovimiento.__table__.create(
            bind=db.engine,
            checkfirst=True
        )
        return True
    except Exception:
        return False


def registrar_movimiento(
    accion,
    modulo=None,
    entidad=None,
    entidad_id=None,
    descripcion=None,
    datos_antes=None,
    datos_despues=None,
    usuario=None,
    status_code=None,
):
    """
    Registra un movimiento en auditoría. Nunca debe romper el flujo principal.
    """
    try:
        if has_request_context():
            req_user = _obtener_usuario_actual_safe() or {}
            ip = request.headers.get('X-Forwarded-For', request.remote_addr)
            endpoint = request.endpoint
            metodo = request.method
            ruta = request.path
        else:
            req_user = {}
            ip = None
            endpoint = None
            metodo = None
            ruta = None

        u = usuario or req_user
        mov = AuditoriaMovimiento(
            fecha=datetime.utcnow(),
            usuario_id=u.get('id') if isinstance(u, dict) else None,
            usuario_nombre=u.get('nombre') if isinstance(u, dict) else None,
            usuario_username=u.get('username') if isinstance(u, dict) else None,
            rol=u.get('rol') if isinstance(u, dict) else None,
            accion=(accion or 'MOVIMIENTO')[:30],
            modulo=(modulo or (inferir_modulo(ruta) if ruta else None)),
            entidad=entidad[:80] if entidad else None,
            entidad_id=str(entidad_id)[:80] if entidad_id is not None else None,
            descripcion=descripcion,
            datos_antes=_safe_json(_sanitize(datos_antes)),
            datos_despues=_safe_json(_sanitize(datos_despues)),
            ip=ip[:64] if ip else None,
            endpoint=endpoint[:255] if endpoint else None,
            metodo=metodo[:10] if metodo else None,
            ruta=ruta[:255] if ruta else None,
            status_code=status_code,
        )
        db.session.add(mov)
        db.session.commit()
        return mov
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
        return None
