# -*- coding: utf-8 -*-
"""
Importador maestro de parametrizacion para IntelliFleet.

Procesa la plantilla `Plantilla_Parametrizacion_IntelliFleet.xlsx` de forma
transaccional e idempotente:

1. Valida TODAS las hojas antes de escribir.
2. Si hay errores, no guarda nada y devuelve el detalle.
3. Si todo esta bien, crea o actualiza catalogos, usuarios, vehiculos,
   documentos, planes de mantenimiento, maquinaria, asociaciones,
   asignaciones y campos especiales.

La empresa no se registra en este archivo: cada despliegue ya es una
instalacion independiente.

Uso desde Python:

    from services.importador_parametrizacion_service import importar_parametrizacion_service
    resultado = importar_parametrizacion_service(archivo, simular=False)

Uso desde la API:

    POST /api/importador/parametrizacion  (multipart/form-data, campo file)
    POST /api/importador/parametrizacion?validar=1
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import func

from extensions import db
from models import (
    ActivoOperador,
    AsociacionVehiculo,
    DocumentoTipo,
    Maquinaria,
    MaquinariaDocumento,
    MaquinariaPlanItem,
    PlanItem,
    Rol,
    SistemaVehiculo,
    TipoMaquinaria,
    TipoOperador,
    TipoVehiculo,
    TipoVehiculoCampo,
    Usuario,
    UsuarioDocumento,
    UsuarioDocumentoTipo,
    Vehiculo,
    VehiculoCampoValor,
    VehiculoDocumento,
    VehiculoPlanItem,
)
from services.auditoria_service import registrar_movimiento


# ===========================================================================
# HOJAS DE LA PLANTILLA
# ===========================================================================

HOJAS = {
    "INSTRUCCIONES": "00_INSTRUCCIONES",
    "RESUMEN": "01_RESUMEN",
    "TIPOS_VEHICULO": "02_TIPOS_VEHICULO",
    "TIPOS_MAQUINARIA": "03_TIPOS_MAQUINARIA",
    "SISTEMAS": "04_SISTEMAS",
    "TIPOS_OPERADOR": "05_TIPOS_OPERADOR",
    "DOCS_VEHICULO_TIPO": "06_DOCS_VEHICULO_TIPO",
    "DOCS_USUARIO_TIPO": "07_DOCS_USUARIO_TIPO",
    "USUARIOS": "08_USUARIOS",
    "VEHICULOS": "09_VEHICULOS",
    "DOCUMENTOS_VEHICULO": "10_DOCUMENTOS_VEHICULO",
    "PLAN_ITEMS": "11_PLAN_ITEMS",
    "PLAN_VEHICULOS": "12_PLAN_VEHICULOS",
    "MAQUINARIA": "13_MAQUINARIA",
    "DOCUMENTOS_MAQUINARIA": "14_DOCUMENTOS_MAQUINARIA",
    "PLAN_MAQUINARIA": "15_PLAN_MAQUINARIA",
    "ASOCIACIONES": "16_ASOCIACIONES",
    "ASIGNACIONES": "17_ASIGNACIONES",
    "DOCUMENTOS_USUARIO": "18_DOCUMENTOS_USUARIO",
    "CAMPOS_ESPECIALES": "19_CAMPOS_ESPECIALES",
}

HOJAS_DATOS = {
    key: value
    for key, value in HOJAS.items()
    if key
    not in {
        "INSTRUCCIONES",
        "RESUMEN",
    }
}

ESTADOS_VEHICULO = {"OPERATIVO", "TALLER", "INACTIVO"}
ESTADOS_MAQUINARIA = {"OPERATIVA", "TALLER", "INACTIVA"}
TIPOS_MANTENIMIENTO = {"PREVENTIVO", "INSPECCION", "CORRECTIVO"}
TIPOS_CONTROL = {"KM", "DIAS", "HORAS"}
ROLES_ADMIN = {"admin", "administrador", "supervisor"}


# ===========================================================================
# UTILIDADES DE TEXTO Y CELDAS
# ===========================================================================

def _sin_acentos(valor: str) -> str:
    return (
        unicodedata.normalize("NFKD", str(valor))
        .encode("ascii", "ignore")
        .decode("utf-8")
    )


def _norm(valor) -> str:
    """Normaliza para comparar: mayusculas, sin acentos, espacios simples."""
    if valor is None:
        return ""
    return " ".join(_sin_acentos(valor).upper().split())


def _clave_columna(valor) -> str:
    """Convierte un encabezado en una clave: 'NOMBRE_COLUMNA *' -> 'NOMBRE_COLUMNA'."""
    texto = _sin_acentos(valor or "").upper()
    texto = re.sub(r"[^A-Z0-9]+", "_", texto).strip("_")
    return texto


def _texto(valor):
    if valor is None:
        return None
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    texto = str(valor).strip()
    return texto or None


def _texto_upper(valor):
    texto = _texto(valor)
    return texto.upper() if texto else None


def _vacio(valor) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip())


def _booleano(valor, defecto=True):
    if _vacio(valor):
        return defecto
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return bool(valor)
    texto = _norm(valor)
    if texto in {"SI", "S", "X", "1", "TRUE", "VERDADERO", "YES", "Y"}:
        return True
    if texto in {"NO", "N", "0", "FALSE", "FALSO", "NO APLICA", "NA"}:
        return False
    return defecto


def _fecha(valor, obligatoria=False):
    if _vacio(valor):
        if obligatoria:
            raise ValueError("fecha obligatoria")
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    formatos = (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%y",
        "%Y-%m-%d %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
    )
    for formato in formatos:
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    # Numero de serie de Excel sin formato de fecha.
    try:
        numero = float(texto)
        if 20000 < numero < 80000:
            from openpyxl.utils.datetime import from_excel

            return from_excel(numero).date()
    except (TypeError, ValueError, OverflowError):
        pass
    raise ValueError(f"fecha invalida: {valor}")


def _fecha_hora(valor, obligatoria=False):
    if _vacio(valor):
        if obligatoria:
            raise ValueError("fecha obligatoria")
        return None
    if isinstance(valor, datetime):
        return valor
    if isinstance(valor, date):
        return datetime.combine(valor, time.min)
    fecha = _fecha(valor, obligatoria=True)
    return datetime.combine(fecha, time.min)


def _entero(valor, obligatorio=False, defecto=None):
    if _vacio(valor):
        if obligatorio:
            raise ValueError("numero obligatorio")
        return defecto
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, (int, float)):
        return int(valor)
    texto = str(valor).strip()
    # Acepta 120.000 / 120,000 / 120000
    limpio = re.sub(r"[^0-9\-]", "", texto)
    if limpio in {"", "-"}:
        raise ValueError(f"numero invalido: {valor}")
    return int(limpio)


def _decimal(valor, obligatorio=False, defecto=None):
    if _vacio(valor):
        if obligatorio:
            raise ValueError("numero obligatorio")
        return defecto
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip().replace(" ", "")
    if "," in texto and "." in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        raise ValueError(f"numero invalido: {valor}")


def _leer_hoja(wb, nombre):
    """Devuelve [(fila, {COLUMNA: valor})] y valida encabezados duplicados."""
    if nombre not in wb.sheetnames:
        return [], []

    ws = wb[nombre]
    encabezados = []
    for celda in ws[1]:
        clave = _clave_columna(celda.value)
        encabezados.append(clave)

    vistos = {}
    for indice, clave in enumerate(encabezados):
        if not clave:
            continue
        if clave in vistos:
            raise ValueError(
                f"La hoja {nombre} tiene la columna repetida '{clave}'."
            )
        vistos[clave] = indice

    filas = []
    for numero, valores in enumerate(
        ws.iter_rows(min_row=2, values_only=True), start=2
    ):
        datos = {}
        for indice, clave in enumerate(encabezados):
            if not clave:
                continue
            if indice < len(valores):
                datos[clave] = valores[indice]

        if all(_vacio(valor) for valor in datos.values()):
            continue

        filas.append((numero, datos))

    return encabezados, filas


def _cargar_workbook(archivo):
    if hasattr(archivo, "read"):
        contenido = archivo.read()
        if hasattr(archivo, "seek"):
            try:
                archivo.seek(0)
            except Exception:
                pass
        return load_workbook(BytesIO(contenido), data_only=True)
    return load_workbook(Path(archivo), data_only=True)


# ===========================================================================
# RESULTADO
# ===========================================================================

class Resultado:
    def __init__(self):
        self.errores = []
        self.advertencias = []
        self.resumen = {}
        self.simulado = False

    def error(self, hoja, fila, columna, mensaje):
        self.errores.append(
            {
                "hoja": hoja,
                "fila": fila,
                "columna": columna,
                "mensaje": str(mensaje),
            }
        )

    def advertir(self, hoja, fila, mensaje):
        self.advertencias.append(
            {"hoja": hoja, "fila": fila, "mensaje": str(mensaje)}
        )

    def contar(self, clave, creados=0, actualizados=0):
        actual = self.resumen.setdefault(
            clave, {"creados": 0, "actualizados": 0}
        )
        actual["creados"] += creados
        actual["actualizados"] += actualizados

    def to_dict(self):
        return {
            "ok": not self.errores,
            "simulado": self.simulado,
            "errores": self.errores,
            "advertencias": self.advertencias,
            "resumen": self.resumen,
            "total_errores": len(self.errores),
            "total_advertencias": len(self.advertencias),
        }


# ===========================================================================
# VALIDADOR / IMPORTADOR
# ===========================================================================

class ImportadorParametrizacion:
    def __init__(self, wb):
        self.wb = wb
        self.r = Resultado()

        self.datos = {}
        self.encabezados = {}

        # Catalogos existentes en base de datos
        self.db_tipos_vehiculo = {}
        self.db_tipos_maquinaria = {}
        self.db_sistemas = {}
        self.db_tipos_operador = {}
        self.db_docs_vehiculo = {}
        self.db_docs_usuario = {}
        self.db_roles = {}

        # Registros existentes
        self.db_usuarios = {}
        self.db_vehiculos = {}
        self.db_maquinaria = {}
        self.db_plan_items = []
        self.db_campos = {}

        # Datos del archivo ya validados
        self.catalogos = {
            "tipos_vehiculo": {},
            "tipos_maquinaria": {},
            "sistemas": {},
            "tipos_operador": {},
            "docs_vehiculo": {},
            "docs_usuario": {},
        }
        self.usuarios = []
        self.vehiculos = []
        self.documentos_vehiculo = []
        self.plan_items = []
        self.plan_vehiculos = []
        self.maquinaria = []
        self.documentos_maquinaria = []
        self.plan_maquinaria = []
        self.asociaciones = []
        self.asignaciones = []
        self.documentos_usuario = []
        self.campos_especiales = []

        self._plan_por_clave = {}
        self._plan_por_composicion = {}
        self._usuarios_por_nombre = {}
        self._vehiculos_por_placa = {}
        self._maquinaria_por_codigo = {}

    # ------------------------------------------------------------------
    # CARGA INICIAL
    # ------------------------------------------------------------------

    def cargar(self):
        hojas_base = {
            HOJAS["TIPOS_VEHICULO"],
            HOJAS["USUARIOS"],
            HOJAS["VEHICULOS"],
        }
        if not any(nombre in self.wb.sheetnames for nombre in hojas_base):
            self.r.error(
                "PLANTILLA",
                0,
                "",
                "No es la plantilla correcta: no se encontraron las hojas "
                f"base ({', '.join(sorted(hojas_base))}). "
                "Descargue la plantilla oficial.",
            )
            return False

        for nombre in HOJAS_DATOS.values():
            try:
                encabezados, filas = _leer_hoja(self.wb, nombre)
            except Exception as error:
                self.r.error(nombre, 0, "", str(error))
                encabezados, filas = [], []
            self.encabezados[nombre] = encabezados
            self.datos[nombre] = filas

        self._cargar_catalogos_db()
        self._cargar_registros_db()
        return True

    def _cargar_catalogos_db(self):
        self.db_tipos_vehiculo = {
            _norm(item.nombre): item for item in TipoVehiculo.query.all()
        }
        self.db_tipos_maquinaria = {
            _norm(item.nombre): item for item in TipoMaquinaria.query.all()
        }
        self.db_sistemas = {
            _norm(item.nombre): item for item in SistemaVehiculo.query.all()
        }
        self.db_tipos_operador = {
            _norm(item.nombre): item for item in TipoOperador.query.all()
        }
        self.db_docs_vehiculo = {
            _norm(item.nombre): item for item in DocumentoTipo.query.all()
        }
        self.db_docs_usuario = {
            _norm(item.nombre): item
            for item in UsuarioDocumentoTipo.query.all()
        }
        self.db_roles = {_norm(item.nombre): item for item in Rol.query.all()}

    def _cargar_registros_db(self):
        self.db_usuarios = {
            _norm(item.username): item for item in Usuario.query.all()
        }
        self.db_vehiculos = {
            _norm(item.placa): item for item in Vehiculo.query.all()
        }
        self.db_maquinaria = {
            _norm(item.codigo): item for item in Maquinaria.query.all()
        }
        self.db_plan_items = PlanItem.query.all()

        for campo in TipoVehiculoCampo.query.all():
            llave = (campo.tipo_vehiculo_id, _norm(campo.nombre_campo))
            self.db_campos[llave] = campo

    # ------------------------------------------------------------------
    # HELPERS DE VALIDACION
    # ------------------------------------------------------------------

    def _requerir_columnas(self, hoja, requeridas):
        encabezados = set(self.encabezados.get(hoja, []))
        faltantes = [col for col in requeridas if col not in encabezados]
        if faltantes:
            self.r.error(
                hoja,
                1,
                "",
                "Faltan columnas obligatorias: " + ", ".join(faltantes),
            )
            return False
        return True

    def _fila(self, hoja):
        return self.datos.get(hoja, [])

    def _existe_tipo_vehiculo(self, nombre):
        clave = _norm(nombre)
        return (
            clave in self.db_tipos_vehiculo
            or clave in self.catalogos["tipos_vehiculo"]
        )

    def _existe_tipo_maquinaria(self, nombre):
        clave = _norm(nombre)
        return (
            clave in self.db_tipos_maquinaria
            or clave in self.catalogos["tipos_maquinaria"]
        )

    def _existe_sistema(self, nombre):
        clave = _norm(nombre)
        return clave in self.db_sistemas or clave in self.catalogos["sistemas"]

    def _existe_tipo_operador(self, nombre):
        clave = _norm(nombre)
        return (
            clave in self.db_tipos_operador
            or clave in self.catalogos["tipos_operador"]
        )

    def _existe_doc_vehiculo(self, nombre):
        clave = _norm(nombre)
        return (
            clave in self.db_docs_vehiculo
            or clave in self.catalogos["docs_vehiculo"]
        )

    def _existe_doc_usuario(self, nombre):
        clave = _norm(nombre)
        return (
            clave in self.db_docs_usuario
            or clave in self.catalogos["docs_usuario"]
        )

    def _es_automotor(self, nombre_tipo, defecto=True):
        clave = _norm(nombre_tipo)
        if clave in self.catalogos["tipos_vehiculo"]:
            return self.catalogos["tipos_vehiculo"][clave]["es_automotor"]
        if clave in self.db_tipos_vehiculo:
            return bool(self.db_tipos_vehiculo[clave].es_automotor)
        return defecto

    def _tipo_vehiculo_id(self, nombre_tipo):
        clave = _norm(nombre_tipo)
        if clave in self.db_tipos_vehiculo:
            return self.db_tipos_vehiculo[clave].id
        return None

    def _tipo_maquinaria_id(self, nombre_tipo):
        clave = _norm(nombre_tipo)
        if clave in self.db_tipos_maquinaria:
            return self.db_tipos_maquinaria[clave].id
        return None

    def _usuario_db(self, username):
        return self.db_usuarios.get(_norm(username))

    def _vehiculo_db(self, placa):
        return self.db_vehiculos.get(_norm(placa))

    def _maquinaria_db(self, codigo):
        return self.db_maquinaria.get(_norm(codigo))

    def _es_admin(self, usuario):
        if not usuario or not usuario.rol:
            return False
        return _norm(usuario.rol.nombre) in ROLES_ADMIN

    # ------------------------------------------------------------------
    # VALIDACION: CATALOGOS
    # ------------------------------------------------------------------

    def _validar_catalogo_simple(self, hoja, destino, etiqueta):
        if not self._requerir_columnas(hoja, ["NOMBRE"]):
            return
        vistos = set()
        for fila, datos in self._fila(hoja):
            nombre = _texto(datos.get("NOMBRE"))
            if not nombre:
                self.r.error(hoja, fila, "NOMBRE", "El nombre es obligatorio.")
                continue
            clave = _norm(nombre)
            if clave in vistos:
                self.r.error(
                    hoja, fila, "NOMBRE", f"{etiqueta} repetido: {nombre}"
                )
                continue
            vistos.add(clave)
            self.catalogos[destino][clave] = {
                "nombre": nombre,
                "activo": _booleano(datos.get("ACTIVO"), True),
            }

    def validar_catalogos(self):
        # Tipos de vehiculo
        hoja = HOJAS["TIPOS_VEHICULO"]
        if self._requerir_columnas(hoja, ["NOMBRE"]):
            vistos = set()
            for fila, datos in self._fila(hoja):
                nombre = _texto(datos.get("NOMBRE"))
                if not nombre:
                    self.r.error(hoja, fila, "NOMBRE", "El nombre es obligatorio.")
                    continue
                clave = _norm(nombre)
                if clave in vistos:
                    self.r.error(
                        hoja, fila, "NOMBRE", f"Tipo de vehiculo repetido: {nombre}"
                    )
                    continue
                vistos.add(clave)
                self.catalogos["tipos_vehiculo"][clave] = {
                    "nombre": nombre,
                    "codigo": _texto(datos.get("CODIGO")),
                    "es_automotor": _booleano(
                        datos.get("ES_AUTOMOTOR"), True
                    ),
                    "descripcion": _texto(datos.get("DESCRIPCION")),
                    "activo": _booleano(datos.get("ACTIVO"), True),
                }

        self._validar_catalogo_simple(
            HOJAS["TIPOS_MAQUINARIA"],
            "tipos_maquinaria",
            "Tipo de maquinaria",
        )
        self._validar_catalogo_simple(
            HOJAS["SISTEMAS"], "sistemas", "Sistema"
        )
        self._validar_catalogo_simple(
            HOJAS["TIPOS_OPERADOR"],
            "tipos_operador",
            "Tipo de operador",
        )

        hoja = HOJAS["DOCS_VEHICULO_TIPO"]
        if self._requerir_columnas(hoja, ["NOMBRE"]):
            vistos = set()
            for fila, datos in self._fila(hoja):
                nombre = _texto(datos.get("NOMBRE"))
                if not nombre:
                    self.r.error(hoja, fila, "NOMBRE", "El nombre es obligatorio.")
                    continue
                clave = _norm(nombre)
                if clave in vistos:
                    self.r.error(
                        hoja, fila, "NOMBRE", f"Documento repetido: {nombre}"
                    )
                    continue
                vistos.add(clave)
                self.catalogos["docs_vehiculo"][clave] = {
                    "nombre": nombre,
                    "requiere_numero": _booleano(
                        datos.get("REQUIERE_NUMERO"), True
                    ),
                    "activo": _booleano(datos.get("ACTIVO"), True),
                }

        hoja = HOJAS["DOCS_USUARIO_TIPO"]
        if self._requerir_columnas(hoja, ["NOMBRE"]):
            vistos = set()
            for fila, datos in self._fila(hoja):
                nombre = _texto(datos.get("NOMBRE"))
                if not nombre:
                    self.r.error(hoja, fila, "NOMBRE", "El nombre es obligatorio.")
                    continue
                clave = _norm(nombre)
                if clave in vistos:
                    self.r.error(
                        hoja,
                        fila,
                        "NOMBRE",
                        f"Documento de usuario repetido: {nombre}",
                    )
                    continue
                vistos.add(clave)
                self.catalogos["docs_usuario"][clave] = {
                    "nombre": nombre,
                    "obligatorio": _booleano(
                        datos.get("OBLIGATORIO"), True
                    ),
                    "activo": _booleano(datos.get("ACTIVO"), True),
                }

    # ------------------------------------------------------------------
    # VALIDACION: USUARIOS
    # ------------------------------------------------------------------

    def validar_usuarios(self):
        hoja = HOJAS["USUARIOS"]
        if not self._requerir_columnas(
            hoja, ["NOMBRE_COMPLETO", "USUARIO", "ROL", "PASSWORD"]
        ):
            return

        vistos = set()
        correos = {}
        for fila, datos in self._fila(hoja):
            nombre = _texto(datos.get("NOMBRE_COMPLETO"))
            username = _texto(datos.get("USUARIO"))
            rol_nombre = _texto(datos.get("ROL"))
            password = _texto(datos.get("PASSWORD"))
            email = _texto(datos.get("EMAIL"))

            if not nombre:
                self.r.error(
                    hoja, fila, "NOMBRE_COMPLETO", "El nombre es obligatorio."
                )
            if not username:
                self.r.error(
                    hoja, fila, "USUARIO", "El usuario es obligatorio."
                )
                continue
            if not re.match(r"^[A-Za-z0-9._-]{3,50}$", username):
                self.r.error(
                    hoja,
                    fila,
                    "USUARIO",
                    "Use de 3 a 50 caracteres: letras, numeros, punto, guion o guion bajo.",
                )
            clave_usuario = _norm(username)
            if clave_usuario in vistos:
                self.r.error(
                    hoja, fila, "USUARIO", f"Usuario repetido: {username}"
                )
                continue
            vistos.add(clave_usuario)

            if not rol_nombre:
                self.r.error(
                    hoja, fila, "ROL", "El rol es obligatorio."
                )
                continue
            rol_clave = _norm(rol_nombre)
            if rol_clave not in self.db_roles and rol_clave not in {
                "ADMIN",
                "ADMINISTRADOR",
                "SUPERVISOR",
                "OPERADOR",
                "MECANICO",
            }:
                self.r.error(
                    hoja,
                    fila,
                    "ROL",
                    f"Rol invalido: {rol_nombre}. Use admin, supervisor, operador o mecanico.",
                )
                continue

            existente = self._usuario_db(username)
            if not existente and not password:
                self.r.error(
                    hoja,
                    fila,
                    "PASSWORD",
                    "La contrasena es obligatoria para un usuario nuevo.",
                )
            if password and len(password) < 5:
                self.r.error(
                    hoja,
                    fila,
                    "PASSWORD",
                    "La contrasena debe tener al menos 5 caracteres.",
                )

            if email:
                if "@" not in email:
                    self.r.error(
                        hoja, fila, "EMAIL", f"Correo invalido: {email}"
                    )
                clave_correo = _norm(email)
                if clave_correo in correos:
                    self.r.error(
                        hoja,
                        fila,
                        "EMAIL",
                        f"Correo repetido en el archivo: {email}",
                    )
                else:
                    correos[clave_correo] = username
                otro = Usuario.query.filter(
                    func.lower(Usuario.email) == email.lower()
                ).first()
                if otro and _norm(otro.username) != clave_usuario:
                    self.r.error(
                        hoja,
                        fila,
                        "EMAIL",
                        f"El correo ya pertenece al usuario {otro.username}.",
                    )

            tipo_operador = _texto(datos.get("TIPO_OPERADOR"))
            if _norm(rol_nombre) == "OPERADOR":
                if not tipo_operador:
                    self.r.error(
                        hoja,
                        fila,
                        "TIPO_OPERADOR",
                        "Para el rol operador el tipo de operador es obligatorio.",
                    )
                elif not self._existe_tipo_operador(tipo_operador):
                    self.r.error(
                        hoja,
                        fila,
                        "TIPO_OPERADOR",
                        f"Tipo de operador inexistente: {tipo_operador}",
                    )
            else:
                tipo_operador = None

            self.usuarios.append(
                {
                    "fila": fila,
                    "nombre": nombre,
                    "username": username,
                    "email": email,
                    "rol_nombre": rol_nombre,
                    "tipo_operador": tipo_operador,
                    "telefono": _texto(datos.get("TELEFONO")),
                    "password": password,
                    "activo": _booleano(datos.get("ACTIVO"), True),
                    "existente": existente,
                }
            )
            self._usuarios_por_nombre[_norm(username)] = self.usuarios[-1]

    # ------------------------------------------------------------------
    # VALIDACION: VEHICULOS
    # ------------------------------------------------------------------

    def validar_vehiculos(self):
        hoja = HOJAS["VEHICULOS"]
        if not self._requerir_columnas(
            hoja, ["PLACA", "TIPO_VEHICULO", "KM_ACTUAL"]
        ):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            placa = _texto_upper(datos.get("PLACA"))
            tipo = _texto(datos.get("TIPO_VEHICULO"))
            if not placa:
                self.r.error(hoja, fila, "PLACA", "La placa es obligatoria.")
                continue
            if not re.match(r"^[A-Z0-9-]{3,10}$", placa):
                self.r.error(
                    hoja,
                    fila,
                    "PLACA",
                    f"Placa invalida: {placa}. Use mayusculas y sin espacios.",
                )
            clave = _norm(placa)
            if clave in vistos:
                self.r.error(hoja, fila, "PLACA", f"Placa repetida: {placa}")
                continue
            vistos.add(clave)

            if not tipo:
                self.r.error(
                    hoja, fila, "TIPO_VEHICULO", "El tipo es obligatorio."
                )
                continue
            if not self._existe_tipo_vehiculo(tipo):
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_VEHICULO",
                    f"Tipo de vehiculo inexistente: {tipo}",
                )
                continue

            try:
                km_actual = _entero(
                    datos.get("KM_ACTUAL"), obligatorio=True, defecto=0
                )
            except ValueError as error:
                self.r.error(hoja, fila, "KM_ACTUAL", str(error))
                continue

            estado = _texto_upper(datos.get("ESTADO")) or "OPERATIVO"
            if estado not in ESTADOS_VEHICULO:
                self.r.error(
                    hoja,
                    fila,
                    "ESTADO",
                    f"Estado invalido: {estado}. Use OPERATIVO, TALLER o INACTIVO.",
                )
                continue

            gps_id = _texto(datos.get("GPS_ID"))
            tiene_gps = _booleano(
                datos.get("TIENE_GPS"), bool(gps_id)
            )

            self.vehiculos.append(
                {
                    "fila": fila,
                    "placa": placa,
                    "tipo_nombre": tipo,
                    "tipo_id": self._tipo_vehiculo_id(tipo),
                    "es_automotor": self._es_automotor(tipo),
                    "marca": _texto(datos.get("MARCA")),
                    "linea": _texto(datos.get("LINEA")),
                    "modelo": _texto(datos.get("MODELO")),
                    "color": _texto(datos.get("COLOR")),
                    "vin": _texto(datos.get("VIN")),
                    "numero_chasis": _texto(datos.get("NUMERO_CHASIS")),
                    "numero_motor": _texto(datos.get("NUMERO_MOTOR")),
                    "propietario": _texto(datos.get("PROPIETARIO")),
                    "cc_propietario": _texto(datos.get("CC_PROPIETARIO")),
                    "conductor": _texto(datos.get("CONDUCTOR")),
                    "cc_conductor": _texto(datos.get("CC_CONDUCTOR")),
                    "servicio": _texto(datos.get("SERVICIO")),
                    "km_actual": km_actual,
                    "gps_id": gps_id,
                    "tiene_gps": tiene_gps,
                    "estado": estado,
                    "activo": _booleano(datos.get("ACTIVO"), True),
                    "notas": _texto(datos.get("NOTAS")),
                    "foto_url": _texto(datos.get("FOTO_URL")),
                    "tarjeta_registro": _texto(
                        datos.get("TARJETA_REGISTRO")
                    ),
                    "ficha_tecnica": _texto(datos.get("FICHA_TECNICA")),
                    "existente": self._vehiculo_db(placa),
                }
            )
            self._vehiculos_por_placa[_norm(placa)] = self.vehiculos[-1]

    # ------------------------------------------------------------------
    # VALIDACION: DOCUMENTOS DE VEHICULOS
    # ------------------------------------------------------------------

    def validar_documentos_vehiculo(self):
        hoja = HOJAS["DOCUMENTOS_VEHICULO"]
        if not self._requerir_columnas(
            hoja, ["PLACA", "TIPO_DOCUMENTO", "FECHA_VENCIMIENTO"]
        ):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            placa = _texto_upper(datos.get("PLACA"))
            tipo = _texto(datos.get("TIPO_DOCUMENTO"))
            if not placa:
                self.r.error(hoja, fila, "PLACA", "La placa es obligatoria.")
                continue
            if not tipo:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    "El tipo de documento es obligatorio.",
                )
                continue
            if not self._existe_doc_vehiculo(tipo):
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    f"Documento inexistente: {tipo}",
                )
                continue
            vehiculo = self._vehiculos_por_placa.get(_norm(placa))
            if not vehiculo and not self._vehiculo_db(placa):
                self.r.error(
                    hoja,
                    fila,
                    "PLACA",
                    f"Vehiculo no registrado: {placa}",
                )
                continue
            llave = (_norm(placa), _norm(tipo))
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    f"Documento repetido para {placa}: {tipo}",
                )
                continue
            vistos.add(llave)

            try:
                vencimiento = _fecha(
                    datos.get("FECHA_VENCIMIENTO"), obligatoria=True
                )
                expedicion = _fecha(datos.get("FECHA_EXPEDICION"))
            except ValueError as error:
                self.r.error(
                    hoja, fila, "FECHA_VENCIMIENTO", str(error)
                )
                continue

            if expedicion and vencimiento and expedicion > vencimiento:
                self.r.advertir(
                    hoja,
                    fila,
                    f"La fecha de expedicion es posterior al vencimiento ({placa}).",
                )

            ficha_tipo = None
            clave_tipo = _norm(tipo)
            if clave_tipo in self.catalogos["docs_vehiculo"]:
                ficha_tipo = self.catalogos["docs_vehiculo"][clave_tipo]
            if (
                ficha_tipo
                and ficha_tipo.get("requiere_numero")
                and _vacio(datos.get("NUMERO"))
            ):
                self.r.advertir(
                    hoja,
                    fila,
                    f"El documento {tipo} normalmente requiere numero ({placa}).",
                )

            self.documentos_vehiculo.append(
                {
                    "fila": fila,
                    "placa": placa,
                    "tipo": tipo,
                    "numero": _texto(datos.get("NUMERO")),
                    "fecha_expedicion": expedicion,
                    "fecha_vencimiento": vencimiento,
                    "archivo_url": _texto(datos.get("ARCHIVO_URL")),
                }
            )

    # ------------------------------------------------------------------
    # VALIDACION: PLAN DE MANTENIMIENTO
    # ------------------------------------------------------------------

    def validar_plan_items(self):
        hoja = HOJAS["PLAN_ITEMS"]
        if not self._requerir_columnas(
            hoja,
            ["CLAVE", "NOMBRE", "SISTEMA", "TIPO_ACTIVO", "TIPO_CONTROL"],
        ):
            return

        claves = set()
        composiciones = set()
        for fila, datos in self._fila(hoja):
            clave = _texto(datos.get("CLAVE"))
            nombre = _texto(datos.get("NOMBRE"))
            sistema = _texto(datos.get("SISTEMA"))
            tipo_activo = _texto_upper(datos.get("TIPO_ACTIVO"))
            tipo_control = _texto_upper(datos.get("TIPO_CONTROL"))
            tipo_vehiculo = _texto(datos.get("TIPO_VEHICULO"))
            tipo_maquinaria = _texto(datos.get("TIPO_MAQUINARIA"))
            tipo_mantenimiento = (
                _texto_upper(datos.get("TIPO_MANTENIMIENTO"))
                or "PREVENTIVO"
            )

            if not clave:
                self.r.error(hoja, fila, "CLAVE", "La clave es obligatoria.")
                continue
            if not nombre:
                self.r.error(hoja, fila, "NOMBRE", "El nombre es obligatorio.")
                continue
            if not sistema:
                self.r.error(hoja, fila, "SISTEMA", "El sistema es obligatorio.")
            elif not self._existe_sistema(sistema):
                self.r.error(
                    hoja, fila, "SISTEMA", f"Sistema inexistente: {sistema}"
                )
            if tipo_activo not in {"VEHICULO", "MAQUINARIA"}:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_ACTIVO",
                    "Use VEHICULO o MAQUINARIA.",
                )
                continue
            if tipo_mantenimiento not in TIPOS_MANTENIMIENTO:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_MANTENIMIENTO",
                    "Use PREVENTIVO, INSPECCION o CORRECTIVO.",
                )
                continue
            if tipo_control not in TIPOS_CONTROL:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_CONTROL",
                    "Use KM, DIAS u HORAS.",
                )
                continue
            if tipo_activo == "MAQUINARIA" and tipo_control != "HORAS":
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_CONTROL",
                    "Para maquinaria el control debe ser HORAS.",
                )
                continue
            if tipo_activo == "VEHICULO" and tipo_control == "HORAS":
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_CONTROL",
                    "Para vehiculos el control debe ser KM o DIAS.",
                )
                continue

            if tipo_vehiculo:
                if tipo_activo != "VEHICULO":
                    self.r.error(
                        hoja,
                        fila,
                        "TIPO_VEHICULO",
                        "Solo aplique tipo de vehiculo cuando TIPO_ACTIVO es VEHICULO.",
                    )
                elif not self._existe_tipo_vehiculo(tipo_vehiculo):
                    self.r.error(
                        hoja,
                        fila,
                        "TIPO_VEHICULO",
                        f"Tipo de vehiculo inexistente: {tipo_vehiculo}",
                    )
            if tipo_maquinaria:
                if tipo_activo != "MAQUINARIA":
                    self.r.error(
                        hoja,
                        fila,
                        "TIPO_MAQUINARIA",
                        "Solo aplique tipo de maquinaria cuando TIPO_ACTIVO es MAQUINARIA.",
                    )
                elif not self._existe_tipo_maquinaria(tipo_maquinaria):
                    self.r.error(
                        hoja,
                        fila,
                        "TIPO_MAQUINARIA",
                        f"Tipo de maquinaria inexistente: {tipo_maquinaria}",
                    )

            es_correctivo = tipo_mantenimiento == "CORRECTIVO"
            try:
                frecuencia = _entero(
                    datos.get("FRECUENCIA_VALOR"),
                    obligatorio=not es_correctivo,
                    defecto=None,
                )
                alerta = _entero(
                    datos.get("ALERTA_VALOR"),
                    obligatorio=False,
                    defecto=None,
                )
            except ValueError as error:
                self.r.error(hoja, fila, "FRECUENCIA_VALOR", str(error))
                continue

            if not es_correctivo and (frecuencia is None or frecuencia <= 0):
                self.r.error(
                    hoja,
                    fila,
                    "FRECUENCIA_VALOR",
                    "La frecuencia debe ser mayor a 0 para mantenimientos programados.",
                )
                continue
            if alerta is None and not es_correctivo:
                alerta = max(1, int(round((frecuencia or 0) * 0.1)))
                self.r.advertir(
                    hoja,
                    fila,
                    f"Sin alerta definida para '{nombre}'; se uso {alerta}.",
                )
            if alerta is not None and alerta < 0:
                self.r.error(
                    hoja,
                    fila,
                    "ALERTA_VALOR",
                    "La alerta no puede ser negativa.",
                )
                continue

            clave_norm = _norm(clave)
            if clave_norm in claves:
                self.r.error(
                    hoja, fila, "CLAVE", f"Clave repetida: {clave}"
                )
                continue
            claves.add(clave_norm)

            composicion = (
                _norm(nombre),
                tipo_activo,
                _norm(tipo_vehiculo) if tipo_vehiculo else "",
                _norm(tipo_maquinaria) if tipo_maquinaria else "",
            )
            if composicion in composiciones:
                self.r.error(
                    hoja,
                    fila,
                    "NOMBRE",
                    f"Item repetido con el mismo nombre y tipo: {nombre}",
                )
                continue
            composiciones.add(composicion)

            item = {
                "fila": fila,
                "clave": clave,
                "nombre": nombre,
                "sistema": sistema,
                "tipo_activo": tipo_activo,
                "tipo_vehiculo": tipo_vehiculo,
                "tipo_maquinaria": tipo_maquinaria,
                "tipo_mantenimiento": tipo_mantenimiento,
                "tipo_control": tipo_control,
                "frecuencia_valor": None if es_correctivo else frecuencia,
                "alerta_valor": None if es_correctivo else alerta,
                "obligatorio": _booleano(datos.get("OBLIGATORIO"), True),
                "activo": _booleano(datos.get("ACTIVO"), True),
                "descripcion": _texto(datos.get("DESCRIPCION")),
                "es_correctivo": es_correctivo,
            }
            self.plan_items.append(item)
            self._plan_por_clave[clave_norm] = item
            self._plan_por_composicion[composicion] = item

    def _resolver_plan(self, fila, hoja, clave_plan, nombre_plan):
        clave = _texto(clave_plan)
        nombre = _texto(nombre_plan)
        if clave:
            item = self._plan_por_clave.get(_norm(clave))
            if item:
                return item
        # Buscar por nombre en el archivo
        if nombre:
            clave_norm = _norm(nombre)
            for item in self.plan_items:
                if _norm(item["nombre"]) == clave_norm:
                    return item
        # Buscar en base de datos por clave o nombre
        buscado = _norm(clave or nombre or "")
        if buscado:
            for existente in self.db_plan_items:
                if _norm(existente.nombre) == buscado:
                    return {
                        "db": existente,
                        "nombre": existente.nombre,
                        "tipo_activo": existente.tipo_activo,
                        "tipo_vehiculo_id": existente.tipo_vehiculo_id,
                        "tipo_maquinaria_id": existente.tipo_maquinaria_id,
                        "tipo_control": existente.tipo_control,
                        "frecuencia_valor": existente.frecuencia_valor,
                        "alerta_valor": existente.alerta_valor,
                        "tipo_mantenimiento": existente.tipo_mantenimiento,
                        "es_correctivo": _norm(
                            existente.tipo_mantenimiento
                        )
                        == "CORRECTIVO",
                    }
        self.r.error(
            hoja,
            fila,
            "CLAVE_PLAN",
            f"No se encontro el item de plan: {clave or nombre}",
        )
        return None

    def validar_plan_vehiculos(self):
        hoja = HOJAS["PLAN_VEHICULOS"]
        if not self._requerir_columnas(hoja, ["PLACA", "CLAVE_PLAN"]):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            placa = _texto_upper(datos.get("PLACA"))
            if not placa:
                self.r.error(hoja, fila, "PLACA", "La placa es obligatoria.")
                continue
            vehiculo = self._vehiculos_por_placa.get(_norm(placa))
            vehiculo_db = self._vehiculo_db(placa)
            if not vehiculo and not vehiculo_db:
                self.r.error(
                    hoja,
                    fila,
                    "PLACA",
                    f"Vehiculo no registrado: {placa}",
                )
                continue

            item = self._resolver_plan(
                fila,
                hoja,
                datos.get("CLAVE_PLAN"),
                datos.get("NOMBRE_PLAN"),
            )
            if not item:
                continue

            if _norm(item["tipo_activo"]) != "VEHICULO":
                self.r.error(
                    hoja,
                    fila,
                    "CLAVE_PLAN",
                    f"El item {item['nombre']} no es de tipo VEHICULO.",
                )
                continue

            # Compatibilidad de tipo de vehiculo
            if "db" in item:
                tipo_item_id = item.get("tipo_vehiculo_id")
                tipo_vehiculo_id = (
                    vehiculo["tipo_id"]
                    if vehiculo
                    else (
                        vehiculo_db.tipo_vehiculo_id
                        if vehiculo_db
                        else None
                    )
                )
                if tipo_item_id and tipo_item_id != tipo_vehiculo_id:
                    self.r.error(
                        hoja,
                        fila,
                        "CLAVE_PLAN",
                        f"El item {item['nombre']} no aplica al tipo de {placa}.",
                    )
                    continue
            else:
                tipo_item = _norm(item.get("tipo_vehiculo"))
                tipo_vehiculo = _norm(
                    vehiculo["tipo_nombre"]
                    if vehiculo
                    else (
                        vehiculo_db.tipo_vehiculo.nombre
                        if vehiculo_db
                        and vehiculo_db.tipo_vehiculo
                        else ""
                    )
                )
                if tipo_item and tipo_item != tipo_vehiculo:
                    self.r.error(
                        hoja,
                        fila,
                        "CLAVE_PLAN",
                        f"El item {item['nombre']} no aplica al tipo de {placa}.",
                    )
                    continue

            es_correctivo = bool(item.get("es_correctivo"))
            tipo_control = (
                _texto_upper(datos.get("TIPO_CONTROL"))
                or item.get("tipo_control")
            )
            if tipo_control not in {"KM", "DIAS"}:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_CONTROL",
                    "Use KM o DIAS para vehiculos.",
                )
                continue

            try:
                frecuencia = _entero(
                    datos.get("FRECUENCIA_VALOR"),
                    obligatorio=not es_correctivo,
                    defecto=item.get("frecuencia_valor"),
                )
                alerta = _entero(
                    datos.get("ALERTA_VALOR"),
                    obligatorio=False,
                    defecto=item.get("alerta_valor"),
                )
                ultimo_km = _entero(
                    datos.get("ULTIMO_KM"),
                    obligatorio=False,
                    defecto=(
                        vehiculo["km_actual"]
                        if vehiculo
                        else (vehiculo_db.km_actual or 0)
                    ),
                )
                ultima_fecha = _fecha(datos.get("ULTIMA_FECHA"))
            except ValueError as error:
                self.r.error(hoja, fila, "", str(error))
                continue

            if not es_correctivo:
                if frecuencia is None or frecuencia <= 0:
                    self.r.error(
                        hoja,
                        fila,
                        "FRECUENCIA_VALOR",
                        "La frecuencia es obligatoria para este item.",
                    )
                    continue
                if alerta is None:
                    alerta = max(1, int(round(frecuencia * 0.1)))
            else:
                frecuencia = None
                alerta = None

            if ultimo_km is None:
                ultimo_km = 0
            if ultimo_km < 0:
                self.r.error(
                    hoja,
                    fila,
                    "ULTIMO_KM",
                    "El kilometraje no puede ser negativo.",
                )
                continue
            if (
                vehiculo
                and ultimo_km > vehiculo["km_actual"]
            ):
                self.r.advertir(
                    hoja,
                    fila,
                    f"ULTIMO_KM ({ultimo_km}) es mayor que KM_ACTUAL "
                    f"({vehiculo['km_actual']}) para {placa}.",
                )
            if ultima_fecha is None:
                ultima_fecha = date.today()

            llave = (_norm(placa), id(item) if "db" not in item else item["db"].id)
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "CLAVE_PLAN",
                    f"Plan repetido para {placa}: {item['nombre']}",
                )
                continue
            vistos.add(llave)

            self.plan_vehiculos.append(
                {
                    "fila": fila,
                    "placa": placa,
                    "item": item,
                    "tipo_control": tipo_control,
                    "frecuencia_valor": frecuencia,
                    "alerta_valor": alerta,
                    "ultimo_km": ultimo_km,
                    "ultima_fecha": ultima_fecha,
                    "activo": _booleano(datos.get("ACTIVO"), True),
                }
            )

    # ------------------------------------------------------------------
    # VALIDACION: MAQUINARIA
    # ------------------------------------------------------------------

    def validar_maquinaria(self):
        hoja = HOJAS["MAQUINARIA"]
        if not self._requerir_columnas(
            hoja, ["CODIGO", "TIPO_MAQUINARIA", "HOROMETRO_ACTUAL"]
        ):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            codigo = _texto_upper(datos.get("CODIGO"))
            tipo = _texto(datos.get("TIPO_MAQUINARIA"))
            if not codigo:
                self.r.error(hoja, fila, "CODIGO", "El codigo es obligatorio.")
                continue
            clave = _norm(codigo)
            if clave in vistos:
                self.r.error(
                    hoja, fila, "CODIGO", f"Codigo repetido: {codigo}"
                )
                continue
            vistos.add(clave)
            if not tipo:
                self.r.error(
                    hoja, fila, "TIPO_MAQUINARIA", "El tipo es obligatorio."
                )
                continue
            if not self._existe_tipo_maquinaria(tipo):
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_MAQUINARIA",
                    f"Tipo de maquinaria inexistente: {tipo}",
                )
                continue

            try:
                horometro = _entero(
                    datos.get("HOROMETRO_ACTUAL"),
                    obligatorio=True,
                    defecto=0,
                )
            except ValueError as error:
                self.r.error(hoja, fila, "HOROMETRO_ACTUAL", str(error))
                continue

            estado = _texto_upper(datos.get("ESTADO")) or "OPERATIVA"
            if estado not in ESTADOS_MAQUINARIA:
                self.r.error(
                    hoja,
                    fila,
                    "ESTADO",
                    f"Estado invalido: {estado}. Use OPERATIVA, TALLER o INACTIVA.",
                )
                continue

            self.maquinaria.append(
                {
                    "fila": fila,
                    "codigo": codigo,
                    "tipo_nombre": tipo,
                    "tipo_id": self._tipo_maquinaria_id(tipo),
                    "marca": _texto(datos.get("MARCA")),
                    "modelo": _texto(datos.get("MODELO")),
                    "linea": _texto(datos.get("LINEA")),
                    "horometro_actual": horometro,
                    "operador": _texto(datos.get("OPERADOR")),
                    "gps_id": _texto(datos.get("GPS_ID")),
                    "estado": estado,
                    "activo": _booleano(datos.get("ACTIVO"), True),
                    "notas": _texto(datos.get("NOTAS")),
                    "foto_url": _texto(datos.get("FOTO_URL")),
                    "tarjeta_registro": _texto(
                        datos.get("TARJETA_REGISTRO")
                    ),
                    "ficha_tecnica": _texto(datos.get("FICHA_TECNICA")),
                    "existente": self._maquinaria_db(codigo),
                }
            )
            self._maquinaria_por_codigo[_norm(codigo)] = self.maquinaria[-1]

    def validar_documentos_maquinaria(self):
        hoja = HOJAS["DOCUMENTOS_MAQUINARIA"]
        if not self._requerir_columnas(
            hoja,
            ["CODIGO_MAQUINARIA", "TIPO_DOCUMENTO", "FECHA_VENCIMIENTO"],
        ):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            codigo = _texto_upper(datos.get("CODIGO_MAQUINARIA"))
            tipo = _texto(datos.get("TIPO_DOCUMENTO"))
            if not codigo:
                self.r.error(
                    hoja, fila, "CODIGO_MAQUINARIA", "El codigo es obligatorio."
                )
                continue
            if not tipo:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    "El tipo de documento es obligatorio.",
                )
                continue
            if not self._existe_doc_vehiculo(tipo):
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    f"Documento inexistente: {tipo}",
                )
                continue
            if (
                not self._maquinaria_por_codigo.get(_norm(codigo))
                and not self._maquinaria_db(codigo)
            ):
                self.r.error(
                    hoja,
                    fila,
                    "CODIGO_MAQUINARIA",
                    f"Maquinaria no registrada: {codigo}",
                )
                continue
            llave = (_norm(codigo), _norm(tipo))
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    f"Documento repetido para {codigo}: {tipo}",
                )
                continue
            vistos.add(llave)

            try:
                vencimiento = _fecha(
                    datos.get("FECHA_VENCIMIENTO"), obligatoria=True
                )
                expedicion = _fecha(datos.get("FECHA_EXPEDICION"))
            except ValueError as error:
                self.r.error(hoja, fila, "FECHA_VENCIMIENTO", str(error))
                continue

            self.documentos_maquinaria.append(
                {
                    "fila": fila,
                    "codigo": codigo,
                    "tipo": tipo,
                    "numero": _texto(datos.get("NUMERO")),
                    "fecha_expedicion": expedicion,
                    "fecha_vencimiento": vencimiento,
                    "archivo_url": _texto(datos.get("ARCHIVO_URL")),
                }
            )

    def validar_plan_maquinaria(self):
        hoja = HOJAS["PLAN_MAQUINARIA"]
        if not self._requerir_columnas(
            hoja, ["CODIGO_MAQUINARIA", "CLAVE_PLAN"]
        ):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            codigo = _texto_upper(datos.get("CODIGO_MAQUINARIA"))
            if not codigo:
                self.r.error(
                    hoja, fila, "CODIGO_MAQUINARIA", "El codigo es obligatorio."
                )
                continue
            maquina = self._maquinaria_por_codigo.get(_norm(codigo))
            maquina_db = self._maquinaria_db(codigo)
            if not maquina and not maquina_db:
                self.r.error(
                    hoja,
                    fila,
                    "CODIGO_MAQUINARIA",
                    f"Maquinaria no registrada: {codigo}",
                )
                continue

            item = self._resolver_plan(
                fila,
                hoja,
                datos.get("CLAVE_PLAN"),
                datos.get("NOMBRE_PLAN"),
            )
            if not item:
                continue
            if _norm(item["tipo_activo"]) != "MAQUINARIA":
                self.r.error(
                    hoja,
                    fila,
                    "CLAVE_PLAN",
                    f"El item {item['nombre']} no es de tipo MAQUINARIA.",
                )
                continue

            if "db" in item:
                tipo_item_id = item.get("tipo_maquinaria_id")
                tipo_id = (
                    maquina["tipo_id"]
                    if maquina
                    else (maquina_db.tipo_maquinaria_id if maquina_db else None)
                )
                if tipo_item_id and tipo_item_id != tipo_id:
                    self.r.error(
                        hoja,
                        fila,
                        "CLAVE_PLAN",
                        f"El item {item['nombre']} no aplica al tipo de {codigo}.",
                    )
                    continue
            else:
                tipo_item = _norm(item.get("tipo_maquinaria"))
                tipo_maquina = _norm(
                    maquina["tipo_nombre"]
                    if maquina
                    else (
                        maquina_db.tipo_maquinaria.nombre
                        if maquina_db and maquina_db.tipo_maquinaria
                        else ""
                    )
                )
                if tipo_item and tipo_item != tipo_maquina:
                    self.r.error(
                        hoja,
                        fila,
                        "CLAVE_PLAN",
                        f"El item {item['nombre']} no aplica al tipo de {codigo}.",
                    )
                    continue

            es_correctivo = bool(item.get("es_correctivo"))
            try:
                frecuencia = _entero(
                    datos.get("FRECUENCIA_HORAS"),
                    obligatorio=not es_correctivo,
                    defecto=item.get("frecuencia_valor"),
                )
                alerta = _entero(
                    datos.get("ALERTA_HORAS"),
                    obligatorio=False,
                    defecto=item.get("alerta_valor") or 20,
                )
                horas_base = _entero(
                    datos.get("HORAS_BASE"),
                    obligatorio=False,
                    defecto=(
                        maquina["horometro_actual"]
                        if maquina
                        else (maquina_db.horometro_actual or 0)
                    ),
                )
                ultima_horas = _entero(
                    datos.get("ULTIMA_HORAS"),
                    obligatorio=False,
                    defecto=0,
                )
                ultima_fecha = _fecha(datos.get("ULTIMA_FECHA"))
            except ValueError as error:
                self.r.error(hoja, fila, "", str(error))
                continue

            if not es_correctivo:
                if frecuencia is None or frecuencia <= 0:
                    self.r.error(
                        hoja,
                        fila,
                        "FRECUENCIA_HORAS",
                        "La frecuencia es obligatoria para este item.",
                    )
                    continue
                if alerta is None:
                    alerta = 20
            else:
                frecuencia = None
                alerta = None

            if horas_base is None:
                horas_base = 0
            if ultima_horas is None:
                ultima_horas = 0
            if ultima_fecha is None:
                ultima_fecha = date.today()

            llave = (
                _norm(codigo),
                id(item) if "db" not in item else item["db"].id,
            )
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "CLAVE_PLAN",
                    f"Plan repetido para {codigo}: {item['nombre']}",
                )
                continue
            vistos.add(llave)

            self.plan_maquinaria.append(
                {
                    "fila": fila,
                    "codigo": codigo,
                    "item": item,
                    "frecuencia_horas": frecuencia,
                    "alerta_horas": alerta,
                    "horas_base": horas_base,
                    "ultima_horas": ultima_horas,
                    "ultima_fecha": ultima_fecha,
                    "activo": _booleano(datos.get("ACTIVO"), True),
                }
            )

    # ------------------------------------------------------------------
    # VALIDACION: ASOCIACIONES, ASIGNACIONES Y DOCUMENTOS
    # ------------------------------------------------------------------

    def _resolver_vehiculo(self, placa):
        return self._vehiculos_por_placa.get(_norm(placa)) or self._vehiculo_db(
            placa
        )

    def validar_asociaciones(self):
        hoja = HOJAS["ASOCIACIONES"]
        if not self._requerir_columnas(hoja, ["CABEZOTE", "NO_AUTOMOTOR"]):
            return

        vistos = set()
        activos = set()
        for fila, datos in self._fila(hoja):
            cabezote = _texto_upper(datos.get("CABEZOTE"))
            no_automotor = _texto_upper(datos.get("NO_AUTOMOTOR"))
            if not cabezote or not no_automotor:
                self.r.error(
                    hoja,
                    fila,
                    "CABEZOTE",
                    "CABEZOTE y NO_AUTOMOTOR son obligatorios.",
                )
                continue
            if _norm(cabezote) == _norm(no_automotor):
                self.r.error(
                    hoja,
                    fila,
                    "NO_AUTOMOTOR",
                    "Un vehiculo no puede asociarse consigo mismo.",
                )
                continue

            vehiculo_cabezote = self._resolver_vehiculo(cabezote)
            vehiculo_remolque = self._resolver_vehiculo(no_automotor)
            if not vehiculo_cabezote:
                self.r.error(
                    hoja, fila, "CABEZOTE", f"Vehiculo no registrado: {cabezote}"
                )
                continue
            if not vehiculo_remolque:
                self.r.error(
                    hoja,
                    fila,
                    "NO_AUTOMOTOR",
                    f"Vehiculo no registrado: {no_automotor}",
                )
                continue

            if isinstance(vehiculo_cabezote, dict):
                es_auto_cabezote = vehiculo_cabezote["es_automotor"]
            else:
                es_auto_cabezote = bool(
                    vehiculo_cabezote.tipo_vehiculo
                    and vehiculo_cabezote.tipo_vehiculo.es_automotor
                )
            if not es_auto_cabezote:
                self.r.error(
                    hoja,
                    fila,
                    "CABEZOTE",
                    f"{cabezote} no es un vehiculo automotor.",
                )
                continue

            if isinstance(vehiculo_remolque, dict):
                es_auto_remolque = vehiculo_remolque["es_automotor"]
            else:
                es_auto_remolque = bool(
                    vehiculo_remolque.tipo_vehiculo
                    and vehiculo_remolque.tipo_vehiculo.es_automotor
                )
            if es_auto_remolque:
                self.r.error(
                    hoja,
                    fila,
                    "NO_AUTOMOTOR",
                    f"{no_automotor} es automotor; use un remolque, cama o tanque.",
                )
                continue

            llave = (_norm(cabezote), _norm(no_automotor))
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "CABEZOTE",
                    f"Asociacion repetida: {cabezote} - {no_automotor}",
                )
                continue
            vistos.add(llave)

            activo = _booleano(datos.get("ACTIVO"), True)
            if activo:
                if _norm(cabezote) in activos:
                    self.r.error(
                        hoja,
                        fila,
                        "CABEZOTE",
                        f"El cabezote {cabezote} tiene mas de una "
                        "asociacion activa en el archivo.",
                    )
                    continue
                activos.add(_norm(cabezote))

            try:
                fecha_inicio = _fecha_hora(datos.get("FECHA_INICIO"))
                fecha_fin = _fecha_hora(datos.get("FECHA_FIN"))
                km_cabezote = _decimal(
                    datos.get("KM_CABEZOTE_INICIAL"), defecto=0
                )
                ultima_lectura = _decimal(
                    datos.get("ULTIMA_LECTURA_CABEZOTE"),
                    defecto=km_cabezote,
                )
                km_remolque = _decimal(
                    datos.get("KM_NO_AUTOMOTOR_INICIAL"), defecto=0
                )
            except ValueError as error:
                self.r.error(hoja, fila, "", str(error))
                continue

            usuario = _texto(datos.get("USUARIO"))
            if usuario and not self._usuario_db(usuario):
                if _norm(usuario) not in self._usuarios_por_nombre:
                    self.r.error(
                        hoja,
                        fila,
                        "USUARIO",
                        f"Usuario no registrado: {usuario}",
                    )
                    continue

            self.asociaciones.append(
                {
                    "fila": fila,
                    "cabezote": cabezote,
                    "no_automotor": no_automotor,
                    "fecha_inicio": fecha_inicio,
                    "fecha_fin": fecha_fin,
                    "usuario": usuario,
                    "lugar": _texto(datos.get("LUGAR")),
                    "observaciones": _texto(datos.get("OBSERVACIONES")),
                    "km_cabezote_inicial": km_cabezote,
                    "ultima_lectura_cabezote": ultima_lectura,
                    "km_no_automotor_inicial": km_remolque,
                    "activo": activo,
                }
            )

    def validar_asignaciones(self):
        hoja = HOJAS["ASIGNACIONES"]
        if not self._requerir_columnas(hoja, ["USUARIO"]):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            username = _texto(datos.get("USUARIO"))
            placa = _texto_upper(datos.get("PLACA"))
            codigo = _texto_upper(datos.get("CODIGO_MAQUINARIA"))

            if not username:
                self.r.error(hoja, fila, "USUARIO", "El usuario es obligatorio.")
                continue
            usuario = self._usuario_db(username)
            if not usuario and _norm(username) not in self._usuarios_por_nombre:
                self.r.error(
                    hoja, fila, "USUARIO", f"Usuario no registrado: {username}"
                )
                continue

            rol_usuario = None
            if usuario and usuario.rol:
                rol_usuario = _norm(usuario.rol.nombre)
            elif _norm(username) in self._usuarios_por_nombre:
                rol_usuario = _norm(
                    self._usuarios_por_nombre[_norm(username)]["rol_nombre"]
                )
            if rol_usuario not in {
                "OPERADOR",
                "ADMIN",
                "ADMINISTRADOR",
                "SUPERVISOR",
            }:
                self.r.error(
                    hoja,
                    fila,
                    "USUARIO",
                    f"{username} no tiene un rol asignable a un activo.",
                )
                continue
            if (placa and codigo) or (not placa and not codigo):
                self.r.error(
                    hoja,
                    fila,
                    "PLACA",
                    "Indique PLACA o CODIGO_MAQUINARIA, pero no ambos.",
                )
                continue
            if placa and not self._resolver_vehiculo(placa):
                self.r.error(
                    hoja, fila, "PLACA", f"Vehiculo no registrado: {placa}"
                )
                continue
            if codigo and not (
                self._maquinaria_por_codigo.get(_norm(codigo))
                or self._maquinaria_db(codigo)
            ):
                self.r.error(
                    hoja,
                    fila,
                    "CODIGO_MAQUINARIA",
                    f"Maquinaria no registrada: {codigo}",
                )
                continue

            llave = (
                _norm(username),
                _norm(placa) if placa else "",
                _norm(codigo) if codigo else "",
            )
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "USUARIO",
                    f"Asignacion repetida para {username}.",
                )
                continue
            vistos.add(llave)

            try:
                fecha_asignacion = _fecha_hora(datos.get("FECHA_ASIGNACION"))
            except ValueError as error:
                self.r.error(hoja, fila, "FECHA_ASIGNACION", str(error))
                continue

            self.asignaciones.append(
                {
                    "fila": fila,
                    "usuario": username,
                    "placa": placa,
                    "codigo": codigo,
                    "fecha_asignacion": fecha_asignacion,
                    "observaciones": _texto(datos.get("OBSERVACIONES")),
                    "activo": _booleano(datos.get("ACTIVO"), True),
                }
            )

    def validar_documentos_usuario(self):
        hoja = HOJAS["DOCUMENTOS_USUARIO"]
        if not self._requerir_columnas(
            hoja, ["USUARIO", "TIPO_DOCUMENTO", "FECHA_VENCIMIENTO"]
        ):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            username = _texto(datos.get("USUARIO"))
            tipo = _texto(datos.get("TIPO_DOCUMENTO"))
            if not username:
                self.r.error(hoja, fila, "USUARIO", "El usuario es obligatorio.")
                continue
            if not self._usuario_db(username) and _norm(
                username
            ) not in self._usuarios_por_nombre:
                self.r.error(
                    hoja, fila, "USUARIO", f"Usuario no registrado: {username}"
                )
                continue
            if not tipo:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    "El tipo de documento es obligatorio.",
                )
                continue
            if not self._existe_doc_usuario(tipo):
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    f"Documento de usuario inexistente: {tipo}",
                )
                continue
            llave = (_norm(username), _norm(tipo))
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "TIPO_DOCUMENTO",
                    f"Documento repetido para {username}: {tipo}",
                )
                continue
            vistos.add(llave)

            try:
                vencimiento = _fecha(
                    datos.get("FECHA_VENCIMIENTO"), obligatoria=True
                )
            except ValueError as error:
                self.r.error(hoja, fila, "FECHA_VENCIMIENTO", str(error))
                continue

            self.documentos_usuario.append(
                {
                    "fila": fila,
                    "usuario": username,
                    "tipo": tipo,
                    "fecha_vencimiento": vencimiento,
                    "archivo_url": _texto(datos.get("ARCHIVO_URL")),
                    "activo": _booleano(datos.get("ACTIVO"), True),
                }
            )

    def validar_campos_especiales(self):
        hoja = HOJAS["CAMPOS_ESPECIALES"]
        if not self._requerir_columnas(hoja, ["PLACA", "CAMPO", "VALOR"]):
            return

        vistos = set()
        for fila, datos in self._fila(hoja):
            placa = _texto_upper(datos.get("PLACA"))
            campo_nombre = _texto(datos.get("CAMPO"))
            valor = datos.get("VALOR")
            if not placa or not campo_nombre or _vacio(valor):
                self.r.error(
                    hoja,
                    fila,
                    "VALOR",
                    "PLACA, CAMPO y VALOR son obligatorios.",
                )
                continue
            vehiculo = self._resolver_vehiculo(placa)
            if not vehiculo:
                self.r.error(
                    hoja, fila, "PLACA", f"Vehiculo no registrado: {placa}"
                )
                continue

            if isinstance(vehiculo, dict):
                tipo_id = vehiculo["tipo_id"]
                tipo_nombre = vehiculo["tipo_nombre"]
            else:
                tipo_id = vehiculo.tipo_vehiculo_id
                tipo_nombre = (
                    vehiculo.tipo_vehiculo.nombre
                    if vehiculo.tipo_vehiculo
                    else ""
                )

            campo = self.db_campos.get((tipo_id, _norm(campo_nombre)))
            if not campo:
                disponibles = [
                    nombre
                    for (identificador, nombre) in self.db_campos.keys()
                    if identificador == tipo_id
                ]
                self.r.error(
                    hoja,
                    fila,
                    "CAMPO",
                    f"El campo '{campo_nombre}' no existe para el tipo "
                    f"{tipo_nombre}. Disponibles: "
                    + (", ".join(sorted(disponibles)) or "ninguno"),
                )
                continue

            if campo.tipo_dato == "date":
                try:
                    valor = _fecha(valor, obligatoria=True).isoformat()
                except ValueError as error:
                    self.r.error(hoja, fila, "VALOR", str(error))
                    continue
            elif campo.tipo_dato == "number":
                try:
                    valor = str(_decimal(valor, obligatorio=True))
                except ValueError as error:
                    self.r.error(hoja, fila, "VALOR", str(error))
                    continue
            else:
                valor = _texto(valor)

            llave = (_norm(placa), _norm(campo_nombre))
            if llave in vistos:
                self.r.error(
                    hoja,
                    fila,
                    "CAMPO",
                    f"Campo repetido para {placa}: {campo_nombre}",
                )
                continue
            vistos.add(llave)

            self.campos_especiales.append(
                {
                    "fila": fila,
                    "placa": placa,
                    "campo": campo,
                    "valor": valor,
                }
            )

    # ------------------------------------------------------------------
    # ADVERTENCIAS FINALES
    # ------------------------------------------------------------------

    def validar_cobertura(self):
        # Debe existir al menos un administrador en el archivo o en la base.
        hay_admin_db = any(
            usuario.rol
            and _norm(usuario.rol.nombre) in {"ADMIN", "ADMINISTRADOR"}
            for usuario in self.db_usuarios.values()
        )
        hay_admin_archivo = any(
            _norm(item["rol_nombre"]) in {"ADMIN", "ADMINISTRADOR"}
            for item in self.usuarios
        )
        if not hay_admin_db and not hay_admin_archivo:
            self.r.error(
                HOJAS["USUARIOS"],
                0,
                "ROL",
                "Debe incluir al menos un usuario con rol admin.",
            )

        # Vehiculos sin plan
        claves_con_plan = {
            _norm(item["placa"]) for item in self.plan_vehiculos
        }
        for item in self.vehiculos:
            if _norm(item["placa"]) not in claves_con_plan:
                existentes = VehiculoPlanItem.query.filter_by(
                    vehiculo_id=(
                        item["existente"].id
                        if item["existente"]
                        else -1
                    ),
                    activo=True,
                ).count()
                if not existentes:
                    self.r.advertir(
                        HOJAS["VEHICULOS"],
                        item["fila"],
                        f"{item['placa']} no tiene plan de mantenimiento asignado.",
                    )

        # Vehiculos sin documentos SOAT/TECNOMECANICA
        docs_por_placa = {}
        for doc in self.documentos_vehiculo:
            docs_por_placa.setdefault(_norm(doc["placa"]), set()).add(
                _norm(doc["tipo"])
            )
        for item in self.vehiculos:
            tipos = set(docs_por_placa.get(_norm(item["placa"]), set()))
            if item["existente"]:
                for doc in VehiculoDocumento.query.filter_by(
                    vehiculo_id=item["existente"].id
                ).all():
                    if doc.documento_tipo:
                        tipos.add(_norm(doc.documento_tipo.nombre))
            if "SOAT" not in tipos or "TECNOMECANICA" not in tipos:
                self.r.advertir(
                    HOJAS["VEHICULOS"],
                    item["fila"],
                    f"{item['placa']} no tiene SOAT y TECNOMECANICA en el archivo; "
                    "no generara alertas de esos documentos.",
                )

        # Operadores sin documentos
        usuarios_con_docs = {
            _norm(doc["usuario"]) for doc in self.documentos_usuario
        }
        for item in self.usuarios:
            if _norm(item["rol_nombre"]) == "OPERADOR":
                tiene_docs_db = False
                if item["existente"]:
                    tiene_docs_db = (
                        UsuarioDocumento.query.filter_by(
                            usuario_id=item["existente"].id
                        ).count()
                        > 0
                    )
                if (
                    _norm(item["username"]) not in usuarios_con_docs
                    and not tiene_docs_db
                ):
                    self.r.advertir(
                        HOJAS["USUARIOS"],
                        item["fila"],
                        f"El operador {item['username']} no tiene documentos cargados.",
                    )

        # Maquinaria sin plan
        codigos_con_plan = {
            _norm(item["codigo"]) for item in self.plan_maquinaria
        }
        for item in self.maquinaria:
            if _norm(item["codigo"]) not in codigos_con_plan:
                existentes = MaquinariaPlanItem.query.filter_by(
                    maquinaria_id=(
                        item["existente"].id if item["existente"] else -1
                    ),
                    activo=True,
                ).count()
                if not existentes:
                    self.r.advertir(
                        HOJAS["MAQUINARIA"],
                        item["fila"],
                        f"{item['codigo']} no tiene plan de mantenimiento asignado.",
                    )

    # ------------------------------------------------------------------
    # APLICACION
    # ------------------------------------------------------------------

    def _aplicar_catalogos(self):
        for clave, item in self.catalogos["tipos_vehiculo"].items():
            existente = self.db_tipos_vehiculo.get(clave)
            if existente:
                existente.codigo = item["codigo"] or existente.codigo
                existente.es_automotor = item["es_automotor"]
                existente.descripcion = item.get("descripcion")
                existente.activo = item.get("activo", True)
                self.r.contar("tipos_vehiculo", actualizados=1)
                self.db_tipos_vehiculo[clave] = existente
            else:
                codigo = item["codigo"] or self._codigo_desde_nombre(
                    item["nombre"]
                )
                nuevo = TipoVehiculo(
                    nombre=item["nombre"],
                    codigo=codigo,
                    es_automotor=item["es_automotor"],
                    descripcion=item.get("descripcion"),
                    activo=item.get("activo", True),
                )
                db.session.add(nuevo)
                self.db_tipos_vehiculo[clave] = nuevo
                self.r.contar("tipos_vehiculo", creados=1)
        db.session.flush()

        for clave, item in self.catalogos["tipos_maquinaria"].items():
            existente = self.db_tipos_maquinaria.get(clave)
            if existente:
                existente.activo = item["activo"]
                self.r.contar("tipos_maquinaria", actualizados=1)
            else:
                db.session.add(
                    TipoMaquinaria(
                        nombre=item["nombre"], activo=item["activo"]
                    )
                )
                self.r.contar("tipos_maquinaria", creados=1)
        db.session.flush()

        for clave, item in self.catalogos["sistemas"].items():
            existente = self.db_sistemas.get(clave)
            if existente:
                existente.activo = item["activo"]
                self.r.contar("sistemas", actualizados=1)
            else:
                db.session.add(
                    SistemaVehiculo(
                        nombre=item["nombre"], activo=item["activo"]
                    )
                )
                self.r.contar("sistemas", creados=1)
        db.session.flush()

        for clave, item in self.catalogos["tipos_operador"].items():
            existente = self.db_tipos_operador.get(clave)
            if existente:
                existente.activo = item["activo"]
                self.r.contar("tipos_operador", actualizados=1)
            else:
                db.session.add(
                    TipoOperador(
                        nombre=item["nombre"], activo=item["activo"]
                    )
                )
                self.r.contar("tipos_operador", creados=1)
        db.session.flush()

        for clave, item in self.catalogos["docs_vehiculo"].items():
            existente = self.db_docs_vehiculo.get(clave)
            if existente:
                existente.requiere_numero = item["requiere_numero"]
                self.r.contar("docs_vehiculo", actualizados=1)
            else:
                db.session.add(
                    DocumentoTipo(
                        nombre=item["nombre"],
                        requiere_numero=item["requiere_numero"],
                    )
                )
                self.r.contar("docs_vehiculo", creados=1)
        db.session.flush()

        for clave, item in self.catalogos["docs_usuario"].items():
            existente = self.db_docs_usuario.get(clave)
            if existente:
                existente.obligatorio = item["obligatorio"]
                existente.activo = item["activo"]
                self.r.contar("docs_usuario", actualizados=1)
            else:
                db.session.add(
                    UsuarioDocumentoTipo(
                        nombre=item["nombre"],
                        obligatorio=item["obligatorio"],
                        activo=item["activo"],
                    )
                )
                self.r.contar("docs_usuario", creados=1)
        db.session.flush()

        # Refrescar mapas con ids recien creados
        self._recargar_catalogos()

    def _codigo_desde_nombre(self, nombre):
        codigo = re.sub(r"[^A-Z0-9]+", "_", _norm(nombre)).strip("_")
        return codigo[:20] or "TIPO"

    def _recargar_catalogos(self):
        db.session.flush()
        self.db_tipos_vehiculo = {
            _norm(item.nombre): item for item in TipoVehiculo.query.all()
        }
        self.db_tipos_maquinaria = {
            _norm(item.nombre): item for item in TipoMaquinaria.query.all()
        }
        self.db_sistemas = {
            _norm(item.nombre): item for item in SistemaVehiculo.query.all()
        }
        self.db_tipos_operador = {
            _norm(item.nombre): item for item in TipoOperador.query.all()
        }
        self.db_docs_vehiculo = {
            _norm(item.nombre): item for item in DocumentoTipo.query.all()
        }
        self.db_docs_usuario = {
            _norm(item.nombre): item
            for item in UsuarioDocumentoTipo.query.all()
        }
        self.db_roles = {_norm(item.nombre): item for item in Rol.query.all()}

    def _rol(self, nombre):
        clave = _norm(nombre)
        rol = self.db_roles.get(clave)
        if not rol:
            rol = Rol(nombre=nombre.strip().lower())
            db.session.add(rol)
            db.session.flush()
            self.db_roles[clave] = rol
        return rol

    def _tipo_operador(self, nombre):
        if not nombre:
            return None
        clave = _norm(nombre)
        tipo = self.db_tipos_operador.get(clave)
        if not tipo:
            tipo = TipoOperador(nombre=nombre, activo=True)
            db.session.add(tipo)
            db.session.flush()
            self.db_tipos_operador[clave] = tipo
        return tipo

    def _aplicar_usuarios(self):
        for item in self.usuarios:
            existente = item["existente"]
            rol = self._rol(item["rol_nombre"])
            tipo_operador = (
                self._tipo_operador(item["tipo_operador"])
                if _norm(item["rol_nombre"]) == "OPERADOR"
                else None
            )
            if existente:
                existente.nombre = item["nombre"]
                existente.email = item["email"]
                existente.telefono = item["telefono"]
                existente.role_id = rol.id
                existente.tipo_operador_id = (
                    tipo_operador.id if tipo_operador else None
                )
                existente.activo = item["activo"]
                if item["password"]:
                    existente.set_password(item["password"])
                item["objeto"] = existente
                self.r.contar("usuarios", actualizados=1)
            else:
                nuevo = Usuario(
                    nombre=item["nombre"],
                    username=item["username"],
                    email=item["email"],
                    telefono=item["telefono"],
                    role_id=rol.id,
                    tipo_operador_id=(
                        tipo_operador.id if tipo_operador else None
                    ),
                    activo=item["activo"],
                )
                nuevo.set_password(item["password"])
                db.session.add(nuevo)
                item["objeto"] = nuevo
                self.r.contar("usuarios", creados=1)
        db.session.flush()
        self.db_usuarios = {_norm(item.username): item for item in Usuario.query.all()}

    def _plan_item_obj(self, item):
        if "db" in item:
            return item["db"]
        existente = None
        for candidato in self.db_plan_items:
            if _norm(candidato.nombre) != _norm(item["nombre"]):
                continue
            if _norm(candidato.tipo_activo) != _norm(item["tipo_activo"]):
                continue
            if candidato.tipo_vehiculo_id != self._tipo_vehiculo_id(
                item.get("tipo_vehiculo")
            ):
                continue
            if candidato.tipo_maquinaria_id != self._tipo_maquinaria_id(
                item.get("tipo_maquinaria")
            ):
                continue
            existente = candidato
            break

        if existente:
            existente.sistema = item["sistema"]
            existente.descripcion = item["descripcion"]
            existente.tipo_mantenimiento = item["tipo_mantenimiento"]
            existente.tipo_activo = item["tipo_activo"]
            existente.tipo_vehiculo_id = self._tipo_vehiculo_id(
                item.get("tipo_vehiculo")
            )
            existente.tipo_maquinaria_id = self._tipo_maquinaria_id(
                item.get("tipo_maquinaria")
            )
            existente.tipo_control = item["tipo_control"]
            existente.frecuencia_valor = item["frecuencia_valor"]
            existente.alerta_valor = item["alerta_valor"]
            existente.obligatorio = item["obligatorio"]
            existente.activo = item["activo"]
            item["objeto"] = existente
            self.r.contar("plan_items", actualizados=1)
            return existente

        nuevo = PlanItem(
            sistema=item["sistema"],
            nombre=item["nombre"],
            descripcion=item["descripcion"],
            tipo_mantenimiento=item["tipo_mantenimiento"],
            tipo_activo=item["tipo_activo"],
            tipo_vehiculo_id=self._tipo_vehiculo_id(
                item.get("tipo_vehiculo")
            ),
            tipo_maquinaria_id=self._tipo_maquinaria_id(
                item.get("tipo_maquinaria")
            ),
            tipo_control=item["tipo_control"],
            frecuencia_valor=item["frecuencia_valor"],
            alerta_valor=item["alerta_valor"],
            obligatorio=item["obligatorio"],
            activo=item["activo"],
        )
        db.session.add(nuevo)
        item["objeto"] = nuevo
        self.r.contar("plan_items", creados=1)
        return nuevo

    def _aplicar_plan_items(self):
        for item in self.plan_items:
            self._plan_item_obj(item)
        db.session.flush()
        self.db_plan_items = PlanItem.query.all()

    def _aplicar_vehiculos(self):
        for item in self.vehiculos:
            tipo_id = self._tipo_vehiculo_id(item["tipo_nombre"])
            existente = item["existente"]
            if existente:
                existente.tipo_vehiculo_id = tipo_id
                existente.marca = item["marca"]
                existente.linea = item["linea"]
                existente.modelo = item["modelo"]
                existente.color = item["color"]
                existente.vin = item["vin"]
                existente.numero_chasis = item["numero_chasis"]
                existente.numero_motor = item["numero_motor"]
                existente.propietario = item["propietario"]
                existente.cc_propietario = item["cc_propietario"]
                existente.conductor = item["conductor"]
                existente.cc_conductor = item["cc_conductor"]
                existente.servicio = item["servicio"]
                existente.km_actual = item["km_actual"]
                existente.gps_id = item["gps_id"]
                existente.estado = item["estado"]
                existente.activo = item["activo"]
                existente.notas = item["notas"]
                existente.foto_url = item["foto_url"]
                existente.tarjeta_registro = item["tarjeta_registro"]
                existente.ficha_tecnica = item["ficha_tecnica"]
                if existente.km_base_control is None:
                    existente.km_base_control = item["km_actual"]
                if existente.km_gps_inicial is None:
                    existente.km_gps_inicial = existente.km_gps or 0
                if not existente.fecha_proxima_verificacion:
                    existente.fecha_proxima_verificacion = (
                        date.today() + timedelta(days=15)
                    )
                item["objeto"] = existente
                self.r.contar("vehiculos", actualizados=1)
            else:
                nuevo = Vehiculo(
                    placa=item["placa"],
                    tipo_vehiculo_id=tipo_id,
                    marca=item["marca"],
                    linea=item["linea"],
                    modelo=item["modelo"],
                    color=item["color"],
                    vin=item["vin"],
                    numero_chasis=item["numero_chasis"],
                    numero_motor=item["numero_motor"],
                    propietario=item["propietario"],
                    cc_propietario=item["cc_propietario"],
                    conductor=item["conductor"],
                    cc_conductor=item["cc_conductor"],
                    servicio=item["servicio"],
                    km_actual=item["km_actual"],
                    gps_id=item["gps_id"],
                    estado=item["estado"],
                    activo=item["activo"],
                    notas=item["notas"],
                    foto_url=item["foto_url"],
                    tarjeta_registro=item["tarjeta_registro"],
                    ficha_tecnica=item["ficha_tecnica"],
                    km_base_control=item["km_actual"],
                    km_gps_inicial=0,
                    fecha_proxima_verificacion=(
                        date.today() + timedelta(days=15)
                    ),
                    requiere_verificacion_km=False,
                )
                db.session.add(nuevo)
                item["objeto"] = nuevo
                self.r.contar("vehiculos", creados=1)
        db.session.flush()
        self.db_vehiculos = {
            _norm(item.placa): item for item in Vehiculo.query.all()
        }

    def _doc_tipo(self, nombre):
        clave = _norm(nombre)
        tipo = self.db_docs_vehiculo.get(clave)
        if not tipo:
            tipo = DocumentoTipo(nombre=nombre)
            db.session.add(tipo)
            db.session.flush()
            self.db_docs_vehiculo[clave] = tipo
        return tipo

    def _aplicar_documentos_vehiculo(self):
        for item in self.documentos_vehiculo:
            vehiculo = self.db_vehiculos.get(_norm(item["placa"]))
            if not vehiculo:
                continue
            tipo = self._doc_tipo(item["tipo"])
            existente = (
                VehiculoDocumento.query.filter_by(
                    vehiculo_id=vehiculo.id,
                    documento_tipo_id=tipo.id,
                )
                .order_by(VehiculoDocumento.id.desc())
                .first()
            )
            if existente:
                existente.numero = item["numero"]
                existente.fecha_expedicion = item["fecha_expedicion"]
                existente.fecha_vencimiento = item["fecha_vencimiento"]
                existente.archivo_url = item["archivo_url"]
                self.r.contar("documentos_vehiculo", actualizados=1)
            else:
                db.session.add(
                    VehiculoDocumento(
                        vehiculo_id=vehiculo.id,
                        documento_tipo_id=tipo.id,
                        numero=item["numero"],
                        fecha_expedicion=item["fecha_expedicion"],
                        fecha_vencimiento=item["fecha_vencimiento"],
                        archivo_url=item["archivo_url"],
                    )
                )
                self.r.contar("documentos_vehiculo", creados=1)
        db.session.flush()

    def _aplicar_plan_vehiculos(self):
        for item in self.plan_vehiculos:
            vehiculo = self.db_vehiculos.get(_norm(item["placa"]))
            if not vehiculo:
                continue
            plan_item = (
                item["item"]["objeto"]
                if "objeto" in item["item"]
                else item["item"].get("db")
            )
            if plan_item is None and "db" in item["item"]:
                plan_item = item["item"]["db"]
            if plan_item is None:
                # Buscar por nombre en la base ya recargada
                for candidato in self.db_plan_items:
                    if _norm(candidato.nombre) == _norm(item["item"]["nombre"]):
                        plan_item = candidato
                        break
            if not plan_item:
                continue

            existente = VehiculoPlanItem.query.filter_by(
                vehiculo_id=vehiculo.id,
                plan_item_id=plan_item.id,
            ).first()
            if existente:
                existente.tipo_control = item["tipo_control"]
                existente.frecuencia_valor = item["frecuencia_valor"]
                existente.alerta_valor = item["alerta_valor"]
                existente.ultimo_km = item["ultimo_km"]
                existente.ultima_fecha = item["ultima_fecha"]
                existente.activo = item["activo"]
                self.r.contar("plan_vehiculos", actualizados=1)
            else:
                db.session.add(
                    VehiculoPlanItem(
                        vehiculo_id=vehiculo.id,
                        plan_item_id=plan_item.id,
                        tipo_control=item["tipo_control"],
                        frecuencia_valor=item["frecuencia_valor"],
                        alerta_valor=item["alerta_valor"],
                        ultimo_km=item["ultimo_km"],
                        ultima_fecha=item["ultima_fecha"],
                        activo=item["activo"],
                    )
                )
                self.r.contar("plan_vehiculos", creados=1)
        db.session.flush()

    def _aplicar_maquinaria(self):
        for item in self.maquinaria:
            tipo_id = self._tipo_maquinaria_id(item["tipo_nombre"])
            existente = item["existente"]
            if existente:
                existente.tipo_maquinaria_id = tipo_id
                existente.marca = item["marca"]
                existente.modelo = item["modelo"]
                existente.linea = item["linea"]
                existente.horometro_actual = item["horometro_actual"]
                existente.operador = item["operador"]
                existente.gps_id = item["gps_id"]
                existente.estado = item["estado"]
                existente.activo = item["activo"]
                existente.notas = item["notas"]
                existente.foto_url = item["foto_url"]
                existente.tarjeta_registro = item["tarjeta_registro"]
                existente.ficha_tecnica = item["ficha_tecnica"]
                item["objeto"] = existente
                self.r.contar("maquinaria", actualizados=1)
            else:
                nuevo = Maquinaria(
                    codigo=item["codigo"],
                    tipo_maquinaria_id=tipo_id,
                    marca=item["marca"],
                    modelo=item["modelo"],
                    linea=item["linea"],
                    horometro_actual=item["horometro_actual"],
                    operador=item["operador"],
                    gps_id=item["gps_id"],
                    estado=item["estado"],
                    activo=item["activo"],
                    notas=item["notas"],
                    foto_url=item["foto_url"],
                    tarjeta_registro=item["tarjeta_registro"],
                    ficha_tecnica=item["ficha_tecnica"],
                )
                db.session.add(nuevo)
                item["objeto"] = nuevo
                self.r.contar("maquinaria", creados=1)
        db.session.flush()
        self.db_maquinaria = {
            _norm(item.codigo): item for item in Maquinaria.query.all()
        }

    def _aplicar_documentos_maquinaria(self):
        for item in self.documentos_maquinaria:
            maquina = self.db_maquinaria.get(_norm(item["codigo"]))
            if not maquina:
                continue
            tipo = self._doc_tipo(item["tipo"])
            existente = (
                MaquinariaDocumento.query.filter_by(
                    maquinaria_id=maquina.id,
                    documento_tipo_id=tipo.id,
                )
                .order_by(MaquinariaDocumento.id.desc())
                .first()
            )
            if existente:
                existente.numero = item["numero"]
                existente.fecha_expedicion = item["fecha_expedicion"]
                existente.fecha_vencimiento = item["fecha_vencimiento"]
                existente.archivo_url = item["archivo_url"]
                self.r.contar("documentos_maquinaria", actualizados=1)
            else:
                db.session.add(
                    MaquinariaDocumento(
                        maquinaria_id=maquina.id,
                        documento_tipo_id=tipo.id,
                        numero=item["numero"],
                        fecha_expedicion=item["fecha_expedicion"],
                        fecha_vencimiento=item["fecha_vencimiento"],
                        archivo_url=item["archivo_url"],
                    )
                )
                self.r.contar("documentos_maquinaria", creados=1)
        db.session.flush()

    def _aplicar_plan_maquinaria(self):
        for item in self.plan_maquinaria:
            maquina = self.db_maquinaria.get(_norm(item["codigo"]))
            if not maquina:
                continue
            plan_item = item["item"].get("objeto") or item["item"].get("db")
            if plan_item is None:
                for candidato in self.db_plan_items:
                    if _norm(candidato.nombre) == _norm(item["item"]["nombre"]):
                        plan_item = candidato
                        break
            if not plan_item:
                continue
            existente = MaquinariaPlanItem.query.filter_by(
                maquinaria_id=maquina.id,
                plan_item_id=plan_item.id,
            ).first()
            if existente:
                existente.frecuencia_horas = item["frecuencia_horas"]
                existente.alerta_horas = item["alerta_horas"]
                existente.horas_base = item["horas_base"]
                existente.ultima_horas = item["ultima_horas"]
                existente.ultima_fecha = item["ultima_fecha"]
                existente.activo = item["activo"]
                self.r.contar("plan_maquinaria", actualizados=1)
            else:
                db.session.add(
                    MaquinariaPlanItem(
                        maquinaria_id=maquina.id,
                        plan_item_id=plan_item.id,
                        frecuencia_horas=item["frecuencia_horas"],
                        alerta_horas=item["alerta_horas"],
                        horas_base=item["horas_base"],
                        ultima_horas=item["ultima_horas"],
                        ultima_fecha=item["ultima_fecha"],
                        activo=item["activo"],
                    )
                )
                self.r.contar("plan_maquinaria", creados=1)
        db.session.flush()

    def _usuario_obj(self, username):
        return self.db_usuarios.get(_norm(username))

    def _aplicar_asociaciones(self):
        ahora = datetime.now()
        for item in self.asociaciones:
            cabezote = self.db_vehiculos.get(_norm(item["cabezote"]))
            remolque = self.db_vehiculos.get(_norm(item["no_automotor"]))
            if not cabezote or not remolque:
                continue

            # Solo una asociacion activa por cabezote
            otras = AsociacionVehiculo.query.filter_by(
                cabezote_id=cabezote.id, activo=True
            ).all()
            for otra in otras:
                if otra.no_automotor_id != remolque.id:
                    otra.activo = False
                    otra.fecha_fin = ahora
                    self.r.advertir(
                        HOJAS["ASOCIACIONES"],
                        item["fila"],
                        f"Se desactivo la asociacion previa del cabezote {item['cabezote']}.",
                    )

            existente = AsociacionVehiculo.query.filter_by(
                cabezote_id=cabezote.id,
                no_automotor_id=remolque.id,
            ).first()
            usuario = self._usuario_obj(item["usuario"])
            if existente:
                existente.activo = item["activo"]
                existente.fecha_inicio = (
                    item["fecha_inicio"] or existente.fecha_inicio or ahora
                )
                existente.fecha_fin = item["fecha_fin"]
                existente.usuario_id = usuario.id if usuario else None
                existente.lugar = item["lugar"]
                existente.observaciones = item["observaciones"]
                existente.km_cabezote_inicial = item["km_cabezote_inicial"]
                existente.ultima_lectura_cabezote = item[
                    "ultima_lectura_cabezote"
                ]
                existente.km_no_automotor_inicial = item[
                    "km_no_automotor_inicial"
                ]
                self.r.contar("asociaciones", actualizados=1)
            else:
                db.session.add(
                    AsociacionVehiculo(
                        cabezote_id=cabezote.id,
                        no_automotor_id=remolque.id,
                        activo=item["activo"],
                        fecha_inicio=item["fecha_inicio"] or ahora,
                        fecha_fin=item["fecha_fin"],
                        usuario_id=usuario.id if usuario else None,
                        lugar=item["lugar"],
                        observaciones=item["observaciones"],
                        km_cabezote_inicial=item["km_cabezote_inicial"],
                        ultima_lectura_cabezote=item[
                            "ultima_lectura_cabezote"
                        ],
                        km_no_automotor_inicial=item[
                            "km_no_automotor_inicial"
                        ],
                    )
                )
                self.r.contar("asociaciones", creados=1)
        db.session.flush()

    def _aplicar_asignaciones(self):
        ahora = datetime.now()
        for item in self.asignaciones:
            usuario = self._usuario_obj(item["usuario"])
            if not usuario:
                continue

            vehiculo = (
                self.db_vehiculos.get(_norm(item["placa"]))
                if item["placa"]
                else None
            )
            maquina = (
                self.db_maquinaria.get(_norm(item["codigo"]))
                if item["codigo"]
                else None
            )
            if not vehiculo and not maquina:
                continue

            es_admin = bool(
                usuario.rol
                and _norm(usuario.rol.nombre) in ROLES_ADMIN
            )

            existente = ActivoOperador.query.filter_by(
                usuario_id=usuario.id,
                vehiculo_id=vehiculo.id if vehiculo else None,
                maquinaria_id=maquina.id if maquina else None,
            ).first()

            if existente:
                existente.observaciones = item["observaciones"]
                existente.fecha_asignacion = (
                    item["fecha_asignacion"] or existente.fecha_asignacion
                )
                existente.activo = item["activo"]
                existente.fecha_fin = None if item["activo"] else ahora
                self.r.contar("asignaciones", actualizados=1)
                continue

            # Operador: un solo activo
            if not es_admin:
                anteriores = ActivoOperador.query.filter_by(
                    usuario_id=usuario.id, activo=True
                ).all()
                for anterior in anteriores:
                    anterior.activo = False
                    anterior.fecha_fin = ahora
                    self.r.advertir(
                        HOJAS["ASIGNACIONES"],
                        item["fila"],
                        f"Se desactivo la asignacion previa de {item['usuario']}.",
                    )

            # Activo ocupado por un operador distinto
            filtro = (
                {"vehiculo_id": vehiculo.id}
                if vehiculo
                else {"maquinaria_id": maquina.id}
            )
            ocupado = ActivoOperador.query.filter_by(
                activo=True, **filtro
            ).first()
            if ocupado and ocupado.usuario_id != usuario.id:
                dueno = Usuario.query.get(ocupado.usuario_id)
                dueno_admin = bool(
                    dueno
                    and dueno.rol
                    and _norm(dueno.rol.nombre) in ROLES_ADMIN
                )
                if not es_admin or not dueno_admin:
                    ocupado.activo = False
                    ocupado.fecha_fin = ahora
                    self.r.advertir(
                        HOJAS["ASIGNACIONES"],
                        item["fila"],
                        f"Se desactivo la asignacion previa del activo "
                        f"{item['placa'] or item['codigo']}.",
                    )

            db.session.add(
                ActivoOperador(
                    usuario_id=usuario.id,
                    vehiculo_id=vehiculo.id if vehiculo else None,
                    maquinaria_id=maquina.id if maquina else None,
                    activo=item["activo"],
                    fecha_asignacion=item["fecha_asignacion"] or ahora,
                    observaciones=item["observaciones"],
                )
            )
            self.r.contar("asignaciones", creados=1)
        db.session.flush()

    def _aplicar_documentos_usuario(self):
        for item in self.documentos_usuario:
            usuario = self._usuario_obj(item["usuario"])
            if not usuario:
                continue
            clave = _norm(item["tipo"])
            tipo = self.db_docs_usuario.get(clave)
            if not tipo:
                tipo = UsuarioDocumentoTipo(
                    nombre=item["tipo"], obligatorio=True, activo=True
                )
                db.session.add(tipo)
                db.session.flush()
                self.db_docs_usuario[clave] = tipo

            existente = (
                UsuarioDocumento.query.filter_by(
                    usuario_id=usuario.id,
                    documento_tipo_id=tipo.id,
                )
                .order_by(UsuarioDocumento.id.desc())
                .first()
            )
            if existente:
                existente.fecha_vencimiento = item["fecha_vencimiento"]
                existente.archivo_url = item["archivo_url"]
                existente.activo = item["activo"]
                self.r.contar("documentos_usuario", actualizados=1)
            else:
                db.session.add(
                    UsuarioDocumento(
                        usuario_id=usuario.id,
                        documento_tipo_id=tipo.id,
                        fecha_vencimiento=item["fecha_vencimiento"],
                        archivo_url=item["archivo_url"],
                        activo=item["activo"],
                    )
                )
                self.r.contar("documentos_usuario", creados=1)
        db.session.flush()

    def _aplicar_campos_especiales(self):
        for item in self.campos_especiales:
            vehiculo = self.db_vehiculos.get(_norm(item["placa"]))
            if not vehiculo:
                continue
            existente = VehiculoCampoValor.query.filter_by(
                vehiculo_id=vehiculo.id,
                campo_id=item["campo"].id,
            ).first()
            if existente:
                existente.valor = item["valor"]
                self.r.contar("campos_especiales", actualizados=1)
            else:
                db.session.add(
                    VehiculoCampoValor(
                        vehiculo_id=vehiculo.id,
                        campo_id=item["campo"].id,
                        valor=item["valor"],
                    )
                )
                self.r.contar("campos_especiales", creados=1)
        db.session.flush()

    # ------------------------------------------------------------------
    # ORQUESTACION
    # ------------------------------------------------------------------

    def validar(self):
        if not self.cargar():
            return False
        self.validar_catalogos()
        self.validar_usuarios()
        self.validar_vehiculos()
        self.validar_documentos_vehiculo()
        self.validar_plan_items()
        self.validar_plan_vehiculos()
        self.validar_maquinaria()
        self.validar_documentos_maquinaria()
        self.validar_plan_maquinaria()
        self.validar_asociaciones()
        self.validar_asignaciones()
        self.validar_documentos_usuario()
        self.validar_campos_especiales()
        self.validar_cobertura()
        return True

    def previsualizar(self):
        self.r.contar("usuarios", creados=len(self.usuarios))
        self.r.contar("vehiculos", creados=len(self.vehiculos))
        self.r.contar(
            "documentos_vehiculo", creados=len(self.documentos_vehiculo)
        )
        self.r.contar("plan_items", creados=len(self.plan_items))
        self.r.contar("plan_vehiculos", creados=len(self.plan_vehiculos))
        self.r.contar("maquinaria", creados=len(self.maquinaria))
        self.r.contar(
            "documentos_maquinaria", creados=len(self.documentos_maquinaria)
        )
        self.r.contar("plan_maquinaria", creados=len(self.plan_maquinaria))
        self.r.contar("asociaciones", creados=len(self.asociaciones))
        self.r.contar("asignaciones", creados=len(self.asignaciones))
        self.r.contar(
            "documentos_usuario", creados=len(self.documentos_usuario)
        )
        self.r.contar(
            "campos_especiales", creados=len(self.campos_especiales)
        )

    def aplicar(self):
        self._aplicar_catalogos()
        self._aplicar_usuarios()
        self._aplicar_plan_items()
        self._aplicar_vehiculos()
        self._aplicar_documentos_vehiculo()
        self._aplicar_plan_vehiculos()
        self._aplicar_maquinaria()
        self._aplicar_documentos_maquinaria()
        self._aplicar_plan_maquinaria()
        self._aplicar_asociaciones()
        self._aplicar_asignaciones()
        self._aplicar_documentos_usuario()
        self._aplicar_campos_especiales()


# ===========================================================================
# API PUBLICA DEL SERVICIO
# ===========================================================================

def importar_parametrizacion_service(archivo, simular=False, usuario=None):
    """Valida y carga la plantilla maestra. Devuelve un diccionario."""
    try:
        wb = _cargar_workbook(archivo)
    except Exception as error:
        return {
            "ok": False,
            "simulado": simular,
            "errores": [
                {
                    "hoja": "",
                    "fila": 0,
                    "columna": "",
                    "mensaje": f"No se pudo abrir el archivo: {error}",
                }
            ],
            "advertencias": [],
            "resumen": {},
            "total_errores": 1,
            "total_advertencias": 0,
        }

    importador = ImportadorParametrizacion(wb)
    importador.r.simulado = simular

    if not importador.validar():
        resultado = importador.r.to_dict()
        resultado["ok"] = False
        return resultado

    if importador.r.errores:
        return importador.r.to_dict()

    if simular:
        importador.previsualizar()
        importador.r.simulado = True
        return importador.r.to_dict()

    try:
        importador.aplicar()
        db.session.commit()
    except Exception as error:
        db.session.rollback()
        importador.r.errores.append(
            {
                "hoja": "",
                "fila": 0,
                "columna": "",
                "mensaje": f"Error guardando los datos: {error}",
            }
        )
        return importador.r.to_dict()

    try:
        registrar_movimiento(
            accion="IMPORTAR",
            modulo="importador",
            entidad="parametrizacion",
            entidad_id=None,
            descripcion="Carga de plantilla de parametrizacion del sistema",
            datos_despues=importador.r.resumen,
            usuario=usuario,
        )
    except Exception:
        pass

    return importador.r.to_dict()
