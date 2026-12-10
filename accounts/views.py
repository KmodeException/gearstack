"""Registration, login, logout and password reset views."""

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import (
    LoginView,
    LogoutView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import redirect, render

from gearstack_core.mail import render_subject, send_gearstack_mail, site_base
from gearstack_core.throttling import clear, client_ip, hit, is_blocked, make_key

from .forms import (
    GearStackPasswordResetForm,
    GearStackSetPasswordForm,
    LoginForm,
    SignUpForm,
)
from .models import Workspace


def _login_keys(request, email):
    """Claves de los contadores de intentos de login.

    La combinacion (IP, email) es la que bloquea de verdad: un atacante puede
    agotar los intentos de una victima desde su propia IP, pero eso solo le
    bloquea a el (la victima sigue entrando desde otra IP).

    El tercer contador es solo por email y con un limite alto: cierra el hueco
    de rotar IPs o de falsificar X-Forwarded-For contra una misma cuenta,
    sin dejar que un atacante bloquee la cuenta de otro de forma indefinida.
    """
    ip = client_ip(request)
    email = (email or "").strip().lower()
    return (
        make_key("login", ip, email),
        make_key("login-ip", ip),
        make_key("login-email", email),
    )


class GearStackLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        redirect_to = self.request.POST.get("next") or self.request.GET.get("next")
        if redirect_to and url_has_allowed_host_and_scheme(
            redirect_to, allowed_hosts=self.request.get_host(), require_https=self.request.is_secure()
        ):
            return redirect_to
        return super().get_success_url()

    @login_not_required
    def dispatch(self, request, *args, **kwargs):
        """Bloquea el POST si esta IP ya fallo demasiadas veces.

        El decorador es obligatorio: Django marca el dispatch de LoginView con
        login_not_required y, al sobrescribirlo, LoginRequiredMiddleware
        rebotaria el login hacia si mismo.
        """
        if request.method == "POST":
            pair_key, ip_key, email_key = _login_keys(
                request, request.POST.get("username", "")
            )
            if (
                is_blocked(pair_key, settings.LOGIN_FAILURE_LIMIT)
                or is_blocked(ip_key, settings.LOGIN_IP_FAILURE_LIMIT)
                or is_blocked(email_key, settings.LOGIN_EMAIL_FAILURE_LIMIT)
            ):
                return self._too_many_attempts(request)
        return super().dispatch(request, *args, **kwargs)

    def form_invalid(self, form):
        """Cada fallo cuenta."""
        pair_key, ip_key, email_key = _login_keys(
            self.request, self.request.POST.get("username", "")
        )
        hit(pair_key, settings.LOGIN_LOCKOUT_SECONDS)
        hit(ip_key, settings.LOGIN_LOCKOUT_SECONDS)
        hit(email_key, settings.LOGIN_LOCKOUT_SECONDS)
        return super().form_invalid(form)

    def form_valid(self, form):
        """Un login correcto borra los fallos de esa combinacion."""
        pair_key, ip_key, email_key = _login_keys(
            self.request, self.request.POST.get("username", "")
        )
        clear(pair_key)
        clear(ip_key)
        clear(email_key)
        return super().form_valid(form)

    def _too_many_attempts(self, request):
        form = self.authentication_form(request, data=request.POST)
        form.add_error(
            None,
            "Demasiados intentos fallidos. Espera unos minutos antes de volver a intentar.",
        )
        return self.render_to_response(
            self.get_context_data(form=form), status=429
        )


class GearStackLogoutView(LogoutView):
    next_page = reverse_lazy("landing")


def _enviar_bienvenida(user, request):
    """Correo de bienvenida al crear la cuenta.

    Es best effort: si el SMTP esta caido, el alta tiene que igual. Un
    cliente sin correo de bienvenida es un cliente perdido, pero perder el
    alta es peor.
    """
    domain, protocol = site_base(request)
    send_gearstack_mail(
        subject=render_subject("emails/bienvenida_subject.txt"),
        to=user.email,
        template="emails/bienvenida.txt",
        template_html="emails/bienvenida.html",
        context={
            "user": user,
            "domain": domain,
            "protocol": protocol,
            "site_name": "GearStack",
        },
    )


def _enviar_aviso_cambio(user, request):
    """Aviso de que la contrasena cambio.

    Es la contraparte del reset: si alguien entra con el enlace y cambia la
    contrasena, el titular se entera por correo.
    """
    domain, protocol = site_base(request)
    send_gearstack_mail(
        subject=render_subject("emails/password_changed_subject.txt"),
        to=user.email,
        template="emails/password_changed.txt",
        template_html="emails/password_changed.html",
        context={
            "user": user,
            "domain": domain,
            "protocol": protocol,
            "site_name": "GearStack",
        },
    )


class GearStackPasswordResetView(PasswordResetView):
    """Pide el email y manda el enlace para cambiar la contrasena.

    Limite por IP y por email: sin el, el formulario sirve para inundar de
    correos a una victima. La respuesta es la misma exista o no la cuenta
    (Django no avisa si el email no esta registrado), asi que el limite no
    convierte el formulario en un escaner de cuentas.
    """

    template_name = "accounts/password_reset_form.html"
    form_class = GearStackPasswordResetForm
    subject_template_name = "emails/password_reset_subject.txt"
    email_template_name = "emails/password_reset.txt"
    html_email_template_name = "emails/password_reset.html"
    success_url = reverse_lazy("accounts:password_reset_done")
    token_generator = default_token_generator

    @login_not_required
    def dispatch(self, request, *args, **kwargs):
        """Cuenta las peticiones de reset por IP y por email.

        El decorador es obligatorio: al sobrescribir el dispatch se pierde
        el login_not_required que Django pone en la vista base, y
        LoginRequiredMiddleware rebotaria el reset hacia el login.
        """
        if request.method == "POST":
            email = request.POST.get("email", "").strip().lower()
            ip_key = make_key("password-reset-ip", client_ip(request))
            email_key = make_key("password-reset-email", email)
            if (
                is_blocked(ip_key, settings.PASSWORD_RESET_IP_LIMIT)
                or is_blocked(email_key, settings.PASSWORD_RESET_EMAIL_LIMIT)
            ):
                return self._too_many_requests(request)
            hit(ip_key, settings.PASSWORD_RESET_RATE_WINDOW)
            hit(email_key, settings.PASSWORD_RESET_RATE_WINDOW)
        return super().dispatch(request, *args, **kwargs)

    def _too_many_requests(self, request):
        form = self.get_form_class()(request.POST)
        form.add_error(
            None,
            "Demasiadas solicitudes de reset. Espera un rato antes de volver a intentar.",
        )
        return self.render_to_response(
            self.get_context_data(form=form), status=429
        )


class GearStackPasswordResetDoneView(PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class GearStackPasswordResetConfirmView(PasswordResetConfirmView):
    """Confirma el enlace y guarda la contrasena nueva."""

    template_name = "accounts/password_reset_confirm.html"
    form_class = GearStackSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")
    token_generator = default_token_generator

    def form_valid(self, form):
        response = super().form_valid(form)
        _enviar_aviso_cambio(form.user, self.request)
        return response


class GearStackPasswordResetCompleteView(PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"


@login_not_required
def signup(request):
    """Create a user plus their personal workspace in one step."""
    if request.user.is_authenticated:
        return redirect("inventory:dashboard")

    if request.method == "POST":
        # Cada alta crea un workspace y manda un correo. Sin este tope, el
        # alta abierta sirve para crear miles de cuentas y para usar el
        # SMTP propio como relay de spam.
        email = request.POST.get("email", "").strip().lower()
        ip_key = make_key("signup-ip", client_ip(request))
        email_key = make_key("signup-email", email)
        if (
            is_blocked(ip_key, settings.SIGNUP_IP_LIMIT)
            or is_blocked(email_key, settings.SIGNUP_EMAIL_LIMIT)
        ):
            return _signup_too_many(request)
        hit(ip_key, settings.SIGNUP_RATE_WINDOW)
        hit(email_key, settings.SIGNUP_RATE_WINDOW)

        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            workspace_name = (
                request.POST.get("workspace_name", "").strip()
                or f"Espacio de {user.display_name}"
            )
            Workspace.objects.create(owner=user, name=workspace_name)
            _enviar_bienvenida(user, request)
            login(request, user)
            return redirect("inventory:dashboard")
    else:
        form = SignUpForm()

    return render_signup(request, form)


def render_signup(request, form):
    return render(request, "accounts/signup.html", {"form": form})


def _signup_too_many(request):
    """Responde 429 cuando se superan los limites de altas."""
    form = SignUpForm(request.POST)
    form.add_error(
        None,
        "Demasiadas cuentas creadas desde esta conexion. Espera un rato antes de intentar de nuevo.",
    )
    return render(
        request,
        "accounts/signup.html",
        {"form": form},
        status=429,
    )
