from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("items/partial/", views.item_list_partial, name="item_list_partial"),
    path("items/new/", views.item_form_modal, name="item_form_modal"),
    path("items/create/", views.item_create, name="item_create"),
    path("items/<int:pk>/", views.item_detail, name="item_detail"),
    path("items/<int:pk>/edit/", views.item_form_modal, name="item_edit_modal"),
    path("items/<int:pk>/update/", views.item_update, name="item_update"),
    path("items/<int:pk>/delete/", views.item_delete, name="item_delete"),
    path("categories/create/", views.category_create, name="category_create"),
    path("export.csv", views.export_csv, name="export_csv"),
]
