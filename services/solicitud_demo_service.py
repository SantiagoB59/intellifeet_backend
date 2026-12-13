import os

from flask import current_app
from flask_mail import Message

from extensions import db, mail
from models import SolicitudDemo
from services.plantillas_correo import (
    CORREO_CONTACTO,
    adjuntar_logo,
    asunto_admin,
    asunto_confirmacion,
    html_admin,
    html_confirmacion,
    texto_admin,
    texto_confirmacion,
)


DESTINATARIO_POR_DEFECTO = "ferneysantiagobonillacamargo@gmail.com"


def _remitente():
    """Usa la cuenta autenticada de Gmail para evitar rechazos del SMTP."""
    return os.getenv("MAIL_DEMO_SENDER") or os.getenv("MAIL_USERNAME")


def asegurar_tabla_solicitudes_demo():
    """Crea la tabla de leads si todavía no existe."""
    SolicitudDemo.__table__.create(bind=db.engine, checkfirst=True)


def enviar_correo_solicitud(solicitud: SolicitudDemo):
    """Avisa al equipo comercial de un nuevo lead."""
    destinatario = os.getenv(
        "MAIL_DEMO_RECIPIENT",
        DESTINATARIO_POR_DEFECTO
    )
    destinatarios = [
        correo.strip()
        for correo in destinatario.split(",")
        if correo.strip()
    ] or [DESTINATARIO_POR_DEFECTO]

    msg = Message(
        subject=asunto_admin(solicitud),
        recipients=destinatarios,
        reply_to=solicitud.email,
        sender=_remitente(),
    )

    # El HTML se genera después de adjuntar el logo para saber si se usó
    # la imagen real o la marca en texto como respaldo.
    msg.body = texto_admin(solicitud)
    msg.html = html_admin(solicitud, con_logo=adjuntar_logo(msg))

    mail.send(msg)

    current_app.logger.info(
        "Solicitud de demo %s enviada a %s",
        solicitud.id,
        destinatario
    )


def enviar_confirmacion(solicitud: SolicitudDemo):
    """Confirma al prospecto que su solicitud fue recibida."""
    msg = Message(
        subject=asunto_confirmacion(solicitud),
        recipients=[solicitud.email],
        reply_to=CORREO_CONTACTO,
        sender=_remitente(),
    )

    msg.body = texto_confirmacion(solicitud)
    msg.html = html_confirmacion(solicitud, con_logo=adjuntar_logo(msg))

    mail.send(msg)

    current_app.logger.info(
        "Confirmación de la solicitud %s enviada a %s",
        solicitud.id,
        solicitud.email
    )
