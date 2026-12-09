from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.GearStackLoginView.as_view(), name="login"),
    path("logout/", views.GearStackLogoutView.as_view(), name="logout"),
    path("signup/", views.signup, name="signup"),
]
