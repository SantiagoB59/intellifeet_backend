"""Plantillas HTML de correo para las solicitudes de demostración.

El diseño usa tablas y estilos en línea para conservar la apariencia en
Gmail, Outlook, Apple Mail y clientes móviles. Cada correo incluye además
una versión en texto plano como respaldo.

Dos plantillas:
  * Confirmación al prospecto (imagen de marca + pasos + beneficios).
  * Notificación administrativa al equipo comercial (datos + acciones).
"""

import html
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from flask import current_app


# =====================================================
# DATOS DE LA MARCA
# =====================================================

SITIO = (
    os.getenv("INTELLIFEET_SITE_URL")
    or "https://intellifleet.sbtechgroup.com"
).rstrip("/")

PANEL = f"{SITIO}/dashboard/solicitudes-demo"
PRIVACIDAD = f"{SITIO}/privacidad"

WHATSAPP = os.getenv("MAIL_DEMO_WHATSAPP") or "573213385377"
WHATSAPP_VISIBLE = "+57 321 338 5377"

CORREO_CONTACTO = (
    os.getenv("MAIL_DEMO_CONTACT_EMAIL")
    or "ferneysantiagobonillacamargo@gmail.com"
)

LOGO_CID = "logo_intellifeet"
LOGO_RUTA = "static/intellifeet.png"

# Paleta alineada con la landing de IntelliFeet.
NAVY = "#0b1220"
AZUL = "#2563eb"
AZUL_CLARO = "#38bdf8"
VERDE = "#16a34a"
VERDE_WHATSAPP = "#25d366"
TEXTO = "#0f172a"
GRIS = "#64748b"
GRIS_CLARO = "#94a3b8"
BORDE = "#e2e8f0"
FONDO = "#f8fafc"

ZONA_COLOMBIA = timezone(timedelta(hours=-5))

OPERACIONES = {
    "transporte": "Transporte de carga",
    "construccion": "Construcción",
    "logistica": "Logística",
    "industrial": "Operación industrial",
    "otro": "Otro",
}


# =====================================================
# UTILIDADES
# =====================================================

def _e(valor) -> str:
    """Escapa cualquier valor antes de insertarlo en el HTML."""
    return html.escape("" if valor is None else str(valor))


def _linea(valor, maximo: int = 160) -> str:
    """Normaliza un texto para usarlo en asuntos (sin saltos de línea)."""
    texto = re.sub(r"\s+", " ", str(valor or "")).strip()
    return texto[:maximo]


def _nombre_pila(nombre: str) -> str:
    partes = str(nombre or "").strip().split()
    return partes[0] if partes else ""


def _fecha(valor) -> str:
    if not valor:
        return "No registrada"
    if isinstance(valor, str):
        return valor
    return valor.strftime("%d/%m/%Y · %H:%M")


def _operacion(valor) -> str:
    if not valor:
        return "No indicado"
    clave = str(valor).strip().lower()
    if clave in OPERACIONES:
        return OPERACIONES[clave]
    return clave.replace("_", " ").capitalize()


def _origen(valor) -> str:
    if not valor:
        return "Landing"
    clave = str(valor).strip()
    if clave == "landing-demo":
        return "Landing · Solicitar demostración"
    return clave.replace("-", " ").replace("_", " ").capitalize()


def _cantidad(cantidad) -> str:
    if not cantidad:
        return "No indicada"
    numero = f"{int(cantidad):,}".replace(",", ".")
    return f"{numero} vehículos / equipos"


def _numero_e164(telefono: str) -> str:
    """Normaliza un teléfono colombiano al formato internacional."""
    digitos = re.sub(r"\D", "", telefono or "")
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if len(digitos) == 11 and digitos.startswith("0"):
        digitos = digitos[1:]
    if len(digitos) == 10:
        digitos = "57" + digitos
    return digitos


def whatsapp_url(telefono: str, mensaje: str = "") -> str:
    """Enlace de WhatsApp para contactar a una persona."""
    digitos = _numero_e164(telefono)
    url = f"https://wa.me/{digitos}"
    if mensaje:
        url += f"?text={quote(mensaje)}"
    return url


def _whatsapp_empresa(mensaje: str) -> str:
    return whatsapp_url(WHATSAPP, mensaje)


def _tel_url(telefono: str) -> str:
    digitos = _numero_e164(telefono)
    return f"tel:+{digitos}" if digitos else ""


def _mailto(correo: str, asunto: str = "") -> str:
    url = f"mailto:{correo or ''}"
    if asunto:
        url += f"?subject={quote(asunto)}"
    return url


def _referencia(solicitud) -> str:
    fecha = getattr(solicitud, "created_at", None)
    if not isinstance(fecha, datetime):
        fecha = datetime.now(ZONA_COLOMBIA)
    identificador = getattr(solicitud, "id", None)
    sufijo = f"{identificador:04d}" if isinstance(identificador, int) else "0000"
    return f"IF-{fecha.strftime('%Y%m%d')}-{sufijo}"


def _prioridad(solicitud):
    """Clasifica la oportunidad según el tamaño de la flota indicada."""
    cantidad = getattr(solicitud, "cantidad_vehiculos", None)

    if cantidad and cantidad >= 50:
        return (
            "Alta prioridad",
            "50 o más vehículos / equipos",
            "#dc2626",
        )

    if cantidad and cantidad >= 10:
        return (
            "Prioridad media",
            "Entre 10 y 49 vehículos / equipos",
            "#d97706",
        )

    if cantidad:
        return (
            "Prioridad estándar",
            "Menos de 10 vehículos / equipos",
            AZUL,
        )

    return (
        "Por calificar",
        "No indicó cantidad de vehículos / equipos",
        GRIS,
    )


def adjuntar_logo(msg) -> bool:
    """Adjunta el logo como imagen en línea. Devuelve False si no existe."""
    try:
        with current_app.open_resource(LOGO_RUTA) as imagen:
            msg.attach(
                "intellifeet.png",
                "image/png",
                imagen.read(),
                "inline",
                headers={"Content-ID": f"<{LOGO_CID}>"},
            )
        return True
    except OSError:
        current_app.logger.warning(
            "No se encontró el logo en %s; se usará la marca en texto.",
            LOGO_RUTA,
        )
        return False


# =====================================================
# PIEZAS DE DISEÑO
# =====================================================

def _boton(
    url: str,
    texto: str,
    fondo: str = AZUL,
    color: str = "#ffffff",
    borde: str = "",
) -> str:
    estilo_borde = f"border:1px solid {borde};" if borde else ""

    return f"""
    <table role="presentation" border="0" cellpadding="0" cellspacing="0" align="center" style="border-collapse:separate;">
      <tr>
        <td align="center" bgcolor="{fondo}" style="border-radius:8px;{estilo_borde}">
          <a href="{_e(url)}" target="_blank"
             style="display:inline-block;padding:13px 28px;font-family:'Segoe UI',Arial,sans-serif;
                    font-size:14px;font-weight:700;line-height:18px;color:{color};
                    text-decoration:none;border-radius:8px;">
            {_e(texto)}
          </a>
        </td>
      </tr>
    </table>
    """


def _documento(titulo: str, preheader: str, contenido: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="es" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="x-apple-disable-message-reformatting">
  <meta name="color-scheme" content="light">
  <meta name="supported-color-schemes" content="light">
  <title>{_e(titulo)}</title>
  <style>
    @media only screen and (max-width:620px) {{
      .wrapper {{ width:100% !important; }}
      .px {{ padding-left:20px !important; padding-right:20px !important; }}
      .stack {{ display:block !important; width:100% !important; padding:0 0 16px 0 !important; }}
      .accion {{ display:block !important; width:100% !important; padding:0 0 10px 0 !important; }}
      .oculto-movil {{ display:none !important; }}
    }}
  </style>
</head>
<body style="margin:0;padding:0;background:#eef2f7;">
  <div style="display:none;max-height:0;max-width:0;overflow:hidden;opacity:0;font-size:1px;line-height:1px;color:#eef2f7;">
    {_e(preheader)}
  </div>

  <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
         style="background:#eef2f7;border-collapse:collapse;">
    <tr>
      <td align="center" style="padding:28px 12px;">

        <table role="presentation" class="wrapper" width="600" border="0" cellpadding="0" cellspacing="0"
               style="width:600px;max-width:600px;background:#ffffff;border-radius:14px;
                      border-collapse:separate;overflow:hidden;
                      box-shadow:0 8px 28px rgba(15,23,42,.10);
                      font-family:'Segoe UI',Arial,Helvetica,sans-serif;color:{TEXTO};">
          {contenido}
        </table>

      </td>
    </tr>
  </table>
</body>
</html>"""


def _cabecera_marca(con_logo: bool) -> str:
    if con_logo:
        marca = f"""
        <img src="cid:{LOGO_CID}" width="150" alt="IntelliFeet"
             style="display:block;width:150px;max-width:150px;height:auto;
                    margin:0 auto;border:0;outline:none;text-decoration:none;">
        """
    else:
        marca = f"""
        <div style="font-size:26px;font-weight:800;letter-spacing:.3px;color:{NAVY};">
          IntelliFeet
        </div>
        <div style="margin-top:5px;font-size:10px;font-weight:700;letter-spacing:2.4px;color:{AZUL};">
          GESTIÓN INTELIGENTE DE FLOTAS
        </div>
        """

    return f"""
    <tr>
      <td class="px" align="center" style="padding:26px 32px 18px;background:#ffffff;">
        {marca}
      </td>
    </tr>
    <tr>
      <td style="height:4px;background:{AZUL};font-size:0;line-height:0;">&nbsp;</td>
    </tr>
    """


def _pie_marca(con_logo: bool) -> str:
    return f"""
    <tr>
      <td class="px" style="padding:24px 32px;background:{NAVY};">
        <p style="margin:0 0 6px;font-size:13px;font-weight:700;color:#ffffff;">
          IntelliFeet
        </p>
        <p style="margin:0 0 10px;font-size:11px;line-height:18px;color:{GRIS_CLARO};">
          Gestión inteligente de flotas, maquinaria, mantenimientos e inspecciones.
        </p>
        <p style="margin:0 0 10px;font-size:11px;line-height:18px;color:{GRIS_CLARO};">
          Colombia · <a href="{_e(_tel_url(WHATSAPP_VISIBLE))}" style="color:#cbd5e1;text-decoration:none;">{WHATSAPP_VISIBLE}</a>
          · <a href="{_e(_mailto(CORREO_CONTACTO))}" style="color:#cbd5e1;text-decoration:none;">{_e(CORREO_CONTACTO)}</a>
        </p>
        <p style="margin:0;font-size:10px;line-height:16px;color:#7f8da3;">
          <a href="{_e(PRIVACIDAD)}" style="color:#7f8da3;text-decoration:underline;">Política de privacidad</a>
          &nbsp;·&nbsp; © {datetime.now(ZONA_COLOMBIA).year} IntelliFeet
        </p>
      </td>
    </tr>
    """


# =====================================================
# CORREO AL PROSPECTO
# =====================================================

def asunto_confirmacion(solicitud) -> str:
    return "Recibimos tu solicitud de demostración · IntelliFeet"


def texto_confirmacion(solicitud) -> str:
    nombre = _nombre_pila(solicitud.nombre) or "equipo"
    lineas = [
        f"Hola {nombre},",
        "",
        f"Recibimos la solicitud de demostración de IntelliFeet para {solicitud.empresa}.",
        "Gracias por tu interés: tu información ya está en manos de nuestro equipo comercial.",
        "",
        "RESUMEN DE TU SOLICITUD",
        f"  Empresa: {solicitud.empresa}",
        f"  Vehículos / equipos: {_cantidad(solicitud.cantidad_vehiculos)}",
        f"  Tipo de operación: {_operacion(solicitud.tipo_operacion)}",
        f"  Referencia: {_referencia(solicitud)}",
        "",
        "QUÉ PASA AHORA",
        "  1. Revisamos la información de tu operación.",
        "  2. Un asesor te contacta normalmente en menos de 24 horas hábiles.",
        "  3. Agendamos una demostración enfocada en tus procesos.",
        "",
        "¿Quieres adelantar la conversación?",
        f"Escríbenos por WhatsApp: https://wa.me/{WHATSAPP}",
        f"O responde este correo a {CORREO_CONTACTO}.",
        "",
        f"Teléfono: {WHATSAPP_VISIBLE}",
        f"Sitio web: {SITIO}",
        "",
        "Equipo IntelliFeet",
        "Gestión inteligente de flotas",
        "",
        f"Recibiste este correo porque solicitaste una demostración en {SITIO}.",
        f"Política de privacidad: {PRIVACIDAD}",
    ]
    return "\n".join(lineas)


def html_confirmacion(solicitud, con_logo: bool = True) -> str:
    nombre = _nombre_pila(solicitud.nombre) or "equipo"
    empresa = _e(solicitud.empresa)
    vehiculos = _e(_cantidad(solicitud.cantidad_vehiculos))
    operacion = _e(_operacion(solicitud.tipo_operacion))
    referencia = _e(_referencia(solicitud))

    whatsapp = _whatsapp_empresa(
        f"Hola IntelliFeet, soy {nombre} ({solicitud.empresa}). "
        "Envié una solicitud de demostración y quiero agendar la conversación."
    )

    beneficios = [
        ("Flota y maquinaria", "Activos, documentos y hojas de vida en un solo lugar."),
        ("Mantenimientos", "Planes preventivos y correctivos con control de costos."),
        ("Inspecciones", "Procesos preoperacionales digitales y totalmente trazables."),
        ("Alertas y reportes", "Información oportuna para tomar mejores decisiones."),
    ]

    filas_beneficios = "".join(
        f"""
        <tr>
          <td width="22" valign="top" style="padding:7px 10px 7px 0;font-size:14px;line-height:22px;color:{VERDE};font-weight:700;">✓</td>
          <td style="padding:7px 0;font-size:13px;line-height:21px;color:{GRIS};">
            <strong style="color:{TEXTO};">{_e(titulo)}</strong> — {_e(descripcion)}
          </td>
        </tr>
        """
        for titulo, descripcion in beneficios
    )

    pasos = [
        ("Validamos tu solicitud", "Revisamos los datos de tu operación para preparar la demo."),
        ("Te contactamos", "Un asesor te escribe normalmente en menos de 24 horas hábiles."),
        ("Coordinamos la demostración", "Agendamos una sesión enfocada en tus procesos."),
    ]

    filas_pasos = ""
    for indice, (titulo, descripcion) in enumerate(pasos, start=1):
        filas_pasos += f"""
        <tr>
          <td width="34" valign="top" style="padding:0 0 16px 0;">
            <div style="width:26px;height:26px;line-height:26px;border-radius:13px;
                        background:{AZUL};color:#ffffff;text-align:center;
                        font-size:12px;font-weight:700;">{indice}</div>
          </td>
          <td valign="top" style="padding:0 0 16px 0;">
            <p style="margin:0 0 3px;font-size:13px;font-weight:700;color:{TEXTO};">{_e(titulo)}</p>
            <p style="margin:0;font-size:13px;line-height:20px;color:{GRIS};">{_e(descripcion)}</p>
          </td>
        </tr>
        """

    contenido = _cabecera_marca(con_logo) + f"""
    <!-- HERO -->
    <tr>
      <td class="px" style="background:{NAVY};padding:34px 32px 32px;">
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0">
          <tr>
            <td align="center">
              <div style="width:48px;height:48px;line-height:48px;border-radius:24px;
                          background:{VERDE};color:#ffffff;font-size:25px;font-weight:700;
                          text-align:center;">✓</div>
              <p style="margin:16px 0 6px;font-size:10px;font-weight:700;letter-spacing:2.4px;color:{AZUL_CLARO};">
                SOLICITUD DE DEMOSTRACIÓN
              </p>
              <h1 style="margin:0 0 10px;font-size:25px;line-height:32px;font-weight:700;color:#ffffff;">
                Recibimos tu solicitud
              </h1>
              <p style="margin:0;font-size:14px;line-height:22px;color:#cbd5e1;">
                Gracias por tu interés en IntelliFeet. Tu solicitud quedó
                registrada y ya está en manos de nuestro equipo comercial.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>

    <!-- CUERPO -->
    <tr>
      <td class="px" style="padding:30px 32px 8px;">
        <p style="margin:0 0 14px;font-size:15px;line-height:24px;color:{TEXTO};">
          Hola <strong>{_e(nombre)}</strong>,
        </p>
        <p style="margin:0 0 20px;font-size:14px;line-height:23px;color:{GRIS};">
          Recibimos la solicitud de demostración para <strong style="color:{TEXTO};">{empresa}</strong>.
          A continuación encuentras el resumen de lo que registraste.
        </p>

        <!-- RESUMEN -->
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="background:{FONDO};border:1px solid {BORDE};border-radius:10px;border-collapse:separate;">
          <tr>
            <td colspan="2" style="padding:16px 18px 4px;">
              <p style="margin:0;font-size:10px;font-weight:700;letter-spacing:1.8px;color:{AZUL};">
                RESUMEN DE TU SOLICITUD
              </p>
            </td>
          </tr>
          <tr>
            <td width="45%" style="padding:10px 18px;font-size:13px;color:{GRIS};">Empresa</td>
            <td style="padding:10px 18px;font-size:13px;font-weight:600;color:{TEXTO};">{empresa}</td>
          </tr>
          <tr>
            <td style="padding:10px 18px;font-size:13px;color:{GRIS};">Vehículos / equipos</td>
            <td style="padding:10px 18px;font-size:13px;font-weight:600;color:{TEXTO};">{vehiculos}</td>
          </tr>
          <tr>
            <td style="padding:10px 18px;font-size:13px;color:{GRIS};">Tipo de operación</td>
            <td style="padding:10px 18px;font-size:13px;font-weight:600;color:{TEXTO};">{operacion}</td>
          </tr>
          <tr>
            <td style="padding:10px 18px 16px;font-size:13px;color:{GRIS};">Referencia</td>
            <td style="padding:10px 18px 16px;font-size:13px;font-weight:600;color:{TEXTO};">{referencia}</td>
          </tr>
        </table>

        <p style="margin:26px 0 4px;font-size:10px;font-weight:700;letter-spacing:1.8px;color:{AZUL};">
          QUÉ PASA AHORA
        </p>
        <h2 style="margin:0 0 18px;font-size:18px;line-height:26px;font-weight:700;color:{TEXTO};">
          Tres pasos para tu demostración
        </h2>

        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0">
          {filas_pasos}
        </table>

        <!-- BENEFICIOS -->
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="background:{FONDO};border-radius:10px;border-collapse:separate;">
          <tr>
            <td style="padding:18px 20px 8px;">
              <p style="margin:0 0 6px;font-size:13px;font-weight:700;color:{TEXTO};">
                Lo que podrás centralizar en IntelliFeet
              </p>
            </td>
          </tr>
          <tr>
            <td style="padding:0 20px 12px;">
              <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0">
                {filas_beneficios}
              </table>
            </td>
          </tr>
        </table>

        <!-- LLAMADO A LA ACCIÓN -->
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="margin-top:24px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:10px;border-collapse:separate;">
          <tr>
            <td align="center" style="padding:24px 20px;">
              <p style="margin:0 0 6px;font-size:16px;font-weight:700;color:{TEXTO};">
                ¿Quieres adelantar la conversación?
              </p>
              <p style="margin:0 0 18px;font-size:13px;line-height:21px;color:{GRIS};">
                Escríbenos por WhatsApp y un asesor te atenderá de inmediato.
              </p>
              {_boton(whatsapp, "Hablar con un asesor", VERDE_WHATSAPP, "#04120a")}
              <p style="margin:14px 0 0;font-size:12px;line-height:18px;color:{GRIS};">
                También puedes responder este correo o llamarnos al
                <a href="{_e(_tel_url(WHATSAPP_VISIBLE))}" style="color:{AZUL};text-decoration:none;font-weight:600;">{WHATSAPP_VISIBLE}</a>.
              </p>
            </td>
          </tr>
        </table>

        <!-- CONFIANZA -->
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="margin-top:6px;">
          <tr>
            <td class="stack" width="33%" align="center" style="padding:18px 6px 8px;font-size:11px;color:{GRIS};">
              <span style="color:{VERDE};font-weight:700;">✓</span> Sin compromiso
            </td>
            <td class="stack" width="33%" align="center" style="padding:18px 6px 8px;font-size:11px;color:{GRIS};">
              <span style="color:{VERDE};font-weight:700;">✓</span> Información confidencial
            </td>
            <td class="stack" width="33%" align="center" style="padding:18px 6px 8px;font-size:11px;color:{GRIS};">
              <span style="color:{VERDE};font-weight:700;">✓</span> Atención personalizada
            </td>
          </tr>
        </table>
      </td>
    </tr>
    """ + _pie_marca(con_logo)

    return _documento(
        "Recibimos tu solicitud · IntelliFeet",
        "Confirmación de tu solicitud de demostración. Un asesor de IntelliFeet "
        "se pondrá en contacto contigo muy pronto.",
        contenido,
    )


# =====================================================
# CORREO ADMINISTRATIVO (EQUIPO COMERCIAL)
# =====================================================

def asunto_admin(solicitud) -> str:
    empresa = _linea(solicitud.empresa, 70)
    nombre = _linea(solicitud.nombre, 60)
    return f"Nueva solicitud de demo · {empresa} · {nombre}"


def texto_admin(solicitud) -> str:
    prioridad, motivo, _ = _prioridad(solicitud)
    telefono = solicitud.telefono or ""
    lineas = [
        "NUEVA SOLICITUD DE DEMOSTRACIÓN - INTELLIFEET",
        f"Referencia: {_referencia(solicitud)}",
        f"Recibida: {_fecha(getattr(solicitud, 'created_at', None))}",
        f"Prioridad: {prioridad} ({motivo})",
        "",
        "DATOS DEL PROSPECTO",
        f"  Nombre: {solicitud.nombre}",
        f"  Empresa: {solicitud.empresa}",
        f"  Correo: {solicitud.email}",
        f"  Teléfono: {telefono}",
        f"  Vehículos / equipos: {_cantidad(solicitud.cantidad_vehiculos)}",
        f"  Tipo de operación: {_operacion(solicitud.tipo_operacion)}",
        f"  Origen: {_origen(solicitud.origen)}",
        "",
        "MENSAJE DEL PROSPECTO",
        f"  {solicitud.mensaje or '(sin mensaje)'}",
        "",
        "SIGUIENTE PASO",
        "  1. Contactar al prospecto en menos de 24 horas hábiles.",
        "  2. Confirmar cantidad de vehículos y alcance de la operación.",
        "  3. Agendar la demostración y registrar el avance en el panel.",
        "  4. Actualizar el estado del lead (contactado / cliente / descartado).",
        "",
        f"Panel de solicitudes: {PANEL}",
        f"WhatsApp del prospecto: {whatsapp_url(telefono)}",
        "",
        "Notificación automática del sitio web. No responder a este mensaje;",
        "usa los accesos directos del correo.",
    ]
    return "\n".join(lineas)


def html_admin(solicitud, con_logo: bool = True) -> str:
    prioridad, motivo, color_prioridad = _prioridad(solicitud)

    nombre = _e(solicitud.nombre)
    empresa = _e(solicitud.empresa)
    correo = solicitud.email or ""
    telefono = solicitud.telefono or ""
    origen = _e(_origen(solicitud.origen))
    referencia = _e(_referencia(solicitud))
    fecha = _e(_fecha(getattr(solicitud, "created_at", None)))
    operacion = _e(_operacion(solicitud.tipo_operacion))
    vehiculos = _e(_cantidad(solicitud.cantidad_vehiculos))

    wa_prospecto = whatsapp_url(
        telefono,
        f"Hola {_nombre_pila(solicitud.nombre)}, te escribimos de IntelliFeet "
        f"por la solicitud de demostración de {solicitud.empresa}.",
    )
    correo_url = _mailto(
        correo,
        f"Demostración de IntelliFeet para {solicitud.empresa}",
    )
    llamar_url = _tel_url(telefono) or "#"

    filas = [
        ("Nombre", nombre),
        ("Empresa", empresa),
        ("Correo", f'<a href="{_e(correo_url)}" style="color:{AZUL};text-decoration:none;">{_e(correo)}</a>'),
        ("Teléfono", f'<a href="{_e(llamar_url)}" style="color:{AZUL};text-decoration:none;">{_e(telefono)}</a>'),
        ("Vehículos / equipos", vehiculos),
        ("Tipo de operación", operacion),
        ("Origen", origen),
        ("Recibida", fecha),
    ]

    filas_html = "".join(
        f"""
        <tr>
          <td width="42%" style="padding:11px 18px;font-size:12px;color:{GRIS};
                                 border-bottom:1px solid {BORDE};">{_e(etiqueta)}</td>
          <td style="padding:11px 18px;font-size:13px;font-weight:600;color:{TEXTO};
                     border-bottom:1px solid {BORDE};">{valor}</td>
        </tr>
        """
        for etiqueta, valor in filas
    )

    if solicitud.mensaje:
        mensaje_html = f"""
        <p style="margin:24px 0 4px;font-size:10px;font-weight:700;letter-spacing:1.8px;color:{AZUL};">
          MENSAJE DEL PROSPECTO
        </p>
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="background:{FONDO};border-left:4px solid {AZUL};border-radius:8px;border-collapse:separate;">
          <tr>
            <td style="padding:16px 18px;font-size:13px;line-height:21px;color:{TEXTO};">
              {_e(solicitud.mensaje).replace(chr(10), '<br>')}
            </td>
          </tr>
        </table>
        """
    else:
        mensaje_html = f"""
        <p style="margin:24px 0 0;padding:14px 18px;font-size:12px;color:{GRIS};
                  background:{FONDO};border-radius:8px;">
          El prospecto no dejó un mensaje adicional.
        </p>
        """

    pasos = [
        ("Contactar al prospecto", "En menos de 24 horas hábiles, por teléfono o WhatsApp."),
        ("Calificar la oportunidad", "Confirmar cantidad de vehículos y alcance de la operación."),
        ("Agendar la demostración", "Coordinar fecha, hora y participantes de la sesión."),
        ("Actualizar el estado", "Registrar el avance del lead en el panel de solicitudes."),
    ]

    filas_pasos = ""
    for indice, (titulo, descripcion) in enumerate(pasos, start=1):
        filas_pasos += f"""
        <tr>
          <td width="32" valign="top" style="padding:0 0 14px 0;">
            <div style="width:24px;height:24px;line-height:24px;border-radius:12px;
                        background:{AZUL};color:#ffffff;text-align:center;
                        font-size:11px;font-weight:700;">{indice}</div>
          </td>
          <td valign="top" style="padding:0 0 14px 0;font-size:12px;line-height:19px;color:{GRIS};">
            <strong style="color:{TEXTO};">{_e(titulo)}.</strong> {_e(descripcion)}
          </td>
        </tr>
        """

    contenido = _cabecera_marca(con_logo) + f"""
    <!-- HERO ADMINISTRATIVO -->
    <tr>
      <td class="px" style="background:{NAVY};padding:30px 32px 28px;">
        <p style="margin:0 0 8px;font-size:10px;font-weight:700;letter-spacing:2.4px;color:{AZUL_CLARO};">
          CANAL COMERCIAL · NUEVA SOLICITUD
        </p>
        <h1 style="margin:0 0 6px;font-size:24px;line-height:31px;font-weight:700;color:#ffffff;">
          {empresa}
        </h1>
        <p style="margin:0 0 18px;font-size:13px;line-height:20px;color:#cbd5e1;">
          Solicitud de demostración de <strong style="color:#ffffff;">{nombre}</strong>
        </p>

        <table role="presentation" border="0" cellpadding="0" cellspacing="0">
          <tr>
            <td bgcolor="{color_prioridad}" style="border-radius:20px;padding:6px 14px;">
              <span style="font-size:11px;font-weight:700;color:#ffffff;letter-spacing:.4px;">
                {_e(prioridad)}
              </span>
            </td>
            <td style="padding-left:10px;font-size:11px;color:#94a3b8;">
              {_e(motivo)}
            </td>
          </tr>
        </table>
      </td>
    </tr>

    <!-- BARRA DE PRIORIDAD -->
    <tr>
      <td style="height:4px;background:{color_prioridad};font-size:0;line-height:0;">&nbsp;</td>
    </tr>

    <!-- CUERPO -->
    <tr>
      <td class="px" style="padding:26px 32px 10px;">

        <p style="margin:0 0 4px;font-size:10px;font-weight:700;letter-spacing:1.8px;color:{AZUL};">
          ACCIONES RÁPIDAS
        </p>
        <p style="margin:0 0 14px;font-size:12px;line-height:19px;color:{GRIS};">
          Contacta al prospecto con un clic. El correo responde directamente a su dirección.
        </p>

        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="margin-bottom:22px;">
          <tr>
            <td class="accion" width="34%" align="center" style="padding-right:6px;">
              {_boton(wa_prospecto, "WhatsApp", VERDE_WHATSAPP, "#04120a")}
            </td>
            <td class="accion" width="33%" align="center" style="padding:0 3px;">
              {_boton(correo_url, "Enviar correo", AZUL, "#ffffff")}
            </td>
            <td class="accion" width="33%" align="center" style="padding-left:6px;">
              {_boton(llamar_url, "Llamar", "#ffffff", TEXTO, BORDE)}
            </td>
          </tr>
        </table>

        <p style="margin:0 0 4px;font-size:10px;font-weight:700;letter-spacing:1.8px;color:{AZUL};">
          DATOS DEL PROSPECTO
        </p>
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="background:#ffffff;border:1px solid {BORDE};border-radius:10px;border-collapse:separate;">
          <tr>
            <td width="42%" style="padding:12px 18px;font-size:11px;color:{GRIS};
                                   border-bottom:1px solid {BORDE};">Referencia</td>
            <td style="padding:12px 18px;font-size:12px;font-weight:700;color:{TEXTO};
                       border-bottom:1px solid {BORDE};">{referencia}</td>
          </tr>
          {filas_html}
        </table>

        {mensaje_html}

        <p style="margin:26px 0 4px;font-size:10px;font-weight:700;letter-spacing:1.8px;color:{AZUL};">
          SIGUIENTE PASO
        </p>
        <h2 style="margin:0 0 14px;font-size:17px;line-height:24px;font-weight:700;color:{TEXTO};">
          Gestión recomendada del lead
        </h2>
        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0">
          {filas_pasos}
        </table>

        <table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0"
               style="background:{FONDO};border:1px solid {BORDE};border-radius:10px;border-collapse:separate;">
          <tr>
            <td align="center" style="padding:22px 20px;">
              <p style="margin:0 0 14px;font-size:13px;line-height:20px;color:{GRIS};">
                Registra el avance y consulta el historial completo del lead.
              </p>
              {_boton(PANEL, "Abrir panel de solicitudes", NAVY, "#ffffff")}
            </td>
          </tr>
        </table>
      </td>
    </tr>

    <!-- PIE INTERNO -->
    <tr>
      <td class="px" style="padding:20px 32px 26px;">
        <p style="margin:0;font-size:10px;line-height:16px;color:{GRIS_CLARO};">
          Notificación automática del formulario de demostración de {SITIO}.
          No respondas a este mensaje: usa los botones de acción para contactar al prospecto.
        </p>
      </td>
    </tr>
    """

    return _documento(
        f"Nueva solicitud de demo · {_linea(solicitud.empresa, 60)}",
        f"{solicitud.nombre} · {solicitud.empresa} · {_cantidad(solicitud.cantidad_vehiculos)}",
        contenido,
    )
