from flask import (
    Blueprint,
    request,
    jsonify,
    send_file,
    current_app
)

from flask_jwt_extended import jwt_required
from utils.auth import obtener_usuario_actual

from services.inspecciones_service import InspeccionService

from extensions import db

from werkzeug.utils import secure_filename

from datetime import datetime

import os
import uuid
import traceback

from io import BytesIO
from models import Inspeccion
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    Image
)

from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from reportlab.lib.units import cm

inspecciones_bp = Blueprint(
    "inspecciones",
    __name__
)

import traceback


@inspecciones_bp.route("/mis-activos", methods=["GET"])
@jwt_required()
def mis_activos_inspeccion():

    """
    Activos que el usuario puede inspeccionar.
    Los roles administrativos pueden tener varios asignados.
    """

    try:

        usuario = obtener_usuario_actual()
        usuario_id = usuario["id"]

        activos = InspeccionService.obtener_activos_usuario(
            usuario_id
        )

        return jsonify({
            "success": True,
            "data": activos
        })

    except Exception as e:

        traceback.print_exc()

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400


@inspecciones_bp.route("/mi-plantilla", methods=["GET"])
@jwt_required()
def mi_plantilla():

    try:

        usuario = obtener_usuario_actual()
        usuario_id = usuario["id"]

        # =====================================================
        # ACTIVO ELEGIDO (ADMINISTRADORES) O ASIGNADO (OPERADOR)
        # =====================================================

        tipo_activo = request.args.get("tipo_activo")
        activo_id = request.args.get("activo_id")

        if tipo_activo and activo_id:
            activo = InspeccionService.obtener_activo_usuario(
                usuario_id, tipo_activo, activo_id
            )
        else:
            activo = InspeccionService.obtener_activo_operador(
                usuario_id
            )

        activos_disponibles = InspeccionService.obtener_activos_usuario(
            usuario_id
        )

        # =====================================================
        # PLANTILLA CORRESPONDIENTE AL ACTIVO
        # =====================================================

        plantilla = InspeccionService.obtener_plantilla(
            activo["tipo"],
            activo["tipo_id"]
        )

        # =====================================================
        # INSPECCIÓN DEL DÍA
        # =====================================================

        inspeccion_hoy = InspeccionService.obtener_inspeccion_hoy(
            usuario_id,
            vehiculo_id=(
                activo["id"]
                if activo["tipo"] == "VEHICULO"
                else None
            ),
            maquinaria_id=(
                activo["id"]
                if activo["tipo"] == "MAQUINARIA"
                else None
            )
        )

        # =====================================================
        # LECTURA ACTUAL DEL ACTIVO
        # =====================================================

        lectura_actual = None

        if activo["tipo"] == "VEHICULO":

            lectura_actual = activo["activo"].km_actual

        elif activo["tipo"] == "MAQUINARIA":

            lectura_actual = activo["activo"].horometro_actual

        # =====================================================
        # LECTURA INICIAL SUGERIDA
        #
        # Si ya existe una lectura inicial en la inspección,
        # se conserva esa.
        #
        # Si todavía no existe, se propone la lectura actual
        # del vehículo o maquinaria.
        # =====================================================

        lectura_inicial_sugerida = lectura_actual

        if (
            inspeccion_hoy
            and inspeccion_hoy.contador_inicial is not None
        ):
            lectura_inicial_sugerida = (
                inspeccion_hoy.contador_inicial
            )

        # =====================================================
        # ESTADO DE LECTURA FINAL
        # =====================================================

        lectura_final_registrada = (
            inspeccion_hoy is not None
            and inspeccion_hoy.contador_final is not None
        )

        # =====================================================
        # RESPUESTA
        # =====================================================

        return jsonify({

            "success": True,

            # -------------------------------------------------
            # LECTURAS
            # -------------------------------------------------

            "lectura_actual": lectura_actual,

            "lectura_inicial_sugerida": (
                lectura_inicial_sugerida
            ),

            "lectura_final_registrada": (
                lectura_final_registrada
            ),

            # -------------------------------------------------
            # ESTADOS DE LA INSPECCIÓN
            # -------------------------------------------------

            "ya_realizada": (
                inspeccion_hoy is not None
                and inspeccion_hoy.estado == "FINALIZADA"
            ),

            "pendiente_cierre": (
                inspeccion_hoy is not None
                and inspeccion_hoy.estado == "PENDIENTE_CIERRE"
            ),

            "en_proceso": (
                inspeccion_hoy is not None
                and inspeccion_hoy.estado == "EN_PROCESO"
            ),

            "puede_reanudar": (
                inspeccion_hoy is not None
                and inspeccion_hoy.estado in [
                    "EN_PROCESO",
                    "PENDIENTE_CIERRE"
                ]
            ),

            # -------------------------------------------------
            # INSPECCIÓN
            # -------------------------------------------------

            "inspeccion_hoy": (
                inspeccion_hoy.to_dict()
                if inspeccion_hoy
                else None
            ),

            # -------------------------------------------------
            # ACTIVO ASIGNADO
            # -------------------------------------------------

            "activo": {

                "tipo": activo["tipo"],
                "id": activo["id"],
                "nombre": activo["nombre"],
                "tipo_id": activo["tipo_id"],

                # ---------------------------------------------
                # VEHÍCULO
                # ---------------------------------------------

                "vehiculo": {

                    "id": activo["activo"].id,
                    "placa": activo["activo"].placa,
                    "marca": activo["activo"].marca,
                    "modelo": activo["activo"].modelo,
                    "tipo": (
                        activo["activo"]
                        .tipo_vehiculo
                        .nombre
                    )

                }
                if activo["tipo"] == "VEHICULO"
                else None,

                # ---------------------------------------------
                # MAQUINARIA
                # ---------------------------------------------

                "maquinaria": {

                    "id": activo["activo"].id,
                    "codigo": activo["activo"].codigo,
                    "marca": activo["activo"].marca,
                    "modelo": activo["activo"].modelo

                }
                if activo["tipo"] == "MAQUINARIA"
                else None
            },

            # -------------------------------------------------
            # PLANTILLA
            # -------------------------------------------------

            "tipo_medicion": (
                "HOROMETRO"
                if activo["tipo"] == "MAQUINARIA"
                else (
                    "KILOMETRAJE"
                    if activo["tipo"] == "VEHICULO"
                    and plantilla.tipo_medicion != "NINGUNO"
                    else plantilla.tipo_medicion
                )
            ),

            "plantilla": plantilla.to_dict(),

            # -------------------------------------------------
            # ACTIVOS QUE PUEDE ELEGIR EL USUARIO
            # -------------------------------------------------

            "activos_disponibles": activos_disponibles

        })

    except Exception as e:

        traceback.print_exc()

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400
            
@inspecciones_bp.route("/iniciar", methods=["POST"])
@jwt_required()
def iniciar_inspeccion():

    try:

        usuario = obtener_usuario_actual()
        usuario_id = usuario["id"]

        data = request.get_json(silent=True) or {}

        inspeccion = InspeccionService.iniciar_inspeccion(
            usuario_id,
            tipo_activo=data.get("tipo_activo"),
            activo_id=data.get("activo_id"),
            consorcio_id=data.get("consorcio_id")
        )

        return jsonify({
            "success": True,
            "data": inspeccion.to_dict()
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400
        
        
        
@inspecciones_bp.route("/<int:inspeccion_id>", methods=["GET"])
@jwt_required()
def obtener_inspeccion(inspeccion_id):

    try:

        inspeccion = InspeccionService.obtener_inspeccion(
            inspeccion_id
        )

        return jsonify({

            "success": True,

            "data": {

                **inspeccion.to_dict(),

                "plantilla": inspeccion.plantilla.to_dict(),

                "respuestas": [
                    r.to_dict()
                    for r in inspeccion.respuestas
                ]

            }

        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 404
        
@inspecciones_bp.route(
    "/<int:inspeccion_id>/respuesta",
    methods=["POST"]
)
@jwt_required()
def guardar_respuesta(inspeccion_id):

    try:

        data = request.get_json()

        respuesta = InspeccionService.guardar_respuesta(
            inspeccion_id,
            data
        )

        return jsonify({
            "success": True,
            "data": respuesta.to_dict()
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400
        
@inspecciones_bp.route(
    "/respuesta/<int:respuesta_id>/foto",
    methods=["POST"]
)
@jwt_required()
def guardar_foto(respuesta_id):

    try:

        if "foto" not in request.files:
            return jsonify({
                "success": False,
                "message": "No se recibió ninguna fotografía."
            }), 400

        archivo = request.files["foto"]

        datos = request.form.to_dict()

        # =====================================
        # GUARDAR EL ARCHIVO
        # =====================================

        UPLOAD_FOLDER = "uploads/inspecciones"

        os.makedirs(UPLOAD_FOLDER, exist_ok=True)

        extension = archivo.filename.rsplit(".", 1)[1].lower()

        nombre = f"{uuid.uuid4().hex}.{extension}"

        ruta = os.path.join(
            UPLOAD_FOLDER,
            nombre
        )

        archivo.save(ruta)

# Guardar la ruta con barras normales
        datos["archivo"] = ruta.replace("\\", "/")
        datos["mime_type"] = archivo.mimetype
        datos["tamano_bytes"] = os.path.getsize(ruta)

        foto = InspeccionService.guardar_foto(
            respuesta_id,
            datos
        )

        return jsonify({
            "success": True,
            "data": foto.to_dict()
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400

@inspecciones_bp.route(
    "/<int:inspeccion_id>/finalizar",
    methods=["POST"]
)
@jwt_required()
def finalizar_inspeccion(inspeccion_id):

    try:

        resultado = InspeccionService.finalizar_inspeccion(
            inspeccion_id
        )

        return jsonify({
            "success": True,
            "data": resultado
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400

@inspecciones_bp.route("/plantillas", methods=["GET"])
@jwt_required()
def listar_plantillas():

    try:

        plantillas = InspeccionService.listar_plantillas()

        return jsonify([
            p.to_dict()
            for p in plantillas
        ])

    except Exception as e:

        return jsonify({
            "message": str(e)
        }), 400
        
@inspecciones_bp.route("/plantillas", methods=["POST"])
@jwt_required()
def crear_plantilla():

    try:

        plantilla = InspeccionService.crear_plantilla(
            request.get_json()
        )

        return jsonify(
            plantilla.to_dict()
        ), 201

    except Exception as e:

        return jsonify({
            "message": str(e)
        }), 400
        

@inspecciones_bp.route(
    "/plantillas/<int:id>",
    methods=["PUT"]
)
@jwt_required()
def actualizar_plantilla(id):

    try:

        plantilla = InspeccionService.actualizar_plantilla(
            id,
            request.get_json()
        )

        return jsonify(
            plantilla.to_dict()
        )

    except Exception as e:

        return jsonify({
            "message": str(e)
        }), 400
        
@inspecciones_bp.route(
    "/plantillas/<int:id>",
    methods=["DELETE"]
)
@jwt_required()
def eliminar_plantilla(id):

    try:

        InspeccionService.eliminar_plantilla(id)

        return jsonify({
            "success": True
        })

    except Exception as e:

        return jsonify({
            "message": str(e)
        }), 400
        


@inspecciones_bp.route("/plantillas/<int:plantilla_id>", methods=["GET"])
@jwt_required()
def obtener_plantilla(plantilla_id):

    try:

        plantilla = InspeccionService.obtener_plantilla_completa(
            plantilla_id
        )

        return jsonify({
            "success": True,
            "data": plantilla.to_dict()
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 404
        


@inspecciones_bp.route("/anomalias", methods=["POST"])
@jwt_required()
def reportar_anomalia():

    try:

        usuario = obtener_usuario_actual()
        print(usuario)
        print(type(usuario))
        anomalia = InspeccionService.reportar_anomalia(
            usuario["id"],
            request.get_json()
        )

        return jsonify({
            "success": True,
            "data": anomalia.to_dict()
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400
        


@inspecciones_bp.route(
    "/<int:inspeccion_id>/anomalias",
    methods=["GET"]
)
@jwt_required()
def obtener_anomalias(inspeccion_id):

    datos = InspeccionService.listar_anomalias(inspeccion_id)

    return jsonify({
        "success": True,
        "data": [
            a.to_dict()
            for a in datos
        ]
    })
    
    


@inspecciones_bp.route(
    "/anomalias/<int:id>/cerrar",
    methods=["PUT"]
)
@jwt_required()
def cerrar_anomalia(id):

    dato = InspeccionService.cerrar_anomalia(id)

    return jsonify({
        "success": True,
        "data": dato.to_dict()
    })
    
@inspecciones_bp.route(
    "/anomalias/<int:anomalia_id>/foto",
    methods=["POST"]
)
@jwt_required()
def subir_foto_anomalia(anomalia_id):

    try:

        archivo = request.files.get("foto")

        if not archivo:
            return jsonify({
                "success": False,
                "message": "No se recibió ninguna foto."
            }), 400

        foto = InspeccionService.subir_foto_anomalia(
            anomalia_id,
            archivo
        )

        return jsonify({
            "success": True,
            "data": foto.to_dict()
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 500
        
 
# ==========================================================
# PDF INDIVIDUAL DE UNA INSPECCIÓN
# ==========================================================

@inspecciones_bp.route(
    "/<int:inspeccion_id>/pdf",
    methods=["GET"]
)
@jwt_required()
def descargar_pdf(inspeccion_id):

    pdf = InspeccionService.descargar_pdf(inspeccion_id)

    return send_file(
        pdf,
        download_name=f"INSPECCION_{inspeccion_id}.pdf",
        as_attachment=True,
        mimetype="application/pdf"
    )


# ==========================================================
# LISTADO ADMIN
# ==========================================================

@inspecciones_bp.route(
    "/admin/listar",
    methods=["GET"]
)
@jwt_required()
def listar_inspecciones_admin():

    try:

        fecha_inicio = request.args.get("fecha_inicio")
        fecha_fin = request.args.get("fecha_fin")
        vehiculo_id = request.args.get("vehiculo_id")
        maquinaria_id = request.args.get("maquinaria_id")
        usuario_id = request.args.get("usuario_id")
        estado = request.args.get("estado")

        inspecciones = InspeccionService.listar_inspecciones(
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            vehiculo_id=vehiculo_id,
            maquinaria_id=maquinaria_id,
            usuario_id=usuario_id,
            estado=estado
        )

        return jsonify({
            "success": True,
            "data": [
                i.to_dict()
                for i in inspecciones
            ]
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 400


# ==========================================================
# REPORTE RESUMEN DEL MES
# ==========================================================

@inspecciones_bp.route(
    "/reporte-preoperacionales/pdf",
    methods=["GET"]
)
@jwt_required()
def reporte_preoperacionales():

    mes = int(request.args.get("mes"))
    anio = int(request.args.get("anio"))

    vehiculo_id = request.args.get("vehiculo_id")
    maquinaria_id = request.args.get("maquinaria_id")

    pdf = InspeccionService.descargar_reporte_preoperacionales(
        mes,
        anio,
        vehiculo_id,
        maquinaria_id
    )

    return send_file(
        pdf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"RESUMEN_PREOPERACIONALES_{mes}_{anio}.pdf"
    )


# ==========================================================
# LIBRO DETALLADO
# ==========================================================

@jwt_required()
@inspecciones_bp.route(
    "/reporte-preoperacionales-detalle/pdf",
    methods=["GET"]
)
def libro_preoperacionales():

    try:

        # =====================================================
        # PARÁMETROS
        # =====================================================

        mes = request.args.get(
            "mes",
            type=int
        )

        anio = request.args.get(
            "anio",
            type=int
        )

        vehiculo_id = request.args.get(
            "vehiculo_id",
            type=int
        )

        maquinaria_id = request.args.get(
            "maquinaria_id",
            type=int
        )

        print("\n========================================")
        print("REPORTE PREOPERACIONALES")
        print("========================================")
        print("Mes:", mes)
        print("Año:", anio)
        print("Vehículo:", vehiculo_id)
        print("Maquinaria:", maquinaria_id)

        # =====================================================
        # VALIDAR MES
        # =====================================================

        if not mes:

            return jsonify({
                "success": False,
                "error": "MES_REQUERIDO",
                "message": "Debe seleccionar un mes."
            }), 400

        # =====================================================
        # VALIDAR AÑO
        # =====================================================

        if not anio:

            return jsonify({
                "success": False,
                "error": "ANIO_REQUERIDO",
                "message": "Debe seleccionar un año."
            }), 400

        # =====================================================
        # VALIDAR ACTIVO
        # =====================================================

        if not vehiculo_id and not maquinaria_id:

            return jsonify({
                "success": False,
                "error": "ACTIVO_REQUERIDO",
                "message": (
                    "Debe seleccionar un vehículo "
                    "o una maquinaria para generar "
                    "el libro de preoperacionales."
                )
            }), 400

        # =====================================================
        # GENERAR PDF
        # =====================================================

        pdf = InspeccionService.descargar_libro_preoperacionales(

            vehiculo_id=vehiculo_id,

            anio=anio,

            mes=mes

        )

        # =====================================================
        # RESPUESTA
        # =====================================================

        return send_file(

            pdf,

            mimetype="application/pdf",

            as_attachment=True,

            download_name=(
                f"LIBRO_PREOPERACIONAL_"
                f"{anio}_{mes:02d}.pdf"
            )

        )

    except Exception as e:

        import traceback

        print("\n========================================")
        print("ERROR GENERANDO REPORTE")
        print("========================================")

        print(str(e))

        traceback.print_exc()

        return jsonify({

            "success": False,

            "error": "ERROR_REPORTE_PREOPERACIONAL",

            "message": (
                "No fue posible generar el "
                "reporte de preoperacionales."
            ),

            "detalle": str(e)

        }), 400


# ==========================================================
# LIBRO EXCEL
# ==========================================================

@inspecciones_bp.route(
    "/reporte-preoperacionales/excel",
    methods=["GET"]
)
@jwt_required()
def reporte_excel():

    mes = int(request.args.get("mes"))
    anio = int(request.args.get("anio"))

    vehiculo_id = request.args.get("vehiculo_id")
    maquinaria_id = request.args.get("maquinaria_id")

    excel = InspeccionService.descargar_excel_preoperacionales(
        mes,
        anio,
        vehiculo_id,
        maquinaria_id
    )

    return send_file(
        excel,
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        download_name=f"PREOPERACIONALES_{mes}_{anio}.xlsx"
    )
    
 
 

@inspecciones_bp.route(
    "/<int:inspeccion_id>/lectura-inicial",
    methods=["POST"]
)
@jwt_required()
def guardar_lectura_inicial(inspeccion_id):

    try:

        lectura = request.form.get("lectura")

        archivo = request.files.get("foto")

        if not lectura:
            return jsonify({
                "success": False,
                "message": "Debe ingresar la lectura inicial."
            }), 400

        if not archivo:
            return jsonify({
                "success": False,
                "message": "Debe adjuntar la fotografía de la lectura inicial."
            }), 400

        # ==============================================
        # VALIDAR EXTENSIÓN
        # ==============================================

        extension = ""

        if archivo.filename and "." in archivo.filename:
            extension = archivo.filename.rsplit(
                ".", 1
            )[1].lower()

        extensiones_permitidas = {
            "jpg",
            "jpeg",
            "png",
            "webp"
        }

        if extension not in extensiones_permitidas:

            return jsonify({
                "success": False,
                "message": "Formato de imagen no permitido."
            }), 400

        # ==============================================
        # CREAR CARPETA
        # ==============================================

        carpeta = os.path.join(
            "uploads",
            "inspecciones",
            str(inspeccion_id)
        )

        os.makedirs(
            carpeta,
            exist_ok=True
        )

        # ==============================================
        # NOMBRE
        # ==============================================

        nombre = (
            f"lectura_inicial_"
            f"{uuid.uuid4().hex}."
            f"{extension}"
        )

        ruta = os.path.join(
            carpeta,
            nombre
        )

        archivo.save(ruta)

        ruta_bd = ruta.replace("\\", "/")

        # ==============================================
        # GUARDAR
        # ==============================================

        data = {

            "lectura": lectura,

            "foto": ruta_bd

        }

        inspeccion = (
            InspeccionService
            .guardar_lectura_inicial(
                inspeccion_id,
                data
            )
        )

        return jsonify({

            "success": True,

            "message": (
                "Lectura inicial registrada correctamente."
            ),

            "data": inspeccion.to_dict()

        })

    except Exception as e:

        return jsonify({

            "success": False,
            "message": str(e)

        }), 400
    
    
@inspecciones_bp.route(
    "/<int:inspeccion_id>/lectura-final",
    methods=["POST"]
)
@jwt_required()
def guardar_lectura_final(inspeccion_id):

    try:

        # ==================================================
        # DATOS DEL FORMULARIO
        # ==================================================

        lectura = request.form.get("lectura")

        tratamiento_datos_aceptado = (
            request.form.get("tratamiento_datos_aceptado", "false").lower()
            == "true"
        )

        confirma_firma = (
            request.form.get("confirma_firma", "false").lower()
            == "true"
        )

        # ==================================================
        # ARCHIVOS
        # ==================================================

        archivo = request.files.get("foto")
        firma = request.files.get("firma")

        # ==================================================
        # VALIDAR LECTURA
        # ==================================================

        if not lectura:

            return jsonify({
                "success": False,
                "message": "Debe ingresar la lectura final."
            }), 400

        # ==================================================
        # VALIDAR FOTO
        # ==================================================

        if not archivo:

            return jsonify({
                "success": False,
                "message": (
                    "Debe adjuntar la fotografía "
                    "de la lectura final."
                )
            }), 400

        # ==================================================
        # VALIDAR FIRMA
        # ==================================================

        if not firma:

            return jsonify({
                "success": False,
                "message": (
                    "Debe adjuntar la firma "
                    "del operador."
                )
            }), 400

        # ==================================================
        # VALIDAR EXTENSIÓN DE FOTO
        # ==================================================

        extension = ""

        if archivo.filename and "." in archivo.filename:

            extension = (
                archivo.filename
                .rsplit(".", 1)[1]
                .lower()
            )

        extensiones_permitidas = {
            "jpg",
            "jpeg",
            "png",
            "webp"
        }

        if extension not in extensiones_permitidas:

            return jsonify({
                "success": False,
                "message": "Formato de imagen no permitido."
            }), 400

        # ==================================================
        # VALIDAR EXTENSIÓN DE FIRMA
        # ==================================================

        extension_firma = ""

        if firma.filename and "." in firma.filename:

            extension_firma = (
                firma.filename
                .rsplit(".", 1)[1]
                .lower()
            )

        if extension_firma not in {
            "jpg",
            "jpeg",
            "png",
            "webp"
        }:

            return jsonify({
                "success": False,
                "message": (
                    "Formato de firma no permitido."
                )
            }), 400

        # ==================================================
        # CARPETA DE LA INSPECCIÓN
        # ==================================================

        carpeta = os.path.join(
            "uploads",
            "inspecciones",
            str(inspeccion_id)
        )

        os.makedirs(
            carpeta,
            exist_ok=True
        )

        # ==================================================
        # GUARDAR FOTO DE LECTURA FINAL
        # ==================================================

        nombre = (
            f"lectura_final_"
            f"{uuid.uuid4().hex}."
            f"{extension}"
        )

        ruta = os.path.join(
            carpeta,
            nombre
        )

        archivo.save(ruta)

        ruta_bd = ruta.replace("\\", "/")

        # ==================================================
        # DATA
        # ==================================================

        data = {
            "lectura": lectura,
            "foto": ruta_bd
        }

        # ==================================================
        # GUARDAR INSPECCIÓN
        # ==================================================

        inspeccion = (
            InspeccionService
            .guardar_lectura_final(
                inspeccion_id,
                data,
                firma=firma,
                tratamiento_datos_aceptado=(
                    tratamiento_datos_aceptado
                ),
                confirma_firma=(
                    confirma_firma
                )
            )
        )

        # ==================================================
        # RESPUESTA
        # ==================================================

        return jsonify({

            "success": True,

            "message": (
                "Inspección finalizada correctamente."
            ),

            "data": inspeccion.to_dict()

        })

    except Exception as e:

        return jsonify({

            "success": False,

            "message": str(e)

        }), 400    
        
# ==========================================================
# REPORTE SEMANAL PREOPERACIONAL
# ==========================================================

@inspecciones_bp.route(
    "/reportes/preoperacionales/semanal",
    methods=["POST"]
)
@jwt_required()
def reporte_preoperacionales_semanal():

    try:

        data = request.get_json() or {}

        tipo_activo = data.get("tipo_activo")
        activo_id = data.get("activo_id")
        fecha = data.get("fecha")

        # ==================================================
        # VALIDAR TIPO DE ACTIVO
        # ==================================================

        if not tipo_activo:

            return jsonify({
                "success": False,
                "message": "Debe indicar el tipo de activo."
            }), 400

        tipo_activo = tipo_activo.upper()

        if tipo_activo not in [
            "VEHICULO",
            "MAQUINARIA"
        ]:

            return jsonify({
                "success": False,
                "message": (
                    "El tipo de activo debe ser "
                    "VEHICULO o MAQUINARIA."
                )
            }), 400

        # ==================================================
        # VALIDAR ACTIVO
        # ==================================================

        if not activo_id:

            return jsonify({
                "success": False,
                "message": "Debe seleccionar un activo."
            }), 400

        try:

            activo_id = int(activo_id)

        except (ValueError, TypeError):

            return jsonify({
                "success": False,
                "message": "El ID del activo no es válido."
            }), 400

        # ==================================================
        # VALIDAR FECHA
        # ==================================================

        if not fecha:

            return jsonify({
                "success": False,
                "message": "Debe seleccionar una fecha."
            }), 400

        try:

            fecha = datetime.strptime(
                fecha,
                "%Y-%m-%d"
            ).date()

        except ValueError:

            return jsonify({
                "success": False,
                "message": (
                    "La fecha debe tener formato "
                    "YYYY-MM-DD."
                )
            }), 400

        # ==================================================
        # GENERAR REPORTE
        # ==================================================

        pdf = InspeccionService.descargar_libro_preoperacionales_semanal(
            fecha_referencia=fecha,
            vehiculo_id=activo_id if tipo_activo == "VEHICULO" else None,
            maquinaria_id=activo_id if tipo_activo == "MAQUINARIA" else None,
        )

        # ==================================================
        # NOMBRE ARCHIVO
        # ==================================================

        nombre_archivo = (
            "REPORTE_SEMANAL_PREOPERACIONAL_"
            f"{tipo_activo}_"
            f"{activo_id}_"
            f"{fecha.strftime('%Y-%m-%d')}.pdf"
        )

        return send_file(
            pdf,
            as_attachment=True,
            mimetype="application/pdf",
            download_name=nombre_archivo
        )

    except Exception as e:

        current_app.logger.exception(
            "Error generando reporte semanal"
        )

        return jsonify({
            "success": False,
            "message": str(e)
        }), 500
        
        

# ==========================================================
# ENDPOINTS MÓVILES - OFFLINE / SINCRONIZACIÓN
# ==========================================================

@inspecciones_bp.route(
    "/movil/configuracion",
    methods=["GET"]
)
@jwt_required()
def configuracion_movil():

    try:
        usuario = obtener_usuario_actual()
        usuario_id = usuario["id"]

        data = InspeccionService.obtener_configuracion_movil(
            usuario_id
        )

        return jsonify({
            "success": True,
            "data": data
        }), 200

    except Exception:
        current_app.logger.exception(
            "Error obteniendo configuración móvil"
        )

        return jsonify({
            "success": False,
            "message": (
                "No fue posible obtener la configuración móvil."
            )
        }), 500  



# ==========================================================
# SINCRONIZAR INSPECCIÓN MÓVIL
# ==========================================================

@inspecciones_bp.route(
    "/movil/sincronizar",
    methods=["POST"]
)
@jwt_required()
def sincronizar_movil():

    try:
        import json

        usuario = obtener_usuario_actual()

        payload = request.form.get("payload")

        if not payload:
            return jsonify({
                "success": False,
                "message": (
                    "Falta el campo payload de sincronización."
                )
            }), 400

        try:
            data = json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            return jsonify({
                "success": False,
                "message": "El payload JSON no es válido."
            }), 400

        if not isinstance(data, dict):
            return jsonify({
                "success": False,
                "message": "El payload debe ser un objeto JSON."
            }), 400

        resultado = InspeccionService.sincronizar_movil(
            usuario_id=usuario["id"],
            data=data,
            archivos=request.files
        )

        return jsonify({
            "success": True,
            "data": resultado
        }), 200

    except ValueError as e:
        return jsonify({
            "success": False,
            "message": str(e)
        }), 400

    except Exception:
        current_app.logger.exception(
            "Error sincronizando inspección móvil"
        )

        return jsonify({
            "success": False,
            "message": (
                "No fue posible sincronizar la inspección."
            )
        }), 500
        
        

# ==========================================================
# CONSULTAR ESTADO DE SINCRONIZACIÓN
# ==========================================================

@inspecciones_bp.route(
    "/movil/sincronizacion/<string:uuid_sync>",
    methods=["GET"]
)
@jwt_required()
def consultar_sincronizacion(uuid_sync):

    try:
        usuario = obtener_usuario_actual()

        inspeccion = (
            InspeccionService.obtener_por_uuid_sync(
                uuid_sync
            )
        )

        if inspeccion is None:
            return jsonify({
                "success": True,
                "data": {
                    "existe": False,
                    "uuid_sync": uuid_sync
                }
            }), 200

        if inspeccion.usuario_id != usuario["id"]:
            return jsonify({
                "success": False,
                "message": (
                    "No tiene permiso para consultar "
                    "esta inspección."
                )
            }), 403

        return jsonify({
            "success": True,
            "data": {
                "existe": True,
                "uuid_sync": inspeccion.uuid_sync,
                "id": inspeccion.id,
                "estado": inspeccion.estado,
                "origen": inspeccion.origen
            }
        }), 200

    except Exception:
        current_app.logger.exception(
            "Error consultando sincronización móvil"
        )

        return jsonify({
            "success": False,
            "message": (
                "No fue posible consultar la sincronización."
            )
        }), 500
        


# ==========================================================
# SINCRONIZAR ANOMALÍA MÓVIL INDEPENDIENTEMENTE
# ==========================================================

@inspecciones_bp.route(
    "/movil/anomalias/sincronizar",
    methods=["POST"],
)
@jwt_required()
def sincronizar_anomalia_movil():
    import json

    try:
        usuario = obtener_usuario_actual()

        payload = request.form.get("payload")

        if not payload:
            return jsonify({
                "success": False,
                "message": "Falta el campo payload de sincronización.",
            }), 400

        try:
            data = json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            return jsonify({
                "success": False,
                "message": "El payload JSON no es válido.",
            }), 400

        if not isinstance(data, dict):
            return jsonify({
                "success": False,
                "message": "El payload debe ser un objeto JSON.",
            }), 400

        resultado = InspeccionService.sincronizar_anomalia_movil(
            usuario_id=usuario["id"],
            data=data,
            archivos=request.files,
        )

        return jsonify({
            "success": True,
            "data": resultado,
        }), 200

    except ValueError as e:
        return jsonify({
            "success": False,
            "message": str(e),
        }), 400

    except Exception:
        current_app.logger.exception(
            "Error sincronizando anomalía móvil"
        )

        return jsonify({
            "success": False,
            "message": "No fue posible sincronizar la anomalía.",
        }), 500

# ==========================================================
# HISTORIAL DE INSPECCIONES MÓVILES
# ==========================================================

@inspecciones_bp.route(
    "/movil/historial",
    methods=["GET"]
)
@jwt_required()
def historial_movil():
    try:
        from sqlalchemy.orm import joinedload, selectinload

        usuario = obtener_usuario_actual()
        usuario_id = usuario["id"]

        inspecciones = (
            Inspeccion.query
            .options(
                joinedload(Inspeccion.vehiculo),
                joinedload(Inspeccion.maquinaria),
                joinedload(Inspeccion.plantilla),
                selectinload(Inspeccion.respuestas),
            )
            .filter(
                Inspeccion.usuario_id == usuario_id
            )
            .order_by(
                Inspeccion.hora_inicio.desc(),
                Inspeccion.id.desc()
            )
            .all()
        )

        return jsonify({
            "success": True,
            "data": {
                "inspecciones": [
                    inspeccion.to_dict()
                    for inspeccion in inspecciones
                ],
                "total": len(inspecciones),
            }
        }), 200

    except Exception:
        current_app.logger.exception(
            "Error obteniendo historial móvil"
        )

        return jsonify({
            "success": False,
            "message": (
                "No fue posible obtener el historial de inspecciones."
            )
        }), 500