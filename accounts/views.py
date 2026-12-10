"""Registration, login and logout views."""

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import redirect

from gearstack_core.throttling import clear, client_ip, hit, is_blocked, make_key

from .forms import LoginForm, SignUpForm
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


@login_not_required
def signup(request):
    """Create a user plus their personal workspace in one step."""
    if request.user.is_authenticated:
        return redirect("inventory:dashboard")

    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            workspace_name = (
                request.POST.get("workspace_name", "").strip()
                or f"Espacio de {user.display_name}"
            )
            Workspace.objects.create(owner=user, name=workspace_name)
            login(request, user)
            return redirect("inventory:dashboard")
    else:
        form = SignUpForm()

    return render_signup(request, form)


def render_signup(request, form):
    from django.shortcuts import render

    return render(request, "accounts/signup.html", {"form": form})
