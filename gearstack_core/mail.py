"""Envio de correo transaccional de GearStack.

Un solo punto de salida para todo el correo de la app: reset de contrasena,
bienvenida y aviso de cambio de contrasena. Tres reglas:

1. El envio nunca tumba la peticion. Si el SMTP falla, se registra el error
   y la vista sigue: perder un correo es malo, perder un alta de cuenta o un
   reset de contrasena es peor. El retorno de la funcion dice si el correo
   salio de verdad.
2. Todo sale de DEFAULT_FROM_EMAIL, salvo que se pase otro remitente.
3. No se registra ni el cuerpo del correo ni el token de reset: el token es
   una credencial de un solo uso y los logs viven en disco.
"""

import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template import loader

logger = logging.getLogger(__name__)


def site_base(request=None):
    """Devuelve (dominio, protocolo) para armar enlaces dentro de un correo.

    SITE_URL manda: es el dominio publico conocido y no depende de quien
    hizo la peticion. Sin el, se usa el host de la peticion, que en
    produccion Django valida contra ALLOWED_HOSTS (asi que no se puede
    envenenar con la cabecera Host).
    """
    site_url = (getattr(settings, "SITE_URL", "") or "").strip()
    if site_url:
        partes = urlsplit(site_url)
        if partes.netloc:
            return partes.netloc, partes.scheme or "https"
    if request is not None:
        return request.get_host(), ("https" if request.is_secure() else "http")
    return "", "http"


def render_subject(template_name, context=None):
    """Renderiza la plantilla de asunto y la deja en una sola linea.

    El asunto viaja en la cabecera del correo: un salto de linea ahi es
    inyeccion de cabeceras, asi que se aplana.
    """
    asunto = loader.render_to_string(template_name, context or {})
    return " ".join(asunto.split()).strip()


def send_gearstack_mail(
    *,
    subject,
    to,
    body="",
    body_html=None,
    template=None,
    template_html=None,
    context=None,
    from_email=None,
):
    """Envia un correo de GearStack. Devuelve True si el correo salio.

    `subject` es el texto del asunto. `template` y `template_html` son
    rutas de plantilla para el cuerpo: si vienen, mandan sobre `body` y
    `body_html`. `to` acepta un correo o una lista de correos.
    """
    destinatarios = [to] if isinstance(to, str) else list(to or [])
    destinatarios = [destinatario for destinatario in destinatarios if destinatario]
    if not destinatarios:
        logger.warning("Correo sin destinatario: %s", subject)
        return False

    remitente = from_email or settings.DEFAULT_FROM_EMAIL
    contexto = context or {}

    try:
        if template:
            body = loader.render_to_string(template, contexto)
        if template_html:
            body_html = loader.render_to_string(template_html, contexto)

        mensaje = EmailMultiAlternatives(
            subject=" ".join(str(subject).split()).strip(),
            body=body,
            from_email=remitente,
            to=destinatarios,
        )
        if body_html:
            mensaje.attach_alternative(body_html, "text/html")
        # fail_silently=False a proposito: el error se captura aqui para
        # dejar rastro. Con True Django se traga la excepcion y el correo
        # pareceria enviado sin serlo.
        mensaje.send(fail_silently=False)
    except Exception:
        logger.exception(
            "No se pudo enviar el correo '%s' a %s",
            subject,
            ", ".join(destinatarios),
        )
        return False

    logger.info("Correo enviado a %s: %s", ", ".join(destinatarios), subject)
    return True
