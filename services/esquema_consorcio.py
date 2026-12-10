# ============================================================
# AS-BUILT
# ESQUEMA - CONSORCIOS
#
# Migración idempotente para instalaciones existentes.
# Crea la tabla `consorcio` y agrega `consorcio_id` a tanqueos
# e inspecciones sin borrar información.
# ============================================================

from sqlalchemy import inspect, text

from extensions import db


TABLAS_CON_CONSORCIO = (
    "tanqueos",
    "inspecciones"
)


def _columnas(inspector, tabla):
    try:
        return {
            columna["name"]
            for columna in inspector.get_columns(tabla)
        }
    except Exception:
        return set()


def _indices(inspector, tabla):
    try:
        return {
            indice["name"]
            for indice in inspector.get_indexes(tabla)
            if indice.get("name")
        }
    except Exception:
        return set()


def _tiene_fk_consorcio(inspector, tabla):
    try:
        for fk in inspector.get_foreign_keys(tabla):
            if fk.get("referred_table") == "consorcio":
                return True
    except Exception:
        pass

    return False


def asegurar_esquema_consorcio():
    """
    Se ejecuta al iniciar la aplicación. Es segura de repetir.
    """

    from models import Consorcio, AsociacionVehiculo

    engine = db.engine
    inspector = inspect(engine)

    if "consorcio" not in inspector.get_table_names():
        Consorcio.__table__.create(
            bind=engine,
            checkfirst=True
        )

    if "asociaciones_vehiculos" not in inspector.get_table_names():
        AsociacionVehiculo.__table__.create(
            bind=engine,
            checkfirst=True
        )

    inspector = inspect(engine)

    for tabla in TABLAS_CON_CONSORCIO:

        if tabla not in inspector.get_table_names():
            continue

        columnas = _columnas(inspector, tabla)

        if "consorcio_id" not in columnas:
            with engine.begin() as conexion:
                conexion.execute(text(
                    f"ALTER TABLE {tabla} "
                    "ADD COLUMN consorcio_id INTEGER NULL"
                ))

        indice = f"ix_{tabla}_consorcio_id"

        if indice not in _indices(inspector, tabla):
            try:
                with engine.begin() as conexion:
                    conexion.execute(text(
                        f"CREATE INDEX {indice} "
                        f"ON {tabla} (consorcio_id)"
                    ))
            except Exception:
                # Si el motor no permite crear el índice, la
                # aplicación sigue funcionando.
                pass

        if not _tiene_fk_consorcio(inspector, tabla):
            try:
                with engine.begin() as conexion:
                    conexion.execute(text(
                        f"ALTER TABLE {tabla} "
                        f"ADD CONSTRAINT fk_{tabla}_consorcio "
                        "FOREIGN KEY (consorcio_id) "
                        "REFERENCES consorcio(id) ON DELETE SET NULL"
                    ))
            except Exception:
                # Algunos motores (SQLite) no permiten agregar
                # restricciones después de crear la tabla.
                pass

    # --------------------------------------------------------
    # CONGELAMIENTO DEL SISTEMA POR ACTIVO
    # --------------------------------------------------------

    inspector = inspect(engine)

    for tabla in ("vehiculos", "maquinaria"):

        if tabla not in inspector.get_table_names():
            continue

        columnas = _columnas(inspector, tabla)

        if "sistema_activo" not in columnas:
            with engine.begin() as conexion:
                conexion.execute(text(
                    f"ALTER TABLE {tabla} "
                    "ADD COLUMN sistema_activo "
                    "TINYINT(1) NOT NULL DEFAULT 1"
                ))
