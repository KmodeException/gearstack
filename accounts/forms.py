"""Authentication and registration forms."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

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
