# ==============================
# APP PRINCIPAL
# ==============================

from flask import Flask, jsonify, send_from_directory, request
from flask_cors import CORS
from flask_jwt_extended import verify_jwt_in_request
import os
import sys

# En Windows la consola puede usar cp1252 y los mensajes con
# emojis del scheduler/sockets rompen el arranque. Se fuerza UTF-8.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

from extensions import db, migrate, jwt
from config import Config

# Blueprints
from routes.auth import auth_bp
from routes.vehiculos import vehiculos_bp
from routes.maquinaria import maquinaria_bp
from routes.mantenimiento import mantenimientos_bp
from routes.mantenimiento_plan import mantenimiento_plan_bp
from routes.maquinaria_mantenimiento_plan import maquinaria_plan_bp
from routes.plan_items import plan_items_bp
from routes.sistemas import sistemas_bp
from routes.alertas import alertas_bp
from routes.viajes import viajes_bp
from routes.reportes import reportes_bp
from routes.importador import importador_bp
from extensions import mail
from routes.test_routes import test_bp
from routes.inspeccion_mensual import inspeccion_mensual_bp
from scheduler import iniciar_scheduler
# from routes.mantenimiento_importar import mantenimiento_importar_bp
from routes.inspecciones import inspecciones_bp
from routes.activo_operador import activo_operador_bp
from routes.usuarios import usuarios_bp
from routes.usuario_documento_routes import (usuario_documento_bp)
from routes.analitica import analitica_bp
from routes.control_diario import control_diario_bp
from routes.tanqueos import tanqueos_bp
from routes.consorcios import consorcios_bp
from routes.asociaciones_vehiculos import asociaciones_vehiculos_bp
from routes.auditoria import auditoria_bp
from routes.solicitudes_demo import solicitudes_demo_bp
from services.auditoria_service import (
    registrar_desde_request,
    asegurar_tabla_auditoria
)
# 🔥 sockets
from sockets.socket_handler import socketio, iniciar_worker


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # ==============================
    # EXTENSIONES
    # ==============================
    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)

    mail.init_app(app)
    # 🔥 SOCKETIO (después de crear app)
    socketio.init_app(app, cors_allowed_origins="*")

    # ==============================
    # CORS
    # ==============================
    
    # ==============================
    # CORS
    # ==============================
    CORS(
        app,
        resources={
            r"/*": {
                "origins": [
                    "http://localhost:4200",
                    "http://localhost:50698",
                    "http://127.0.0.1:50698",
                    "https://intellifleet.sbtechgroup.com",
                    "https://www.intellifleet.sbtechgroup.com"
                ]
            }
        },
        supports_credentials=True,
        allow_headers=["Content-Type", "Authorization", "X-Skip-Confirm"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    )

    # ==============================
    # SEGURIDAD: JWT EN TODA LA API
    # ==============================
    # Rutas que deben seguir siendo públicas.
    RUTAS_PUBLICAS = {
        "/api/auth/login",
        "/api/health",
    }

    @app.before_request
    def exigir_autenticacion():
        # Solo se protege la API. El frontend y /uploads siguen públicos.
        if not request.path.startswith("/api/"):
            return None

        # Los preflight de CORS no llevan token.
        if request.method == "OPTIONS":
            return None

        # Endpoints públicos de captación (formulario de demo).
        if request.path.startswith("/api/public/"):
            return None

        if request.path.rstrip("/") in RUTAS_PUBLICAS:
            return None

        # Responde 401 si falta el token o está vencido/inválido.
        verify_jwt_in_request()
        return None

    # ==============================
    # CARPETAS
    # ==============================
    os.makedirs('uploads/vehiculos', exist_ok=True)
    os.makedirs('uploads/inspecciones', exist_ok=True)
    os.makedirs('uploads/controles_diarios',exist_ok=True)
    os.makedirs('uploads/tanqueos', exist_ok=True)
    os.makedirs('uploads/consorcios', exist_ok=True)

    # ==============================
    # BLUEPRINTS
    # ==============================
    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(vehiculos_bp, url_prefix='/api/vehiculos')
    app.register_blueprint(maquinaria_bp, url_prefix='/api/maquinaria')
    app.register_blueprint(mantenimientos_bp, url_prefix='/api/mantenimientos')
    app.register_blueprint(mantenimiento_plan_bp, url_prefix='/api')
    app.register_blueprint(maquinaria_plan_bp, url_prefix='/api')
    app.register_blueprint(plan_items_bp, url_prefix='/api')
    app.register_blueprint(sistemas_bp, url_prefix='/api')
    app.register_blueprint(alertas_bp, url_prefix='/api/alertas')
    app.register_blueprint(viajes_bp, url_prefix="/api/viajes")
    app.register_blueprint(reportes_bp, url_prefix="/api/reportes")
    app.register_blueprint(importador_bp, url_prefix="/api/importador")
    app.register_blueprint(test_bp, url_prefix='/api/test')
    # app.register_blueprint(mantenimiento_importar_bp, url_prefix='/api/mantenimiento_importar')
    app.register_blueprint(inspeccion_mensual_bp, url_prefix='/api/inspeccion_mensual')
    app.register_blueprint(inspecciones_bp, url_prefix="/api/inspecciones")
    app.register_blueprint(activo_operador_bp, url_prefix="/api/activo-operador")
    app.register_blueprint(usuarios_bp, url_prefix="/api/usuarios")
    app.register_blueprint(usuario_documento_bp)
    app.register_blueprint(analitica_bp)
    app.register_blueprint(control_diario_bp, url_prefix="/api/control-diario")
    app.register_blueprint(tanqueos_bp, url_prefix="/api/tanqueos")
    app.register_blueprint(consorcios_bp, url_prefix="/api/consorcios")
    app.register_blueprint(
        asociaciones_vehiculos_bp,
        url_prefix="/api/asociaciones-vehiculos"
    )
    app.register_blueprint(auditoria_bp, url_prefix="/api/auditoria")
    app.register_blueprint(solicitudes_demo_bp)

    # ==============================
    # ARRANQUE AUTOMÁTICO DE BASE DE DATOS
    # Crea tablas/columnas faltantes y siembra los catálogos base.
    # ==============================
    try:
        from services.bootstrap import asegurar_base_datos

        with app.app_context():
            asegurar_base_datos(app)
    except Exception as e:
        print(f"No se pudo preparar la base de datos: {e}")

    # ==============================
    # ESQUEMA DE CONSORCIOS / AUDITORÍA
    # ==============================
    try:
        from services.esquema_consorcio import asegurar_esquema_consorcio

        with app.app_context():
            asegurar_esquema_consorcio()
    except Exception as e:
        print(f"No se pudo verificar el esquema de consorcios: {e}")

    try:
        with app.app_context():
            asegurar_tabla_auditoria()
    except Exception as e:
        print(f"No se pudo verificar la tabla de auditoría: {e}")

    try:
        from services.solicitud_demo_service import (
            asegurar_tabla_solicitudes_demo
        )

        with app.app_context():
            asegurar_tabla_solicitudes_demo()
    except Exception as e:
        print(f"No se pudo verificar la tabla de solicitudes de demo: {e}")

    @app.after_request
    def auditar_movimiento(response):
        try:
            registrar_desde_request(response)
        except Exception:
            pass

        return response

    @app.after_request
    def cabeceras_seguridad(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(self), geolocation=(self), microphone=()"
        )
        return response

    # ==============================
    # SERVIR IMÁGENES
    # ==============================
    @app.route('/uploads/<path:filename>')
    def uploaded_file(filename):
        return send_from_directory('uploads', filename)

    # ==============================
    # RUTA BASE
    # ==============================
    @app.route('/')
    def index():
        return jsonify({
            "message": "🚛 API Intellifeet funcionando",
            "status": "ok"
        })

    # ==============================
    # MONITOREO / UPTIME
    # ==============================
    @app.route('/api/health')
    def health():
        return jsonify({
            "status": "ok",
            "service": "intellifeet-api"
        })

    # ==============================
    # ERRORES
    # ==============================
    @app.errorhandler(404)
    def not_found(error):
        return jsonify({"error": "Ruta no encontrada"}), 404

    @app.errorhandler(500)
    def server_error(error):
        return jsonify({"error": "Error interno del servidor"}), 500

    # 🔥 CORRECCIÓN AQUÍ (ANTES: iniciar_worker())
    iniciar_worker(app)
    iniciar_scheduler(app)
    return app


# ==============================
# RUN (🔥 CAMBIO CLAVE AQUÍ)
# ==============================
if __name__ == '__main__':
    app = create_app()

    # ❌ NO usar app.run()
    # app.run(debug=True)

    # ✅ USAR SOCKETIO
    socketio.run(app, host="0.0.0.0", port=5000, debug=False)


# instalar para producción: pip install eventlet
# pip install eventlet