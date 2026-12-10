from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.GearStackLoginView.as_view(), name="login"),
    path("logout/", views.GearStackLogoutView.as_view(), name="logout"),
    path("signup/", views.signup, name="signup"),
    # Reset de contrasena: pedir el enlace, confirmar, y el cierre.
    path(
        "reset/",
        views.GearStackPasswordResetView.as_view(),
        name="password_reset",
    ),
    path(
        "reset/done/",
        views.GearStackPasswordResetDoneView.as_view(),
        name="password_reset_done",
    ),
    path(
        "reset/confirm/<uidb64>/<token>/",
        views.GearStackPasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path(
        "reset/complete/",
        views.GearStackPasswordResetCompleteView.as_view(),
        name="password_reset_complete",
    ),
]
