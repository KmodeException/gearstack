"""Registration, login and logout views."""

from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import redirect

from .forms import LoginForm, SignUpForm
from .models import Workspace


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
