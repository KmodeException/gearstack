"""Authentication and registration forms."""

from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordResetForm,
    SetPasswordForm,
    UserCreationForm,
)

from gearstack_core.mail import render_subject, send_gearstack_mail, site_base

from .models import User


class SignUpForm(UserCreationForm):
    """Registration form. Creates a user identified by email."""

    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}),
    )
    full_name = forms.CharField(
        label="Nombre o empresa",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "organization"}),
    )
    workspace_name = forms.CharField(
        label="Nombre del espacio de trabajo",
        max_length=120,
        required=False,
        help_text="Opcional. Usaremos tu email si lo dejas vacío.",
    )

    class Meta:
        model = User
        fields = ("email", "full_name")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con ese email.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        user.full_name = self.cleaned_data.get("full_name", "")
        if commit:
            user.save()
        return user


class LoginForm(AuthenticationForm):
    """Login form bound to the email field of the custom user model."""

    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}),
    )

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Email o contraseña incorrectos.",
        "inactive": "Esta cuenta está inactiva.",
    }


class GearStackPasswordResetForm(PasswordResetForm):
    """Reset de contrasena con el enlace armado desde SITE_URL.

    Django arma el enlace con el host de la peticion. En produccion ese host
    lo valida ALLOWED_HOSTS (no se puede envenenar con la cabecera Host),
    pero SITE_URL deja el enlace apuntando siempre al dominio publico, y no
    al host interno de la VPS cuando se prueba desde la red del servidor.
    """

    def save(self, domain_override=None, **kwargs):
        request = kwargs.get("request")
        if domain_override is None:
            domain, protocol = site_base(request)
            if domain:
                domain_override = domain
                kwargs["use_https"] = protocol == "https"
        return super().save(domain_override=domain_override, **kwargs)

    def send_mail(
        self,
        subject_template_name,
        email_template_name,
        context,
        from_email,
        to_email,
        html_email_template_name=None,
    ):
        """Envia el correo con la capa de GearStack (un solo punto de salida)."""
        return send_gearstack_mail(
            subject=render_subject(subject_template_name, context),
            to=to_email,
            template=email_template_name,
            template_html=html_email_template_name,
            context=context,
            from_email=from_email,
        )


class GearStackSetPasswordForm(SetPasswordForm):
    """Nueva contrasena, con los textos en espanol que usa el resto de la app."""

    new_password1 = forms.CharField(
        label="Nueva contraseña",
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "new-password", "autofocus": True}
        ),
    )
    new_password2 = forms.CharField(
        label="Repite la contraseña nueva",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
