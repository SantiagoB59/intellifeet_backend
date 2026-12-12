from datetime import datetime, date, timedelta
from collections import defaultdict
from math import isfinite

from flask import Blueprint, request, jsonify
from sqlalchemy import func, and_, or_

from extensions import db

from models import (
    Vehiculo,
    TipoVehiculo,
    VehiculoTracking,
    Maquinaria,
    MaquinariaHoras,
    Viaje,
    Mantenimiento,
    MaquinariaMantenimiento,
    VehiculoPlanItem,
    MaquinariaPlanItem,
    Alerta,
    Inspeccion,
)

from services.tanqueo_service import (
    calcular_metricas as calcular_metricas_tanqueo
)


analitica_bp = Blueprint(
    "analitica",
    __name__,
    url_prefix="/api/analitica"
)


# ============================================================
# CONFIGURACIÓN DE CONSUMO ESTIMADO
# ============================================================

# Litros por kilómetro.
#
# Estos valores son REFERENCIALES y deben ajustarse
# posteriormente según cada vehículo real.
#
# Ejemplo:
# 0.30 L/km = 30 litros cada 100 km
#
CONSUMO_VEHICULO_L_KM = {

    "CAMIONETA": 0.12,

    "CAMION": 0.25,

    "VOLQUETA": 0.35,

    "CARROTANQUE": 0.35,

    "TRACTOMULA": 0.40,

    "MINI-TRACTOMULA": 0.35,

    "MINI TRACTOMULA": 0.35,
}


# Consumo estimado de maquinaria.
# Litros por hora.

CONSUMO_MAQUINARIA_L_H = {

    "RETROEXCAVADORA": 6.0,

    "EXCAVADORA": 8.0,

    "MOTONIVELADORA": 10.0,

    "CARGADOR": 8.0,

    "BULLDOZER": 12.0,

}


# Valores de referencia configurables.
#
# IMPORTANTE:
# No representan abastecimientos reales.
# El sistema los utiliza únicamente para estimar
# el costo de combustible.

PRECIO_DIESEL = 10500.0
PRECIO_GASOLINA = 15500.0


# ============================================================
# UTILIDADES
# ============================================================

def numero(valor, decimales=2):

    if valor is None:
        return 0

    try:

        valor = float(valor)

        if not isfinite(valor):
            return 0

        return round(valor, decimales)

    except (TypeError, ValueError):

        return 0


def porcentaje(parte, total):

    if not total:
        return 0

    return numero(
        (parte / total) * 100
    )


def obtener_periodo():

    try:
        dias = int(
            request.args.get(
                "periodo",
                30
            )
        )

    except (TypeError, ValueError):

        dias = 30

    if dias not in [7, 30, 90, 365]:
        dias = 30

    fecha_fin = date.today()

    fecha_inicio = (
        fecha_fin -
        timedelta(days=dias - 1)
    )

    return fecha_inicio, fecha_fin, dias


def obtener_filtros():

    tipo_activo = (
        request.args
        .get("tipo_activo", "TODOS")
        .upper()
    )

    if tipo_activo not in [
        "TODOS",
        "VEHICULOS",
        "MAQUINARIA"
    ]:

        tipo_activo = "TODOS"

    activo_id = request.args.get(
        "activo_id"
    )

    if activo_id in [
        None,
        "",
        "TODOS",
        "undefined",
        "null"
    ]:

        activo_id = None

    else:

        try:
            activo_id = int(activo_id)

        except (TypeError, ValueError):

            activo_id = None

    return tipo_activo, activo_id


# ============================================================
# MÉTRICAS REALES DE TANQUEO
# ============================================================

def obtener_metricas_tanqueo(
    tipo_activo,
    activo_id,
    fecha_inicio,
    fecha_fin,
    activo_tipo=None
):
    """
    Calcula las métricas de combustible a partir de los tanqueos
    reales registrados en el periodo seleccionado.

    Se reutiliza el mismo servicio del módulo de tanqueo para que
    analítica y tanqueo muestren exactamente los mismos números.
    """

    filtros = {
        "fecha_desde": str(fecha_inicio),
        "fecha_hasta": str(fecha_fin)
    }

    if activo_id is not None:

        if activo_tipo == "VEHICULO":

            filtros["vehiculo_id"] = activo_id

        elif activo_tipo == "MAQUINARIA":

            filtros["maquinaria_id"] = activo_id

        elif tipo_activo == "VEHICULOS":

            filtros["vehiculo_id"] = activo_id

        elif tipo_activo == "MAQUINARIA":

            filtros["maquinaria_id"] = activo_id

        else:

            # En el filtro "TODOS" no se sabe de antemano si
            # el id corresponde a un vehículo o a una máquina.
            # Se valida contra las tablas para no mezclar activos.
            es_vehiculo = (
                Vehiculo.query
                .filter(Vehiculo.id == activo_id)
                .first()
                is not None
            )

            if es_vehiculo:

                filtros["vehiculo_id"] = activo_id

            else:

                filtros["maquinaria_id"] = activo_id

    return calcular_metricas_tanqueo(**filtros)


# ============================================================
# VEHÍCULOS SELECCIONADOS
# ============================================================

def obtener_vehiculos(
    tipo_activo,
    activo_id
):

    if tipo_activo == "MAQUINARIA":
        return []

    query = Vehiculo.query.filter(
        Vehiculo.activo.is_(True)
    )

    if tipo_activo == "VEHICULOS":

        query = query.filter(
            Vehiculo.activo.is_(True)
        )

    if activo_id is not None:

        query = query.filter(
            Vehiculo.id == activo_id
        )

    return query.all()


# ============================================================
# MAQUINARIA SELECCIONADA
# ============================================================

def obtener_maquinaria(
    tipo_activo,
    activo_id
):

    if tipo_activo == "VEHICULOS":
        return []

    query = Maquinaria.query.filter(
        Maquinaria.activo.is_(True)
    )

    if activo_id is not None:

        query = query.filter(
            Maquinaria.id == activo_id
        )

    return query.all()


# ============================================================
# KILÓMETROS VEHÍCULOS
# ============================================================

def calcular_km_vehiculo(
    vehiculo_id,
    fecha_inicio,
    fecha_fin
):

    inicio = datetime.combine(
        fecha_inicio,
        datetime.min.time()
    )

    fin = datetime.combine(
        fecha_fin + timedelta(days=1),
        datetime.min.time()
    )

    filas = (
        db.session.query(
            func.min(
                VehiculoTracking.odometro
            ).label("odometro_min"),

            func.max(
                VehiculoTracking.odometro
            ).label("odometro_max")
        )
        .filter(
            VehiculoTracking.vehiculo_id
            == vehiculo_id,

            VehiculoTracking.fecha_gps >= inicio,

            VehiculoTracking.fecha_gps < fin,

            VehiculoTracking.odometro.isnot(None)
        )
        .first()
    )

    if filas:

        minimo = numero(
            filas.odometro_min
        )

        maximo = numero(
            filas.odometro_max
        )

        if maximo >= minimo and maximo > 0:

            return numero(
                maximo - minimo
            )

    # --------------------------------------------------------
    # FALLBACK:
    # Si no existe histórico GPS, utilizamos viajes.
    # --------------------------------------------------------

    km_viajes = (
        db.session.query(
            func.coalesce(
                func.sum(
                    Viaje.km_recorrido
                ),
                0
            )
        )
        .filter(
            Viaje.vehiculo_id
            == vehiculo_id,

            Viaje.created_at >= inicio,

            Viaje.created_at < fin,

            Viaje.activo.is_(True)
        )
        .scalar()
    )

    return numero(km_viajes)


# ============================================================
# KM POR DÍA
# ============================================================

def calcular_grafica_km(
    vehiculos,
    fecha_inicio,
    fecha_fin
):

    if not vehiculos:
        return []

    inicio = datetime.combine(
        fecha_inicio,
        datetime.min.time()
    )

    fin = datetime.combine(
        fecha_fin + timedelta(days=1),
        datetime.min.time()
    )

    ids = [
        vehiculo.id
        for vehiculo in vehiculos
    ]

    filas = (
        db.session.query(
            VehiculoTracking.vehiculo_id,

            func.date(
                VehiculoTracking.fecha_gps
            ).label("fecha"),

            func.min(
                VehiculoTracking.odometro
            ).label("min_odometro"),

            func.max(
                VehiculoTracking.odometro
            ).label("max_odometro")
        )
        .filter(
            VehiculoTracking.vehiculo_id.in_(ids),

            VehiculoTracking.fecha_gps >= inicio,

            VehiculoTracking.fecha_gps < fin,

            VehiculoTracking.odometro.isnot(None)
        )
        .group_by(
            VehiculoTracking.vehiculo_id,

            func.date(
                VehiculoTracking.fecha_gps
            )
        )
        .all()
    )

    resultado = defaultdict(float)

    for fila in filas:

        minimo = numero(
            fila.min_odometro
        )

        maximo = numero(
            fila.max_odometro
        )

        recorrido = max(
            maximo - minimo,
            0
        )

        if recorrido > 0:

            resultado[
                str(fila.fecha)
            ] += recorrido

    # --------------------------------------------------------
    # Completar días faltantes.
    # --------------------------------------------------------

    datos = []

    cursor = fecha_inicio

    while cursor <= fecha_fin:

        datos.append({
            "fecha": str(cursor),
            "valor": numero(
                resultado.get(
                    str(cursor),
                    0
                )
            )
        })

        cursor += timedelta(days=1)

    return datos


# ============================================================
# HORAS MAQUINARIA
# ============================================================

def calcular_horas_maquinaria(
    maquinaria_id,
    fecha_inicio,
    fecha_fin
):

    inicio = datetime.combine(
        fecha_inicio,
        datetime.min.time()
    )

    fin = datetime.combine(
        fecha_fin + timedelta(days=1),
        datetime.min.time()
    )

    registros = (
        MaquinariaHoras.query
        .filter(
            MaquinariaHoras.maquinaria_id
            == maquinaria_id,

            MaquinariaHoras.fecha >= inicio,

            MaquinariaHoras.fecha < fin
        )
        .order_by(
            MaquinariaHoras.fecha.asc()
        )
        .all()
    )

    if len(registros) >= 2:

        inicial = numero(
            registros[0].horas
        )

        final = numero(
            registros[-1].horas
        )

        if final >= inicial:

            return numero(
                final - inicial
            )

    # --------------------------------------------------------
    # Fallback usando inspecciones.
    #
    # Esto es especialmente útil cuando las lecturas
    # vienen directamente de los preoperacionales.
    # --------------------------------------------------------

    inspecciones = (
        Inspeccion.query
        .filter(
            Inspeccion.maquinaria_id
            == maquinaria_id,

            Inspeccion.created_at >= inicio,

            Inspeccion.created_at < fin,

            Inspeccion.estado.in_([
                "FINALIZADA",
                "REVISADA"
            ]),

            Inspeccion.contador_inicial.isnot(None),

            Inspeccion.contador_final.isnot(None)
        )
        .all()
    )

    total = 0

    for inspeccion in inspecciones:

        inicial = numero(
            inspeccion.contador_inicial
        )

        final = numero(
            inspeccion.contador_final
        )

        if final >= inicial:

            total += (
                final - inicial
            )

    return numero(total)


# ============================================================
# CONSUMO VEHÍCULO
# ============================================================

def obtener_consumo_vehiculo(
    vehiculo
):

    nombre_tipo = ""

    if vehiculo.tipo_vehiculo:

        nombre_tipo = (
            vehiculo.tipo_vehiculo.nombre
            or ""
        )

    nombre_tipo = (
        nombre_tipo
        .strip()
        .upper()
    )

    consumo = (
        CONSUMO_VEHICULO_L_KM
        .get(
            nombre_tipo,
            0.25
        )
    )

    return numero(consumo)


# ============================================================
# CONSUMO MAQUINARIA
# ============================================================

def obtener_consumo_maquinaria(
    maquinaria
):

    nombre_tipo = ""

    if maquinaria.tipo_maquinaria:

        nombre_tipo = (
            maquinaria.tipo_maquinaria.nombre
            or ""
        )

    nombre_tipo = (
        nombre_tipo
        .strip()
        .upper()
    )

    consumo = (
        CONSUMO_MAQUINARIA_L_H
        .get(
            nombre_tipo,
            6.0
        )
    )

    return numero(consumo)


# ============================================================
# MANTENIMIENTO VEHÍCULOS
# ============================================================

def obtener_mantenimientos_vehiculos(
    ids,
    fecha_inicio,
    fecha_fin
):

    if not ids:

        return []

    return (
        Mantenimiento.query
        .filter(
            Mantenimiento.vehiculo_id.in_(ids),

            Mantenimiento.fecha >= fecha_inicio,

            Mantenimiento.fecha <= fecha_fin
        )
        .all()
    )


# ============================================================
# MANTENIMIENTO MAQUINARIA
# ============================================================

def obtener_mantenimientos_maquinaria(
    ids,
    fecha_inicio,
    fecha_fin
):

    if not ids:

        return []

    return (
        MaquinariaMantenimiento.query
        .filter(
            MaquinariaMantenimiento.maquinaria_id.in_(ids),

            MaquinariaMantenimiento.fecha >= fecha_inicio,

            MaquinariaMantenimiento.fecha <= fecha_fin
        )
        .all()
    )


# ============================================================
# COSTOS
# ============================================================

def calcular_costos(
    mantenimientos_vehiculos,
    mantenimientos_maquinaria,
    combustible_vehiculos,
    combustible_maquinaria
):

    costo_mantenimiento_vehiculos = sum(
        numero(m.costo)
        for m in mantenimientos_vehiculos
    )

    costo_mantenimiento_maquinaria = sum(
        numero(m.costo)
        for m in mantenimientos_maquinaria
    )

    mantenimiento = (
        costo_mantenimiento_vehiculos
        +
        costo_mantenimiento_maquinaria
    )

    combustible = (
        combustible_vehiculos
        +
        combustible_maquinaria
    )

    costo_total = (
        mantenimiento
        +
        combustible
    )

    return {

        "costoTotal": numero(
            costo_total
        ),

        "combustible": numero(
            combustible
        ),

        "mantenimiento": numero(
            mantenimiento
        ),

        # No existe actualmente un modelo
        # de otros costos.
        "otros": 0,

        "porcentajeCombustible":
            porcentaje(
                combustible,
                costo_total
            ),

        "porcentajeMantenimiento":
            porcentaje(
                mantenimiento,
                costo_total
            ),

        "porcentajeOtros":
            0,

        "mantenimientoVehiculos":
            numero(
                costo_mantenimiento_vehiculos
            ),

        "mantenimientoMaquinaria":
            numero(
                costo_mantenimiento_maquinaria
            )
    }


# ============================================================
# ESTADO MANTENIMIENTO
# ============================================================

def calcular_salud_mantenimiento(
    vehiculos,
    maquinaria,
    mantenimientos_vehiculos,
    mantenimientos_maquinaria
):

    completados = sum(
        1
        for mantenimiento
        in (
            mantenimientos_vehiculos
            +
            mantenimientos_maquinaria
        )
        if mantenimiento.completado
    )

    total_registrados = (
        len(mantenimientos_vehiculos)
        +
        len(mantenimientos_maquinaria)
    )

    pendientes = sum(
        1
        for mantenimiento
        in (
            mantenimientos_vehiculos
            +
            mantenimientos_maquinaria
        )
        if not mantenimiento.completado
    )

    # --------------------------------------------------------
    # Planes actualmente vencidos / pendientes
    # --------------------------------------------------------

    vencidos = 0
    planes_pendientes = 0

    for vehiculo in vehiculos:

        planes = (
            VehiculoPlanItem.query
            .filter(
                VehiculoPlanItem.vehiculo_id
                == vehiculo.id,

                VehiculoPlanItem.activo.is_(True)
            )
            .all()
        )

        for plan in planes:

            estado = plan.calcular_estado()

            if estado == "VENCIDO":

                vencidos += 1

            elif estado == "PENDIENTE":

                planes_pendientes += 1

    for maquina in maquinaria:

        planes = (
            MaquinariaPlanItem.query
            .filter(
                MaquinariaPlanItem.maquinaria_id
                == maquina.id,

                MaquinariaPlanItem.activo.is_(True)
            )
            .all()
        )

        for plan in planes:

            estado = plan.calcular_estado()

            if estado == "VENCIDO":

                vencidos += 1

            elif estado == "PENDIENTE":

                planes_pendientes += 1

    programados = (
        total_registrados
        +
        vencidos
        +
        planes_pendientes
    )

    cumplimiento = (
        porcentaje(
            completados,
            total_registrados
        )
        if total_registrados
        else 0
    )

    return {

        "porcentajeCumplimiento":
            numero(cumplimiento),

        "completados":
            completados,

        "pendientes":
            pendientes + planes_pendientes,

        "vencidos":
            vencidos,

        "total":
            programados
    }


# ============================================================
# ALERTAS DE MANTENIMIENTO
# ============================================================

def obtener_alertas_mantenimiento(
    fecha_inicio,
    fecha_fin,
    vehiculos,
    maquinaria
):

    ids_vehiculos = [
        v.id
        for v in vehiculos
    ]

    ids_maquinaria = [
        m.id
        for m in maquinaria
    ]

    filtros = []

    if ids_vehiculos:

        filtros.append(
            Alerta.vehiculo_id.in_(
                ids_vehiculos
            )
        )

    if ids_maquinaria:

        filtros.append(
            Alerta.maquinaria_id.in_(
                ids_maquinaria
            )
        )

    if not filtros:

        return []

    alertas = (
        Alerta.query
        .filter(
            or_(*filtros),

            Alerta.fecha_evento >=
            datetime.combine(
                fecha_inicio,
                datetime.min.time()
            ),

            Alerta.fecha_evento <
            datetime.combine(
                fecha_fin + timedelta(days=1),
                datetime.min.time()
            ),

            Alerta.estado == "ACTIVA"
        )
        .order_by(
            Alerta.fecha_evento.desc()
        )
        .limit(10)
        .all()
    )

    resultado = []

    for alerta in alertas:

        if alerta.vehiculo:

            activo = alerta.vehiculo.placa

        elif alerta.maquinaria:

            activo = alerta.maquinaria.codigo

        else:

            activo = "Sin activo"

        resultado.append({

            "id":
                alerta.id,

            "titulo":
                alerta.titulo
                or alerta.tipo
                or "Alerta",

            "activo":
                activo,

            "prioridad":
                alerta.prioridad,

            "fecha":
                (
                    alerta.fecha_evento.isoformat()
                    if alerta.fecha_evento
                    else None
                )
        })

    return resultado


# ============================================================
# VIAJES
# ============================================================

def calcular_operacion(
    vehiculos,
    maquinaria,
    fecha_inicio,
    fecha_fin
):

    ids_vehiculos = [
        v.id
        for v in vehiculos
    ]

    inicio = datetime.combine(
        fecha_inicio,
        datetime.min.time()
    )

    fin = datetime.combine(
        fecha_fin + timedelta(days=1),
        datetime.min.time()
    )

    query = (
        Viaje.query
        .filter(
            Viaje.created_at >= inicio,

            Viaje.created_at < fin,

            Viaje.activo.is_(True)
        )
    )

    if ids_vehiculos:

        query = query.filter(
            Viaje.vehiculo_id.in_(
                ids_vehiculos
            )
        )

    else:

        query = query.filter(
            db.literal(False)
        )

    viajes = query.all()

    finalizados = sum(
        1
        for viaje in viajes
        if str(viaje.estado).upper()
        in [
            "FINALIZADO",
            "COMPLETADO"
        ]
    )

    cancelados = sum(
        1
        for viaje in viajes
        if str(viaje.estado).upper()
        == "CANCELADO"
    )

    km = sum(
        numero(v.km_recorrido)
        for v in viajes
    )

    carga = sum(
        numero(v.peso)
        for v in viajes
        if v.peso is not None
    )

    horas = 0

    for maquina in maquinaria:

        horas += calcular_horas_maquinaria(
            maquina.id,
            fecha_inicio,
            fecha_fin
        )

    dias = (
        fecha_fin - fecha_inicio
    ).days + 1

    activos = (
        len(vehiculos)
        +
        len(maquinaria)
    )

    promedio_horas = (
        horas / dias
        if dias
        else 0
    )

    # --------------------------------------------------------
    # Utilización:
    # usamos las horas disponibles de maquinaria y,
    # para vehículos, la existencia de actividad mediante
    # viajes.
    # --------------------------------------------------------

    activos_con_actividad = set()

    for viaje in viajes:

        if viaje.vehiculo_id:

            activos_con_actividad.add(
                (
                    "V",
                    viaje.vehiculo_id
                )
            )

    for maquina in maquinaria:

        horas_maquina = calcular_horas_maquinaria(
            maquina.id,
            fecha_inicio,
            fecha_fin
        )

        if horas_maquina > 0:

            activos_con_actividad.add(
                (
                    "M",
                    maquina.id
                )
            )

    utilizacion = (
        porcentaje(
            len(activos_con_actividad),
            activos
        )
        if activos
        else 0
    )

    return {

        "utilizacion":
            numero(utilizacion),

        "horasOperativas":
            numero(horas),

        "promedioHoras":
            numero(promedio_horas),

        "metaHoras":
            numero(
                dias * 8
            ),

        "viajes":
            len(viajes),

        "viajesFinalizados":
            finalizados,

        "viajesCancelados":
            cancelados,

        "cargaTransportada":
            numero(carga),

        "kmViajes":
            numero(km)
    }


# ============================================================
# INSPECCIONES
# ============================================================

def calcular_inspecciones(
    vehiculos,
    maquinaria,
    fecha_inicio,
    fecha_fin
):

    ids_vehiculos = [
        v.id
        for v in vehiculos
    ]

    ids_maquinaria = [
        m.id
        for m in maquinaria
    ]

    inicio = datetime.combine(
        fecha_inicio,
        datetime.min.time()
    )

    fin = datetime.combine(
        fecha_fin + timedelta(days=1),
        datetime.min.time()
    )

    filtros = []

    if ids_vehiculos:

        filtros.append(
            Inspeccion.vehiculo_id.in_(
                ids_vehiculos
            )
        )

    if ids_maquinaria:

        filtros.append(
            Inspeccion.maquinaria_id.in_(
                ids_maquinaria
            )
        )

    if not filtros:

        return {
            "total": 0,
            "sinNovedades": 0,
            "conAnomalias": 0,
            "criticas": 0
        }

    inspecciones = (
        Inspeccion.query
        .filter(
            or_(*filtros),

            Inspeccion.created_at >= inicio,

            Inspeccion.created_at < fin,

            Inspeccion.estado.in_([
                "FINALIZADA",
                "REVISADA"
            ])
        )
        .all()
    )

    total = len(inspecciones)

    con_anomalias = sum(
        1
        for inspeccion in inspecciones
        if inspeccion.anomalias
    )

    criticas = 0

    for inspeccion in inspecciones:

        for anomalia in (
            inspeccion.anomalias or []
        ):

            criticidad = getattr(
                anomalia,
                "criticidad",
                None
            )

            if str(
                criticidad
            ).upper() == "CRITICA":

                criticas += 1

    return {

        "total":
            total,

        "sinNovedades":
            max(
                total - con_anomalias,
                0
            ),

        "conAnomalias":
            con_anomalias,

        "criticas":
            criticas
    }


# ============================================================
# RENDIMIENTO DE ACTIVOS
# ============================================================

def calcular_rendimiento(
    vehiculos,
    maquinaria,
    fecha_inicio,
    fecha_fin,
    metricas_tanqueo=None
):

    resultado = []

    # ========================================================
    # COMBUSTIBLE REAL POR ACTIVO
    #
    # Si el activo tiene tanqueos en el periodo, se usan sus
    # galones, costo y rendimiento reales. Si no tiene, se
    # mantiene la estimación anterior para no dejar el
    # indicador vacío, pero se marca el origen.
    # ========================================================

    tanqueo_por_activo = {}

    if metricas_tanqueo:

        for item in metricas_tanqueo.get(
            "por_activo",
            []
        ):

            clave = (
                item.get("tipo_activo"),
                item.get("activo_id")
            )

            tanqueo_por_activo[clave] = item

    # Galón = 3.78541 litros.
    litros_por_galon = 3.78541

    # ========================================================
    # VEHÍCULOS
    # ========================================================

    for vehiculo in vehiculos:

        km = calcular_km_vehiculo(
            vehiculo.id,
            fecha_inicio,
            fecha_fin
        )

        consumo_l_km = obtener_consumo_vehiculo(
            vehiculo
        ) or 0.25

        # Rendimiento esperado según el tipo de vehículo.
        # Se convierte de L/km a km/galón.
        esperado_km_gal = (
            litros_por_galon / consumo_l_km
            if consumo_l_km > 0
            else 0
        )

        tanqueo = tanqueo_por_activo.get(
            ("VEHICULO", vehiculo.id),
            {}
        )

        # Si no hay lecturas GPS, el recorrido entre tanqueos
        # sirve como fuente real de kilometraje.
        km_tanqueo = numero(
            tanqueo.get("recorrido")
        )

        if km <= 0 and km_tanqueo > 0:

            km = km_tanqueo

        galones_reales = numero(
            tanqueo.get("total_galones")
        )

        costo_real = numero(
            tanqueo.get("total_costo")
        )

        rendimiento_real = tanqueo.get(
            "rendimiento"
        )

        if galones_reales > 0:

            galones = galones_reales

            costo_combustible = (
                costo_real
                if costo_real > 0
                else galones * PRECIO_DIESEL
            )

            origen_combustible = "TANQUEO"

        else:

            litros_estimados = km * consumo_l_km

            galones = (
                litros_estimados
                / litros_por_galon
            )

            costo_combustible = (
                galones * PRECIO_DIESEL
            )

            origen_combustible = "ESTIMADO"

        rendimiento = (
            numero(rendimiento_real)
            if rendimiento_real not in (None, 0)
            else (
                km / galones
                if galones > 0
                else 0
            )
        )

        mantenimientos = (
            Mantenimiento.query
            .filter(
                Mantenimiento.vehiculo_id
                == vehiculo.id,

                Mantenimiento.fecha >= fecha_inicio,

                Mantenimiento.fecha <= fecha_fin
            )
            .all()
        )

        costo_mantenimiento = sum(
            numero(m.costo)
            for m in mantenimientos
        )

        disponibilidad = (
            100
            if str(
                vehiculo.estado
            ).upper()
            in [
                "OPERATIVO",
                "OPERATIVA"
            ]
            else 0
        )

        # ----------------------------------------------------
        # Eficiencia:
        #
        # 50% disponibilidad
        # 30% eficiencia combustible
        # 20% mantenimiento
        # ----------------------------------------------------

        if origen_combustible == "TANQUEO":

            eficiencia_combustible = (
                max(
                    0,
                    min(
                        100,
                        (
                            rendimiento
                            / esperado_km_gal
                        ) * 100
                    )
                )
                if (
                    esperado_km_gal > 0
                    and rendimiento > 0
                )
                else 0
            )

        else:

            eficiencia_combustible = (
                100
                if consumo_l_km <= 0.25
                else max(
                    0,
                    min(
                        100,
                        (
                            0.25
                            /
                            consumo_l_km
                        ) * 100
                    )
                )
            )

        costo_score = (
            100
            if costo_mantenimiento <= 0
            else max(
                0,
                min(
                    100,
                    100 -
                    (
                        costo_mantenimiento
                        /
                        max(
                            costo_mantenimiento,
                            1
                        )
                    ) * 50
                )
            )
        )

        eficiencia = (
            disponibilidad * 0.50
            +
            eficiencia_combustible * 0.30
            +
            costo_score * 0.20
        )

        resultado.append({

            "id":
                vehiculo.id,

            "nombre":
                vehiculo.placa,

            "marca":
                vehiculo.marca
                or "",

            "tipo":
                (
                    vehiculo.tipo_vehiculo.nombre
                    if vehiculo.tipo_vehiculo
                    else "Vehículo"
                ),

            "icono":
                "🚛",

            "uso":
                numero(km),

            "unidad":
                "km",

            "consumo":
                numero(rendimiento),

            "unidadConsumo":
                "km/gal",

            "consumoPorcentaje":
                numero(
                    eficiencia_combustible
                ),

            "galones":
                numero(galones),

            "galonesReales":
                numero(galones_reales),

            "galonesUsados":
                numero(tanqueo.get("galones_usados")),

            "recorridoReal":
                numero(tanqueo.get("recorrido")),

            "origenCombustible":
                origen_combustible,

            "tanqueos":
                numero(tanqueo.get("tanqueos")),

            "rendimientoReal":
                numero(rendimiento_real),

            "desviacionRendimiento":
                (
                    tanqueo.get("desviacion_porcentual")
                    if tanqueo
                    else None
                ),

            "estadoRendimiento":
                (
                    tanqueo.get("estado_rendimiento")
                    if tanqueo
                    else "SIN_DATOS"
                ),

            "alertaRendimiento":
                bool(tanqueo.get("alerta_rendimiento")),

            "eficienciaCombustible":
                numero(
                    eficiencia_combustible
                ),

            "litrosEstimados":
                numero(
                    galones * litros_por_galon
                    if origen_combustible == "ESTIMADO"
                    else 0
                ),

            "costoCombustible":
                numero(
                    costo_combustible
                ),

            "costoMantenimiento":
                numero(
                    costo_mantenimiento
                ),

            "disponibilidad":
                numero(disponibilidad),

            "eficiencia":
                numero(
                    eficiencia
                ),

            "estado":
                (
                    vehiculo.estado
                    or "OPERATIVO"
                )
        })

    # ========================================================
    # MAQUINARIA
    # ========================================================

    for maquina in maquinaria:

        horas = calcular_horas_maquinaria(
            maquina.id,
            fecha_inicio,
            fecha_fin
        )

        consumo_l_h = (
            obtener_consumo_maquinaria(
                maquina
            )
            or 6.0
        )

        esperado_h_gal = (
            litros_por_galon / consumo_l_h
            if consumo_l_h > 0
            else 0
        )

        tanqueo = tanqueo_por_activo.get(
            ("MAQUINARIA", maquina.id),
            {}
        )

        horas_tanqueo = numero(
            tanqueo.get("recorrido")
        )

        if horas <= 0 and horas_tanqueo > 0:

            horas = horas_tanqueo

        galones_reales = numero(
            tanqueo.get("total_galones")
        )

        costo_real = numero(
            tanqueo.get("total_costo")
        )

        rendimiento_real = tanqueo.get(
            "rendimiento"
        )

        if galones_reales > 0:

            galones = galones_reales

            costo_combustible = (
                costo_real
                if costo_real > 0
                else galones * PRECIO_DIESEL
            )

            origen_combustible = "TANQUEO"

        else:

            litros_estimados = horas * consumo_l_h

            galones = (
                litros_estimados
                / litros_por_galon
            )

            costo_combustible = (
                galones * PRECIO_DIESEL
            )

            origen_combustible = "ESTIMADO"

        rendimiento = (
            numero(rendimiento_real)
            if rendimiento_real not in (None, 0)
            else (
                horas / galones
                if galones > 0
                else 0
            )
        )

        mantenimientos = (
            MaquinariaMantenimiento.query
            .filter(
                MaquinariaMantenimiento.maquinaria_id
                == maquina.id,

                MaquinariaMantenimiento.fecha >= fecha_inicio,

                MaquinariaMantenimiento.fecha <= fecha_fin
            )
            .all()
        )

        costo_mantenimiento = sum(
            numero(m.costo)
            for m in mantenimientos
        )

        disponibilidad = (
            100
            if str(
                maquina.estado
            ).upper()
            in [
                "OPERATIVA",
                "OPERATIVO"
            ]
            else 0
        )

        if origen_combustible == "TANQUEO":

            eficiencia_combustible = (
                max(
                    0,
                    min(
                        100,
                        (
                            rendimiento
                            / esperado_h_gal
                        ) * 100
                    )
                )
                if (
                    esperado_h_gal > 0
                    and rendimiento > 0
                )
                else 0
            )

        else:

            eficiencia_combustible = (
                max(
                    0,
                    min(
                        100,
                        (
                            6.0
                            /
                            consumo_l_h
                        ) * 100
                    )
                )
                if consumo_l_h > 0
                else 0
            )

        costo_score = (
            100
            if costo_mantenimiento == 0
            else 50
        )

        eficiencia = (
            disponibilidad * 0.50
            +
            eficiencia_combustible * 0.30
            +
            costo_score * 0.20
        )

        resultado.append({

            "id":
                maquina.id,

            "nombre":
                maquina.codigo,

            "marca":
                maquina.marca
                or "",

            "tipo":
                (
                    maquina.tipo_maquinaria.nombre
                    if maquina.tipo_maquinaria
                    else "Maquinaria"
                ),

            "icono":
                "🚜",

            "uso":
                numero(horas),

            "unidad":
                "h",

            "consumo":
                numero(rendimiento),

            "unidadConsumo":
                "h/gal",

            "consumoPorcentaje":
                numero(
                    eficiencia_combustible
                ),

            "galones":
                numero(galones),

            "galonesReales":
                numero(galones_reales),

            "galonesUsados":
                numero(tanqueo.get("galones_usados")),

            "recorridoReal":
                numero(tanqueo.get("recorrido")),

            "origenCombustible":
                origen_combustible,

            "tanqueos":
                numero(tanqueo.get("tanqueos")),

            "rendimientoReal":
                numero(rendimiento_real),

            "desviacionRendimiento":
                (
                    tanqueo.get("desviacion_porcentual")
                    if tanqueo
                    else None
                ),

            "estadoRendimiento":
                (
                    tanqueo.get("estado_rendimiento")
                    if tanqueo
                    else "SIN_DATOS"
                ),

            "alertaRendimiento":
                bool(tanqueo.get("alerta_rendimiento")),

            "eficienciaCombustible":
                numero(
                    eficiencia_combustible
                ),

            "litrosEstimados":
                numero(
                    galones * litros_por_galon
                    if origen_combustible == "ESTIMADO"
                    else 0
                ),

            "costoCombustible":
                numero(
                    costo_combustible
                ),

            "costoMantenimiento":
                numero(
                    costo_mantenimiento
                ),

            "disponibilidad":
                numero(disponibilidad),

            "eficiencia":
                numero(
                    eficiencia
                ),

            "estado":
                (
                    maquina.estado
                    or "OPERATIVA"
                )
        })

    return resultado


# ============================================================
# RANKING
# ============================================================

def calcular_ranking(
    activos,
    indicador
):

    if not activos:

        return [], []

    # Los activos sin uso en el periodo no deben aparecer en el
    # ranking, porque su valor en cero distorsiona el resultado.
    activos_con_uso = [
        activo
        for activo in activos
        if (activo.get("uso") or 0) > 0
    ]

    if not activos_con_uso:
        return [], []

    activos = activos_con_uso

    indicador = (
        indicador
        or "EFICIENCIA"
    ).upper()

    # No mezclar km/galón con h/galón en el mismo ranking.
    if indicador == "COMBUSTIBLE":

        conteo_unidades = {}

        for activo in activos:

            unidad = activo.get("unidadConsumo")

            if unidad:
                conteo_unidades[unidad] = (
                    conteo_unidades.get(unidad, 0) + 1
                )

        if conteo_unidades:

            unidad_principal = max(
                conteo_unidades,
                key=conteo_unidades.get
            )

            activos = [
                activo
                for activo in activos
                if activo.get("unidadConsumo") == unidad_principal
            ]

    valores = []

    for activo in activos:

        if indicador == "COSTO":

            valor = (
                activo["costoMantenimiento"]
            )

        elif indicador == "COMBUSTIBLE":

            # Tanto km/gal como h/gal expresan rendimiento:
            # un valor más alto significa mejor desempeño.
            valor = activo["consumo"]

        elif indicador == "DISPONIBILIDAD":

            valor = (
                activo["disponibilidad"]
            )

        else:

            valor = (
                activo["eficiencia"]
            )

        valores.append(
            (
                activo,
                numero(valor)
            )
        )

    if indicador == "COSTO":

        valores.sort(
            key=lambda x: x[1]
        )

    else:

        valores.sort(
            key=lambda x: x[1],
            reverse=True
        )

    mejores = []

    for activo, valor in valores[:5]:

        mejores.append({

            "id":
                activo["id"],

            "nombre":
                activo["nombre"],

            "tipo":
                activo["tipo"],

            "icono":
                activo["icono"],

            "valor":
                numero(
                    activo["eficiencia"]
                    if indicador
                    == "EFICIENCIA"
                    else (
                        activo["disponibilidad"]
                        if indicador
                        == "DISPONIBILIDAD"
                        else valor
                    )
                )
        })

    peores = []

    for activo, valor in valores[-5:]:

        peores.append({

            "id":
                activo["id"],

            "nombre":
                activo["nombre"],

            "tipo":
                activo["tipo"],

            "icono":
                activo["icono"],

            "valor":
                numero(
                    activo["eficiencia"]
                    if indicador
                    == "EFICIENCIA"
                    else (
                        activo["disponibilidad"]
                        if indicador
                        == "DISPONIBILIDAD"
                        else valor
                    )
                )
        })

    peores.reverse()

    return mejores, peores


# ============================================================
# ÚLTIMAS ALERTAS
# ============================================================

def obtener_ultimas_alertas(
    vehiculos,
    maquinaria
):

    ids_v = [
        v.id
        for v in vehiculos
    ]

    ids_m = [
        m.id
        for m in maquinaria
    ]

    filtros = []

    if ids_v:

        filtros.append(
            Alerta.vehiculo_id.in_(
                ids_v
            )
        )

    if ids_m:

        filtros.append(
            Alerta.maquinaria_id.in_(
                ids_m
            )
        )

    if not filtros:

        return []

    alertas = (
        Alerta.query
        .filter(
            or_(*filtros)
        )
        .order_by(
            Alerta.fecha_evento.desc()
        )
        .limit(10)
        .all()
    )

    resultado = []

    for alerta in alertas:

        if alerta.vehiculo:

            activo = (
                alerta.vehiculo.placa
            )

        elif alerta.maquinaria:

            activo = (
                alerta.maquinaria.codigo
            )

        else:

            activo = "Sin activo"

        resultado.append({

            "id":
                alerta.id,

            "titulo":
                alerta.titulo
                or alerta.tipo
                or "Alerta",

            "descripcion":
                alerta.mensaje
                or "",

            "activo":
                activo,

            "fecha":
                (
                    alerta.fecha_evento.strftime(
                        "%d/%m/%Y %H:%M"
                    )
                    if alerta.fecha_evento
                    else ""
                ),

            "prioridad":
                alerta.prioridad,

            "estado":
                alerta.estado
        })

    return resultado


# ============================================================
# ENDPOINT PRINCIPAL
# ============================================================

@analitica_bp.route(
    "",
    methods=["GET"]
)
def obtener_analitica():

    try:

        fecha_inicio, fecha_fin, dias = (
            obtener_periodo()
        )

        tipo_activo, activo_id = (
            obtener_filtros()
        )

        activo_tipo = (
            request.args.get(
                "activo_tipo",
                ""
            )
            .strip()
            .upper()
        )

        if activo_tipo not in (
            "VEHICULO",
            "MAQUINARIA"
        ):
            activo_tipo = None

        # ----------------------------------------------------
        # ACTIVOS
        # ----------------------------------------------------

        vehiculos = obtener_vehiculos(
            tipo_activo,
            activo_id
        )

        maquinaria = obtener_maquinaria(
            tipo_activo,
            activo_id
        )

        # Un mismo id puede existir en vehículos y maquinaria.
        # El tipo enviado por el selector evita mezclar ambos.
        if activo_id is not None:

            if activo_tipo == "VEHICULO":

                maquinaria = []

            elif activo_tipo == "MAQUINARIA":

                vehiculos = []

        # ----------------------------------------------------
        # IDs
        # ----------------------------------------------------

        ids_vehiculos = [
            v.id
            for v in vehiculos
        ]

        ids_maquinaria = [
            m.id
            for m in maquinaria
        ]

        # ----------------------------------------------------
        # TANQUEOS REALES
        # ----------------------------------------------------

        metricas_tanqueo = obtener_metricas_tanqueo(
            tipo_activo,
            activo_id,
            fecha_inicio,
            fecha_fin,
            activo_tipo
        )

        resumen_tanqueo = (
            metricas_tanqueo.get("resumen", {})
            or {}
        )

        # ----------------------------------------------------
        # KM
        # ----------------------------------------------------

        km_por_vehiculo = {}

        for vehiculo in vehiculos:

            km_por_vehiculo[
                vehiculo.id
            ] = calcular_km_vehiculo(
                vehiculo.id,
                fecha_inicio,
                fecha_fin
            )

        km_recorridos = sum(
            km_por_vehiculo.values()
        )

        # ----------------------------------------------------
        # MANTENIMIENTOS
        # ----------------------------------------------------

        mantenimientos_vehiculos = (
            obtener_mantenimientos_vehiculos(
                ids_vehiculos,
                fecha_inicio,
                fecha_fin
            )
        )

        mantenimientos_maquinaria = (
            obtener_mantenimientos_maquinaria(
                ids_maquinaria,
                fecha_inicio,
                fecha_fin
            )
        )

        # ----------------------------------------------------
        # RENDIMIENTO
        # ----------------------------------------------------

        rendimiento = calcular_rendimiento(
            vehiculos,
            maquinaria,
            fecha_inicio,
            fecha_fin,
            metricas_tanqueo
        )

        # ----------------------------------------------------
        # COMBUSTIBLE
        # ----------------------------------------------------

        galones_vehiculos = sum(
            numero(
                activo.get("galones")
            )
            for activo in rendimiento
            if activo["unidad"] == "km"
        )

        galones_maquinaria = sum(
            numero(
                activo.get("galones")
            )
            for activo in rendimiento
            if activo["unidad"] == "h"
        )

        costo_combustible_vehiculos = sum(
            numero(
                activo["costoCombustible"]
            )
            for activo in rendimiento
            if activo["unidad"] == "km"
        )

        costo_combustible_maquinaria = sum(
            numero(
                activo["costoCombustible"]
            )
            for activo in rendimiento
            if activo["unidad"] == "h"
        )

        galones_totales = (
            galones_vehiculos
            +
            galones_maquinaria
        )

        costo_combustible = (
            costo_combustible_vehiculos
            +
            costo_combustible_maquinaria
        )

        # ----------------------------------------------------
        # CONSUMO PROMEDIO REAL
        #
        # Se expresa en km/galón para vehículos.
        # Si el filtro es solo maquinaria, se usa h/galón.
        # ----------------------------------------------------

        km_vehiculos = sum(
            activo["uso"]
            for activo in rendimiento
            if activo["unidad"] == "km"
        )

        horas_maquinaria = sum(
            activo["uso"]
            for activo in rendimiento
            if activo["unidad"] == "h"
        )

        # El indicador global de kilómetros debe usar el
        # mismo recorrido que se muestra en rendimiento.
        km_recorridos = numero(km_vehiculos)

        # Para el rendimiento real se usan únicamente los
        # galones consumidos entre lecturas, igual que en el
        # módulo de tanqueo. Así el indicador coincide.
        galones_usados_vehiculos = sum(
            numero(activo.get("galonesUsados"))
            for activo in rendimiento
            if (
                activo["unidad"] == "km"
                and activo.get("origenCombustible") == "TANQUEO"
            )
        )

        recorrido_real_vehiculos = sum(
            numero(activo.get("recorridoReal"))
            for activo in rendimiento
            if (
                activo["unidad"] == "km"
                and activo.get("origenCombustible") == "TANQUEO"
            )
        )

        galones_usados_maquinaria = sum(
            numero(activo.get("galonesUsados"))
            for activo in rendimiento
            if (
                activo["unidad"] == "h"
                and activo.get("origenCombustible") == "TANQUEO"
            )
        )

        recorrido_real_maquinaria = sum(
            numero(activo.get("recorridoReal"))
            for activo in rendimiento
            if (
                activo["unidad"] == "h"
                and activo.get("origenCombustible") == "TANQUEO"
            )
        )

        if (
            recorrido_real_vehiculos > 0
            and galones_usados_vehiculos > 0
        ):

            consumo_promedio = (
                recorrido_real_vehiculos
                /
                galones_usados_vehiculos
            )

            unidad_consumo_promedio = "km/gal"

        elif (
            recorrido_real_maquinaria > 0
            and galones_usados_maquinaria > 0
        ):

            consumo_promedio = (
                recorrido_real_maquinaria
                /
                galones_usados_maquinaria
            )

            unidad_consumo_promedio = "h/gal"

        elif km_vehiculos > 0 and galones_vehiculos > 0:

            consumo_promedio = (
                km_vehiculos
                /
                galones_vehiculos
            )

            unidad_consumo_promedio = "km/gal"

        elif horas_maquinaria > 0 and galones_maquinaria > 0:

            consumo_promedio = (
                horas_maquinaria
                /
                galones_maquinaria
            )

            unidad_consumo_promedio = "h/gal"

        else:

            consumo_promedio = 0
            unidad_consumo_promedio = "km/gal"

        # ----------------------------------------------------
        # EFICIENCIA COMBUSTIBLE GLOBAL
        # ----------------------------------------------------

        activos_eficiencia = [
            activo
            for activo in rendimiento
            if (activo["uso"] or 0) > 0
        ] or rendimiento

        peso_eficiencia = sum(
            (activo["uso"] or 1)
            for activo in activos_eficiencia
        )

        eficiencia_combustible = (
            sum(
                activo["eficienciaCombustible"]
                * (activo["uso"] or 1)
                for activo in activos_eficiencia
            )
            / peso_eficiencia
            if peso_eficiencia > 0
            else 0
        )

        # ----------------------------------------------------
        # COSTOS
        # ----------------------------------------------------

        costos = calcular_costos(
            mantenimientos_vehiculos,
            mantenimientos_maquinaria,
            costo_combustible_vehiculos,
            costo_combustible_maquinaria
        )

        # ----------------------------------------------------
        # MANTENIMIENTO
        # ----------------------------------------------------

        mantenimiento = (
            calcular_salud_mantenimiento(
                vehiculos,
                maquinaria,
                mantenimientos_vehiculos,
                mantenimientos_maquinaria
            )
        )

        # ----------------------------------------------------
        # ALERTAS
        # ----------------------------------------------------

        alertas_mantenimiento = (
            obtener_alertas_mantenimiento(
                fecha_inicio,
                fecha_fin,
                vehiculos,
                maquinaria
            )
        )

        # ----------------------------------------------------
        # ALERTAS ACTIVAS
        # ----------------------------------------------------

        filtros_alertas = []

        if ids_vehiculos:

            filtros_alertas.append(
                Alerta.vehiculo_id.in_(
                    ids_vehiculos
                )
            )

        if ids_maquinaria:

            filtros_alertas.append(
                Alerta.maquinaria_id.in_(
                    ids_maquinaria
                )
            )

        if filtros_alertas:

            alertas_activas_query = (
                Alerta.query
                .filter(
                    or_(*filtros_alertas),
                    Alerta.estado == "ACTIVA"
                )
            )

            alertas_activas = (
                alertas_activas_query.count()
            )

            alertas_criticas = (
                alertas_activas_query
                .filter(
                    Alerta.prioridad
                    == "CRITICA"
                )
                .count()
            )

        else:

            alertas_activas = 0
            alertas_criticas = 0

        # ----------------------------------------------------
        # OPERACIÓN
        # ----------------------------------------------------

        operacion = calcular_operacion(
            vehiculos,
            maquinaria,
            fecha_inicio,
            fecha_fin
        )

        # ----------------------------------------------------
        # INSPECCIONES
        # ----------------------------------------------------

        inspecciones = calcular_inspecciones(
            vehiculos,
            maquinaria,
            fecha_inicio,
            fecha_fin
        )

        # ----------------------------------------------------
        # DISPONIBILIDAD
        # ----------------------------------------------------

        activos_totales = (
            len(vehiculos)
            +
            len(maquinaria)
        )

        activos_operativos = sum(
            1
            for vehiculo in vehiculos
            if str(
                vehiculo.estado
            ).upper()
            == "OPERATIVO"
        )

        activos_operativos += sum(
            1
            for maquina in maquinaria
            if str(
                maquina.estado
            ).upper()
            == "OPERATIVA"
        )

        disponibilidad = (
            porcentaje(
                activos_operativos,
                activos_totales
            )
            if activos_totales
            else 0
        )

        # ----------------------------------------------------
        # CRECIMIENTO KM
        #
        # Comparamos contra el período anterior.
        # ----------------------------------------------------

        dias_periodo = (
            fecha_fin -
            fecha_inicio
        ).days + 1

        anterior_fin = (
            fecha_inicio -
            timedelta(days=1)
        )

        anterior_inicio = (
            anterior_fin -
            timedelta(days=dias_periodo - 1)
        )

        km_anterior = 0

        for vehiculo in vehiculos:

            km_anterior += (
                calcular_km_vehiculo(
                    vehiculo.id,
                    anterior_inicio,
                    anterior_fin
                )
            )

        crecimiento_km = 0

        if km_anterior > 0:

            crecimiento_km = (
                (
                    (
                        km_recorridos
                        -
                        km_anterior
                    )
                    /
                    km_anterior
                )
                * 100
            )

        # ----------------------------------------------------
        # EFICIENCIA GLOBAL
        # ----------------------------------------------------

        eficiencia_combustible = max(
            0,
            min(
                100,
                eficiencia_combustible
            )
        )

        # ----------------------------------------------------
        # RANKING
        # ----------------------------------------------------

        indicador_ranking = (
            request.args
            .get(
                "ranking",
                "EFICIENCIA"
            )
        )

        ranking_mejores, ranking_peores = (
            calcular_ranking(
                rendimiento,
                indicador_ranking
            )
        )

        # ----------------------------------------------------
        # CONSUMO PARA GRÁFICA
        # ----------------------------------------------------

        consumo_combustible = []

        for activo in rendimiento:

            if (activo.get("uso") or 0) <= 0:
                continue

            consumo_combustible.append({

                "id":
                    activo["id"],

                "nombre":
                    activo["nombre"],

                "consumo":
                    activo["consumo"],

                "unidad":
                    activo["unidadConsumo"],

                "porcentaje":
                    activo["consumoPorcentaje"]
            })

        # ----------------------------------------------------
        # RENTABILIDAD
        #
        # Actualmente NO existe un modelo de ingresos.
        # Por eso no inventamos ingresos.
        # ----------------------------------------------------

        rentabilidad = {

            "disponible":
                False,

            "ingresos":
                None,

            "costos":
                numero(
                    costos["costoTotal"]
                ),

            "utilidad":
                None,

            "porcentaje":
                None,

            "porcentajeCostos":
                100,

            "mensaje":
                "No existe actualmente una fuente de ingresos/facturación."
        }

        # ----------------------------------------------------
        # ÚLTIMAS ALERTAS
        # ----------------------------------------------------

        ultimas_alertas = (
            obtener_ultimas_alertas(
                vehiculos,
                maquinaria
            )
        )

        # ----------------------------------------------------
        # GRÁFICA KM
        # ----------------------------------------------------

        grafica_km = calcular_grafica_km(
            vehiculos,
            fecha_inicio,
            fecha_fin
        )

        # ----------------------------------------------------
        # ACTIVOS PARA SELECT ANGULAR
        # ----------------------------------------------------

        # El listado del selector debe conservar todos los activos
        # del tipo seleccionado, aunque la analítica esté filtrada
        # por un activo específico.
        activos = []

        vehiculos_selector = obtener_vehiculos(
            tipo_activo,
            None
        )

        maquinaria_selector = obtener_maquinaria(
            tipo_activo,
            None
        )

        for vehiculo in vehiculos_selector:

            activos.append({

                "id":
                    vehiculo.id,

                "nombre":
                    vehiculo.placa,

                "tipo":
                    "VEHICULO"
            })

        for maquina in maquinaria_selector:

            activos.append({

                "id":
                    maquina.id,

                "nombre":
                    maquina.codigo,

                "tipo":
                    "MAQUINARIA"
            })

        # ----------------------------------------------------
        # RESPUESTA
        # ----------------------------------------------------

        respuesta = {

            "periodo": {

                "dias":
                    dias,

                "inicio":
                    str(fecha_inicio),

                "fin":
                    str(fecha_fin)
            },

            "filtros": {

                "tipoActivo":
                    tipo_activo,

                "activoId":
                    activo_id
            },

            "activos":
                activos,

            "metricas": {

                "totalActivos":
                    activos_totales,

                "activosOperativos":
                    activos_operativos,

                "kmRecorridos":
                    numero(
                        km_recorridos
                    ),

                "crecimientoKm":
                    numero(
                        crecimiento_km
                    ),

                "consumoPromedio":
                    numero(
                        consumo_promedio
                    ),

                "unidadConsumoPromedio":
                    unidad_consumo_promedio,

                "eficienciaCombustible":
                    numero(
                        eficiencia_combustible
                    ),

                "galonesCombustible":
                    numero(
                        galones_totales
                    ),

                "litrosCombustible":
                    numero(
                        galones_totales
                        * 3.78541
                    ),

                "tanqueos":
                    resumen_tanqueo.get(
                        "tanqueos",
                        0
                    ),

                "precioGalonPromedio":
                    numero(
                        resumen_tanqueo.get(
                            "precio_galon_promedio"
                        )
                    ),

                "alertasRendimiento":
                    resumen_tanqueo.get(
                        "alertas_rendimiento",
                        0
                    ),

                "costoCombustible":
                    numero(
                        costo_combustible
                    ),

                "costoMantenimiento":
                    numero(
                        costos["mantenimiento"]
                    ),

                "mantenimientosPendientes":
                    mantenimiento[
                        "pendientes"
                    ],

                "disponibilidad":
                    numero(
                        disponibilidad
                    ),

                "alertasActivas":
                    alertas_activas,

                "alertasCriticas":
                    alertas_criticas
            },

            "consumoCombustible":
                consumo_combustible,

            "rendimientoActivos":
                rendimiento,

            "costos":
                costos,

            "mantenimiento":
                mantenimiento,

            "alertasMantenimiento":
                alertas_mantenimiento,

            "operacion":
                operacion,

            "rentabilidad":
                rentabilidad,

            "inspecciones":
                inspecciones,

            "rankingMejores":
                ranking_mejores,

            "rankingPeores":
                ranking_peores,

            "ultimasAlertas":
                ultimas_alertas,

            "graficaKm":
                grafica_km,

            "tanqueo":
                metricas_tanqueo,

            "combustible": {

                "tipoCalculo":
                    (
                        "TANQUEO"
                        if resumen_tanqueo.get(
                            "tanqueos",
                            0
                        ) > 0
                        else "ESTIMADO"
                    ),

                "fuente":
                    (
                        "Tanqueos registrados en el periodo"
                        if resumen_tanqueo.get(
                            "tanqueos",
                            0
                        ) > 0
                        else "Estimación según el tipo de activo"
                    ),

                "precioDiesel":
                    PRECIO_DIESEL,

                "precioGasolina":
                    PRECIO_GASOLINA,

                "galonesVehiculos":
                    numero(
                        galones_vehiculos
                    ),

                "galonesMaquinaria":
                    numero(
                        galones_maquinaria
                    ),

                "galonesTotales":
                    numero(
                        galones_totales
                    ),

                "litrosVehiculos":
                    numero(
                        galones_vehiculos
                        * 3.78541
                    ),

                "litrosMaquinaria":
                    numero(
                        galones_maquinaria
                        * 3.78541
                    ),

                "costoVehiculos":
                    numero(
                        costo_combustible_vehiculos
                    ),

                "costoMaquinaria":
                    numero(
                        costo_combustible_maquinaria
                    ),

                "costoTotal":
                    numero(
                        costo_combustible
                    ),

                "rendimientoPromedio":
                    resumen_tanqueo.get(
                        "rendimiento_promedio"
                    ),

                "precioGalonPromedio":
                    resumen_tanqueo.get(
                        "precio_galon_promedio"
                    ),

                "tanqueos":
                    resumen_tanqueo.get(
                        "tanqueos",
                        0
                    ),

                "alertasRendimiento":
                    resumen_tanqueo.get(
                        "alertas_rendimiento",
                        0
                    ),

                "toleranciaRendimiento":
                    resumen_tanqueo.get(
                        "tolerancia_rendimiento",
                        3
                    )
            }
        }

        return jsonify(respuesta), 200

    except Exception as error:

        db.session.rollback()

        print(
            "❌ ERROR ANALÍTICA:",
            error
        )

        import traceback

        traceback.print_exc()

        return jsonify({

            "error":
                "Error generando analítica",

            "detalle":
                str(error)

        }), 500