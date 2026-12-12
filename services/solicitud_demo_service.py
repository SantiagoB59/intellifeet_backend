import html
import os
import re

from flask import current_app
from flask_mail import Message

from extensions import db, mail
from models import SolicitudDemo


DESTINATARIO_POR_DEFECTO = "ferneysantiagobonillacamargo@gmail.com"


def _remitente():
    """Usa la cuenta autenticada de Gmail para evitar rechazos del SMTP."""
    return os.getenv("MAIL_DEMO_SENDER") or os.getenv("MAIL_USERNAME")


def asegurar_tabla_solicitudes_demo():
    """Crea la tabla de leads si todavía no existe."""
    SolicitudDemo.__table__.create(bind=db.engine, checkfirst=True)


def _texto_plano(solicitud: SolicitudDemo) -> str:
    return "\n".join([
        "Nueva solicitud de demostración - IntelliFeet",
        "",
        f"Nombre: {solicitud.nombre}",
        f"Empresa: {solicitud.empresa}",
        f"Correo: {solicitud.email}",
        f"Teléfono: {solicitud.telefono}",
        f"Cantidad de vehículos: {solicitud.cantidad_vehiculos or 'No indicada'}",
        f"Tipo de operación: {solicitud.tipo_operacion or 'No indicado'}",
        "",
        "Mensaje:",
        solicitud.mensaje or "(sin mensaje)",
        "",
        f"Origen: {solicitud.origen}",
        f"Fecha: {solicitud.created_at}",
    ])


def _whatsapp(telefono: str) -> str:
    digitos = re.sub(r'\D', '', telefono or '')
    if len(digitos) == 10:
        digitos = '57' + digitos
    return f"https://wa.me/{digitos}"


def _html_correo(solicitud: SolicitudDemo) -> str:
    filas = [
        ("Nombre", solicitud.nombre),
        ("Empresa", solicitud.empresa),
        ("Correo", solicitud.email),
        ("Teléfono", solicitud.telefono),
        ("Vehículos", solicitud.cantidad_vehiculos or "No indicado"),
        ("Operación", solicitud.tipo_operacion or "No indicada"),
    ]

    filas_html = "".join(
        f"<tr><td style='padding:6px 12px;color:#64748b'>{html.escape(str(k))}</td>"
        f"<td style='padding:6px 12px;font-weight:600'>{html.escape(str(v))}</td></tr>"
        for k, v in filas
    )

    mensaje = html.escape(solicitud.mensaje or "(sin mensaje)").replace("\n", "<br>")

    return f"""
    <div style="font-family:Arial,sans-serif;color:#0f172a;max-width:620px">
      <h2 style="margin:0 0 4px">Nueva solicitud de demostración</h2>
      <p style="color:#64748b;margin:0 0 18px">
        Recibida desde intellifleet.sbtechgroup.com
      </p>
      <table style="border-collapse:collapse;background:#f8fafc;border-radius:8px">
        {filas_html}
      </table>
      <h3 style="margin:20px 0 6px">Mensaje</h3>
      <p style="background:#f8fafc;padding:12px;border-radius:8px">{mensaje}</p>
      <p style="margin-top:18px">
        <a href="{_whatsapp(solicitud.telefono)}"
           style="display:inline-block;background:#25d366;color:#04120a;
                  padding:10px 16px;border-radius:6px;text-decoration:none;
                  font-weight:bold">
          Escribir por WhatsApp al prospecto
        </a>
      </p>
      <p style="color:#64748b;font-size:12px">
        Responde este correo para contactar directamente al prospecto.
      </p>
    </div>
    """


def enviar_correo_solicitud(solicitud: SolicitudDemo):
    """Avisa al equipo comercial de un nuevo lead."""
    destinatario = os.getenv(
        "MAIL_DEMO_RECIPIENT",
        DESTINATARIO_POR_DEFECTO
    )

    msg = Message(
        subject=f"Nueva solicitud de demo - {solicitud.empresa}",
        recipients=[destinatario],
        reply_to=solicitud.email,
        sender=_remitente(),
    )
    msg.body = _texto_plano(solicitud)
    msg.html = _html_correo(solicitud)

    mail.send(msg)
    current_app.logger.info(
        "Solicitud de demo %s enviada a %s",
        solicitud.id,
        destinatario
    )


def enviar_confirmacion(solicitud: SolicitudDemo):
    """Confirma al prospecto que su solicitud fue recibida."""
    msg = Message(
        subject="Recibimos tu solicitud - IntelliFeet",
        recipients=[solicitud.email],
        sender=_remitente(),
    )

    msg.body = (
        f"Hola {solicitud.nombre},\n\n"
        "Recibimos tu solicitud de demostración de IntelliFeet. "
        "Nuestro equipo te contactará muy pronto para coordinar una demo.\n\n"
        "Si prefieres, puedes escribirnos por WhatsApp al +57 321 338 5377.\n\n"
        "Equipo IntelliFeet"
    )

    msg.html = f"""
    <div style="font-family:Arial,sans-serif;color:#0f172a;max-width:560px">
      <h2>Recibimos tu solicitud</h2>
      <p>Hola <strong>{html.escape(solicitud.nombre)}</strong>,</p>
      <p>
        Gracias por tu interés en <strong>IntelliFeet</strong>. Nuestro equipo
        te contactará muy pronto para coordinar una demostración.
      </p>
      <p>
        Si prefieres hablar ahora, escríbenos por
        <a href="https://wa.me/573213385377">WhatsApp</a>.
      </p>
      <p style="color:#64748b;font-size:12px">Equipo IntelliFeet</p>
    </div>
    """

    mail.send(msg)
