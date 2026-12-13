# ============================================================
# ARRANQUE AUTOMATICO DE LA BASE DE DATOS
# ============================================================
# Este modulo deja la base de datos lista cuando se ejecuta:
#
#     python app.py
#
# Es idempotente: se puede ejecutar todas las veces que sea
# necesario sin duplicar informacion ni borrar datos existentes.
#
# Acciones:
#   1. Crea la base de datos si no existe.
#   2. Crea las tablas que falten segun los modelos.
#   3. Agrega columnas funcionales que falten en instalaciones
#      creadas con versiones anteriores.
#   4. Siembra los catalogos base (roles, tipos, plantillas
#      preoperacionales, planes de mantenimiento, etc.) usando
#      como referencia la informacion funcional de AS BUILT.
#   5. Garantiza un usuario administrador inicial si la base
#      esta completamente vacia.
# ============================================================

from __future__ import annotations

import json
import os
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url

from extensions import db


# ============================================================
# ESQUEMA COMPLEMENTARIO
# ============================================================

COLUMNAS_COMPLEMENTARIAS = {
    "mantenimientos": [
        ("anulado", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("anulado_at", "DATETIME NULL"),
        ("anulado_por", "INT(11) NULL"),
        ("motivo_anulacion", "TEXT NULL"),
        ("programado_id", "INT(11) NULL"),
        ("tipo_activo", "VARCHAR(50) NULL"),
    ],
    "maquinaria_mantenimientos": [
        ("anulado", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("anulado_at", "DATETIME NULL"),
        ("anulado_por", "INT(11) NULL"),
        ("motivo_anulacion", "TEXT NULL"),
    ],
    "maquinaria_horas": [
        ("anulado", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("anulado_at", "DATETIME NULL"),
        ("anulado_por", "INT(11) NULL"),
        ("aplicada", "TINYINT(1) NOT NULL DEFAULT 1"),
        ("corregido", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("corregido_at", "DATETIME NULL"),
        ("corregido_por", "INT(11) NULL"),
        ("estado", "VARCHAR(20) NOT NULL DEFAULT 'VALIDO'"),
        ("inspeccion_id", "INT(11) NULL"),
        ("lectura_anterior", "DECIMAL(12,2) NULL"),
        ("motivo_anomalia", "TEXT NULL"),
        ("motivo_anulacion", "TEXT NULL"),
        ("motivo_correccion", "TEXT NULL"),
        ("usuario_id", "INT(11) NULL"),
    ],
    # Columnas que existen en AS BUILT y que no estaban declaradas
    # en los modelos de IntelliFeet.
    "anomalias": [
        ("vehiculo_id", "INT(11) NULL"),
        ("maquinaria_id", "INT(11) NULL"),
        ("latitud", "DECIMAL(10,7) NULL"),
        ("longitud", "DECIMAL(10,7) NULL"),
    ],
    "documentos_tipo": [
        ("tipo_vehiculo_id", "INT(11) NULL"),
        ("requiere_numero", "TINYINT(1) DEFAULT 1"),
    ],
    "maquinaria": [
        ("codigo_interno", "VARCHAR(20) NULL"),
        ("clase", "VARCHAR(50) NULL"),
        ("numero_registro", "VARCHAR(100) NULL"),
        ("numero_tarjeta", "VARCHAR(100) NULL"),
        ("horas_actual", "INT(11) DEFAULT 0"),
        ("descripcion", "TEXT NULL"),
        ("updated_at", "TIMESTAMP NULL DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP"),
    ],
    "plan_items": [
        ("categoria_activo", "VARCHAR(50) NULL"),
    ],
    "tipos_vehiculo": [
        ("descripcion", "VARCHAR(255) NULL"),
        ("activo", "TINYINT(1) DEFAULT 1"),
        ("created_at", "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"),
    ],
    "tipos_maquinaria": [
        ("activo", "TINYINT(1) NOT NULL DEFAULT 1"),
    ],
    "vehiculo_plan_item": [
        ("frecuencia_horas", "INT(11) NULL"),
        ("ultima_horas", "INT(11) DEFAULT 0"),
        ("alerta_horas", "INT(11) DEFAULT 20"),
    ],
    "vehiculo_tracking": [
        ("direccion_texto", "VARCHAR(255) NULL"),
        ("codigo_evento", "VARCHAR(50) NULL"),
        ("fecha_recepcion", "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"),
    ],
    "vehiculo_ubicacion_actual": [
        ("codigo_evento", "VARCHAR(50) NULL"),
    ],
    "vehiculos": [
        ("tipo_operacion", "ENUM('CABEZOTE','REMOLQUE','MAQUINARIA') DEFAULT 'CABEZOTE'"),
        ("tiene_gps", "TINYINT(1) DEFAULT 0"),
        ("componente_padre_id", "INT(11) NULL"),
        ("km_offset_gps", "INT(11) DEFAULT 0"),
    ],
    "viajes": [
        ("codigo", "VARCHAR(50) NULL"),
        ("fecha_salida", "DATETIME NULL"),
        ("fecha_llegada_estimada", "DATETIME NULL"),
        ("fecha_llegada_real", "DATETIME NULL"),
    ],
}


TABLA_VERIFICACIONES_KM = """
CREATE TABLE IF NOT EXISTS `verificaciones_km` (
  `id` INT(11) NOT NULL AUTO_INCREMENT,
  `vehiculo_id` INT(11) NOT NULL,
  `usuario_id` INT(11) DEFAULT NULL,
  `inspeccion_id` INT(11) DEFAULT NULL,
  `origen` VARCHAR(20) NOT NULL DEFAULT 'VERIFICACION',
  `km_anterior` INT(11) DEFAULT NULL,
  `km_nuevo` INT(11) NOT NULL,
  `km_gps_anterior` DOUBLE DEFAULT NULL,
  `km_gps_inicial_anterior` DOUBLE DEFAULT NULL,
  `km_base_control_anterior` INT(11) DEFAULT NULL,
  `requiere_verificacion_anterior` TINYINT(1) NOT NULL DEFAULT 0,
  `fecha_ultima_verificacion_anterior` DATE DEFAULT NULL,
  `fecha_proxima_verificacion_anterior` DATE DEFAULT NULL,
  `estado` VARCHAR(20) NOT NULL DEFAULT 'VALIDO',
  `motivo_anomalia` TEXT,
  `aplicada` TINYINT(1) NOT NULL DEFAULT 1,
  `fecha_lectura` DATETIME DEFAULT NULL,
  `anulado` TINYINT(1) NOT NULL DEFAULT 0,
  `anulado_at` DATETIME DEFAULT NULL,
  `anulado_por` INT(11) DEFAULT NULL,
  `motivo_anulacion` TEXT,
  `corregido` TINYINT(1) NOT NULL DEFAULT 0,
  `corregido_at` DATETIME DEFAULT NULL,
  `corregido_por` INT(11) DEFAULT NULL,
  `motivo_correccion` TEXT,
  `observaciones` TEXT,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_verificaciones_km_vehiculo` (`vehiculo_id`),
  KEY `idx_verificaciones_km_estado` (`estado`),
  KEY `idx_verificaciones_km_anulado` (`anulado`),
  KEY `idx_verificaciones_km_aplicada` (`aplicada`),
  KEY `idx_verificaciones_km_origen` (`origen`),
  KEY `idx_verificaciones_km_created` (`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=latin1
"""


# ============================================================
# TABLAS COMPLEMENTARIAS
# ============================================================
# Tablas que existen en AS BUILT y que no estaban declaradas
# como modelos en IntelliFeet. Se crean de forma idempotente
# para que una instalacion nueva quede completa.
# ============================================================

TABLAS_COMPLEMENTARIAS = [
    """
    CREATE TABLE IF NOT EXISTS `vehiculo_plan` (
      `id` INT(11) NOT NULL AUTO_INCREMENT,
      `vehiculo_id` INT(11) NOT NULL,
      `plan_id` INT(11) NOT NULL,
      `fecha_asignacion` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
      `activo` TINYINT(1) DEFAULT 1,
      `tipo_activo` VARCHAR(50) NULL,
      PRIMARY KEY (`id`),
      KEY `vehiculo_id` (`vehiculo_id`),
      KEY `plan_id` (`plan_id`),
      CONSTRAINT `vehiculo_plan_ibfk_1` FOREIGN KEY (`vehiculo_id`)
        REFERENCES `vehiculos` (`id`) ON DELETE CASCADE,
      CONSTRAINT `vehiculo_plan_ibfk_2` FOREIGN KEY (`plan_id`)
        REFERENCES `planes_mantenimiento` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
      COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `vehiculo_componentes` (
      `id` INT(11) NOT NULL AUTO_INCREMENT,
      `vehiculo_padre_id` INT(11) NOT NULL,
      `vehiculo_hijo_id` INT(11) NOT NULL,
      `tipo_componente` VARCHAR(50) NULL,
      PRIMARY KEY (`id`),
      KEY `vehiculo_padre_id` (`vehiculo_padre_id`),
      KEY `vehiculo_hijo_id` (`vehiculo_hijo_id`),
      CONSTRAINT `vehiculo_componentes_ibfk_1` FOREIGN KEY (`vehiculo_padre_id`)
        REFERENCES `vehiculos` (`id`) ON DELETE CASCADE,
      CONSTRAINT `vehiculo_componentes_ibfk_2` FOREIGN KEY (`vehiculo_hijo_id`)
        REFERENCES `vehiculos` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
      COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `vehiculo_eventos` (
      `id` INT(11) NOT NULL AUTO_INCREMENT,
      `vehiculo_id` INT(11) NOT NULL,
      `tipo_evento` VARCHAR(100) NULL,
      `codigo_evento` VARCHAR(50) NULL,
      `descripcion` TEXT NULL,
      `latitude` DECIMAL(10,8) NULL,
      `longitude` DECIMAL(11,8) NULL,
      `fecha_evento` DATETIME NULL,
      `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (`id`),
      KEY `fk_evento_vehiculo` (`vehiculo_id`),
      CONSTRAINT `fk_evento_vehiculo` FOREIGN KEY (`vehiculo_id`)
        REFERENCES `vehiculos` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
      COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `vehiculo_mantenimiento_programado` (
      `id` INT(11) NOT NULL AUTO_INCREMENT,
      `vehiculo_id` INT(11) NOT NULL,
      `plan_item_id` INT(11) NOT NULL,
      `km_base` INT(11) DEFAULT 0,
      `frecuencia_km` INT(11) NULL,
      `km_programado` INT(11) GENERATED ALWAYS AS
        ((`km_base` + `frecuencia_km`)) STORED,
      `estado` VARCHAR(20) DEFAULT 'PENDIENTE',
      `activo` TINYINT(1) DEFAULT 1,
      `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (`id`),
      KEY `vehiculo_id` (`vehiculo_id`),
      KEY `plan_item_id` (`plan_item_id`),
      CONSTRAINT `vehiculo_mantenimiento_programado_ibfk_1`
        FOREIGN KEY (`vehiculo_id`) REFERENCES `vehiculos` (`id`)
        ON DELETE CASCADE,
      CONSTRAINT `vehiculo_mantenimiento_programado_ibfk_2`
        FOREIGN KEY (`plan_item_id`) REFERENCES `plan_items` (`id`)
        ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
      COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `maquinaria_mantenimiento_programado` (
      `id` INT(11) NOT NULL AUTO_INCREMENT,
      `maquinaria_id` INT(11) NOT NULL,
      `plan_item_id` INT(11) NOT NULL,
      `horas_base` INT(11) DEFAULT 0,
      `frecuencia_horas` INT(11) NULL,
      `horas_programadas` INT(11) GENERATED ALWAYS AS
        ((`horas_base` + `frecuencia_horas`)) STORED,
      `estado` VARCHAR(20) DEFAULT 'PENDIENTE',
      `activo` TINYINT(1) DEFAULT 1,
      `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (`id`),
      KEY `maquinaria_id` (`maquinaria_id`),
      KEY `plan_item_id` (`plan_item_id`),
      CONSTRAINT `maquinaria_mantenimiento_programado_ibfk_1`
        FOREIGN KEY (`maquinaria_id`) REFERENCES `maquinaria` (`id`),
      CONSTRAINT `maquinaria_mantenimiento_programado_ibfk_2`
        FOREIGN KEY (`plan_item_id`) REFERENCES `plan_items` (`id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
      COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `inspeccion_reportes` (
      `id` INT(11) NOT NULL AUTO_INCREMENT,
      `inspeccion_id` INT(11) NOT NULL,
      `vehiculo_id` INT(11) NULL,
      `maquinaria_id` INT(11) NULL,
      `operador_id` INT(11) NOT NULL,
      `tipo_falla` VARCHAR(100) NULL,
      `descripcion` TEXT NULL,
      `prioridad` ENUM('BAJA','MEDIA','ALTA','CRITICA') DEFAULT 'MEDIA',
      `estado` ENUM('ABIERTO','EN_PROCESO','SOLUCIONADO') DEFAULT 'ABIERTO',
      `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (`id`),
      KEY `inspeccion_id` (`inspeccion_id`),
      CONSTRAINT `inspeccion_reportes_ibfk_1` FOREIGN KEY (`inspeccion_id`)
        REFERENCES `inspecciones` (`id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
      COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `inspeccion_reporte_fotos` (
      `id` INT(11) NOT NULL AUTO_INCREMENT,
      `reporte_id` INT(11) NULL,
      `archivo` VARCHAR(300) NULL,
      `latitud` DECIMAL(10,7) NULL,
      `longitud` DECIMAL(10,7) NULL,
      `fecha` DATETIME DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (`id`),
      KEY `reporte_id` (`reporte_id`),
      CONSTRAINT `inspeccion_reporte_fotos_ibfk_1` FOREIGN KEY (`reporte_id`)
        REFERENCES `inspeccion_reportes` (`id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
      COLLATE=utf8mb4_unicode_ci
    """,
]


# ============================================================
# UTILIDADES
# ============================================================

def _es_mysql():
    try:
        return db.engine.dialect.name == "mysql"
    except Exception:
        return False


def _crear_base_si_no_existe(app):
    """Crea la base de datos configurada en DATABASE_URL."""

    uri = app.config.get("SQLALCHEMY_DATABASE_URI") or ""

    if not uri.startswith("mysql"):
        return

    try:
        url = make_url(uri)
    except Exception:
        return

    nombre = url.database

    if not nombre:
        return

    try:
        import pymysql

        conexion = pymysql.connect(
            host=url.host or "localhost",
            port=url.port or 3306,
            user=url.username or "root",
            password=url.password or "",
            charset="utf8mb4",
            autocommit=True,
        )

        try:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA "
                    "WHERE SCHEMA_NAME = %s",
                    (nombre,),
                )

                if not cursor.fetchone():
                    cursor.execute(
                        f"CREATE DATABASE `{nombre}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )

                    print(f"[bootstrap] Base de datos creada: {nombre}")

        finally:
            conexion.close()

    except Exception as error:
        print(
            "[bootstrap] No fue posible verificar/crear la base "
            f"de datos {nombre}: {error}"
        )


def _columnas_de_tabla(nombre_tabla):
    if not _es_mysql():
        return set()

    consulta = text(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :tabla"
    )

    with db.engine.connect() as conexion:
        return {
            fila[0]
            for fila in conexion.execute(
                consulta, {"tabla": nombre_tabla}
            )
        }


def _tabla_existe(nombre_tabla):
    if not _es_mysql():
        return False

    consulta = text(
        "SELECT COUNT(*) FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :tabla"
    )

    with db.engine.connect() as conexion:
        return bool(
            conexion.execute(
                consulta, {"tabla": nombre_tabla}
            ).scalar()
        )


def _asegurar_esquema():
    """Agrega tablas/columnas funcionales que falten."""

    if not _es_mysql():
        return

    with db.engine.begin() as conexion:
        conexion.execute(text(TABLA_VERIFICACIONES_KM))

        for definicion in TABLAS_COMPLEMENTARIAS:
            conexion.execute(text(definicion))

    for tabla, columnas in COLUMNAS_COMPLEMENTARIAS.items():

        if not _tabla_existe(tabla):
            continue

        existentes = _columnas_de_tabla(tabla)

        for columna, definicion in columnas:

            if columna in existentes:
                continue

            try:
                with db.engine.begin() as conexion:
                    conexion.execute(
                        text(
                            f"ALTER TABLE `{tabla}` "
                            f"ADD COLUMN `{columna}` {definicion}"
                        )
                    )

                print(
                    f"[bootstrap] Columna agregada: "
                    f"{tabla}.{columna}"
                )

            except Exception as error:
                print(
                    f"[bootstrap] No se pudo agregar "
                    f"{tabla}.{columna}: {error}"
                )


# ============================================================
# SEMILLA DE DATOS BASE
# ============================================================

def _archivo_datos_base():
    return Path(__file__).resolve().parent / "datos_base.json"


def _insertar_ignorando(conexion, tabla, columnas, filas):
    if not filas:
        return 0

    columnas_sql = ", ".join(f"`{columna}`" for columna in columnas)

    marcadores = ", ".join(
        ":" + columna for columna in columnas
    )

    sentencia = text(
        f"INSERT IGNORE INTO `{tabla}` "
        f"({columnas_sql}) VALUES ({marcadores})"
    )

    total = 0

    for fila in filas:
        datos = {
            columna: fila.get(columna)
            for columna in columnas
        }

        try:
            conexion.execute(sentencia, datos)
            total += 1
        except Exception:
            # Si una fila no se puede insertar por una diferencia
            # puntual de esquema, se omite para no detener el
            # arranque del sistema.
            continue

    return total


def _sembrar_datos():
    """Carga catalogos base que falten."""

    archivo = _archivo_datos_base()

    if not archivo.exists():
        print(
            "[bootstrap] No se encontro services/datos_base.json; "
            "se omite la semilla de catalogos."
        )
        return

    try:
        contenidos = json.loads(
            archivo.read_text(encoding="utf-8")
        )
    except Exception as error:
        print(
            f"[bootstrap] No fue posible leer la semilla: {error}"
        )
        return

    with db.engine.begin() as conexion:

        # Los catalogos tienen dependencias entre si (por ejemplo
        # tipo_operador_documentos -> usuario_documentos_tipo), por
        # eso se desactivan las llaves foraneas durante la siembra.
        # Cada bloque usa un SAVEPOINT para no afectar a los demas.
        try:
            conexion.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        except Exception:
            pass

        try:
            for bloque in contenidos:

                tabla = bloque.get("table")
                filas = bloque.get("rows") or []

                if not tabla or not filas:
                    continue

                if not _tabla_existe(tabla):
                    continue

                columnas_tabla = _columnas_de_tabla(tabla)

                columnas = [
                    columna
                    for columna in (bloque.get("columns") or [])
                    if columna in columnas_tabla
                ]

                if not columnas:
                    continue

                try:
                    with conexion.begin_nested():

                        antes = conexion.execute(
                            text(f"SELECT COUNT(*) FROM `{tabla}`")
                        ).scalar() or 0

                        _insertar_ignorando(
                            conexion, tabla, columnas, filas
                        )

                        despues = conexion.execute(
                            text(f"SELECT COUNT(*) FROM `{tabla}`")
                        ).scalar() or 0

                    agregados = despues - antes

                    if agregados:
                        print(
                            f"[bootstrap] {tabla}: "
                            f"{agregados} registro(s) base agregado(s)"
                        )

                except Exception as error:
                    print(
                        f"[bootstrap] No fue posible sembrar "
                        f"{tabla}: {error}"
                    )

        finally:
            try:
                conexion.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
            except Exception:
                pass


def _asegurar_configuracion():
    if not _tabla_existe("configuracion_sistema"):
        return

    try:
        with db.engine.begin() as conexion:
            total = conexion.execute(
                text("SELECT COUNT(*) FROM `configuracion_sistema`")
            ).scalar() or 0

            if not total:
                conexion.execute(
                    text(
                        "INSERT INTO `configuracion_sistema` "
                        "(`id`, `ultima_sync_satrack`) "
                        "VALUES (1, NULL)"
                    )
                )

    except Exception as error:
        print(
            f"[bootstrap] No fue posible inicializar "
            f"configuracion_sistema: {error}"
        )


def _asegurar_administrador():
    """Crea el administrador inicial solo si la base esta vacia."""

    try:
        from models import Rol, Usuario

        roles_base = [
            "admin",
            "supervisor",
            "operador",
            "mecanico",
        ]

        for nombre in roles_base:
            if not Rol.query.filter(
                db.func.lower(Rol.nombre) == nombre
            ).first():
                db.session.add(Rol(nombre=nombre))

        db.session.commit()

        if Usuario.query.count() > 0:
            return

        rol_admin = Rol.query.filter(
            db.func.lower(Rol.nombre) == "admin"
        ).first()

        if not rol_admin:
            return

        administrador = Usuario(
            nombre="Administrador",
            username="santiagoB",
            email="admin@intellifeet.local",
            role_id=rol_admin.id,
            activo=True,
        )

        administrador.set_password("12345")

        db.session.add(administrador)
        db.session.commit()

        print(
            "[bootstrap] Usuario administrador inicial creado: "
            "santiagoB / 12345"
        )

    except Exception as error:
        db.session.rollback()
        print(
            f"[bootstrap] No fue posible verificar el administrador: "
            f"{error}"
        )


# ============================================================
# PUNTO DE ENTRADA
# ============================================================

def asegurar_base_datos(app):
    """Deja la base de datos lista para operar."""

    print("[bootstrap] Verificando base de datos...")

    _crear_base_si_no_existe(app)

    try:
        db.create_all()
    except Exception as error:
        print(
            f"[bootstrap] No fue posible crear tablas faltantes: "
            f"{error}"
        )

    _asegurar_esquema()

    _sembrar_datos()

    _asegurar_configuracion()

    _asegurar_administrador()

    print("[bootstrap] Base de datos lista.")
