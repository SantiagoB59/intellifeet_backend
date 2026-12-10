"""
Migración manual de consorcios.

Uso:
    python migrar_consorcio.py

Crea la tabla `consorcio` y agrega `consorcio_id` a tanqueos
e inspecciones. Es segura de ejecutar varias veces.
"""

from sqlalchemy import create_engine, inspect, text

from config import Config
from models import Consorcio


TABLAS = ("tanqueos", "inspecciones")


def main():
    engine = create_engine(Config.SQLALCHEMY_DATABASE_URI)

    inspector = inspect(engine)

    if "consorcio" not in inspector.get_table_names():
        Consorcio.__table__.create(bind=engine, checkfirst=True)
        print("Tabla consorcio creada.")

    inspector = inspect(engine)

    for tabla in TABLAS:
        if tabla not in inspector.get_table_names():
            print(f"La tabla {tabla} no existe. Se omite.")
            continue

        columnas = {
            c["name"]
            for c in inspector.get_columns(tabla)
        }

        if "consorcio_id" not in columnas:
            with engine.begin() as conexion:
                conexion.execute(text(
                    f"ALTER TABLE {tabla} "
                    "ADD COLUMN consorcio_id INTEGER NULL"
                ))
            print(f"Columna {tabla}.consorcio_id creada.")
        else:
            print(f"La columna {tabla}.consorcio_id ya existe.")

        indices = {
            i.get("name")
            for i in inspector.get_indexes(tabla)
            if i.get("name")
        }

        indice = f"ix_{tabla}_consorcio_id"

        if indice not in indices:
            try:
                with engine.begin() as conexion:
                    conexion.execute(text(
                        f"CREATE INDEX {indice} "
                        f"ON {tabla} (consorcio_id)"
                    ))
                print(f"Índice {indice} creado.")
            except Exception as e:
                print(f"No se pudo crear el índice {indice}: {e}")

        tiene_fk = any(
            fk.get("referred_table") == "consorcio"
            for fk in inspector.get_foreign_keys(tabla)
        )

        if not tiene_fk:
            try:
                with engine.begin() as conexion:
                    conexion.execute(text(
                        f"ALTER TABLE {tabla} "
                        f"ADD CONSTRAINT fk_{tabla}_consorcio "
                        "FOREIGN KEY (consorcio_id) "
                        "REFERENCES consorcio(id) ON DELETE SET NULL"
                    ))
                print(f"Llave foránea de {tabla} creada.")
            except Exception as e:
                print(
                    f"No se pudo crear la llave foránea de {tabla}: {e}"
                )

    print("Migración finalizada.")


if __name__ == "__main__":
    main()
