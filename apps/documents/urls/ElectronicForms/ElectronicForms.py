from django.urls import path

from apps.documents.views.ElectronicForms import ElectronicForms as views

urlpatterns = [
    path("forms/", views.electronic_form_list, name="electronic_form_list"),
    path("forms/create/", views.electronic_form_create, name="electronic_form_create"),
    path("forms/public/<str:token>/", views.electronic_form_public_intake, name="electronic_form_public_intake"),
    path("forms/kiosk/<str:token>/", views.electronic_form_kiosk_intake, name="electronic_form_kiosk_intake"),
    path("forms/<int:pk>/", views.electronic_form_detail, name="electronic_form_detail"),
    path("forms/<int:pk>/edit/", views.electronic_form_edit, name="electronic_form_edit"),
    path("forms/<int:pk>/delete/", views.electronic_form_delete, name="electronic_form_delete"),
    path("forms/<int:pk>/builder/", views.electronic_form_builder, name="electronic_form_builder"),
    path("forms/<int:pk>/builder/save/", views.electronic_form_builder_save, name="electronic_form_builder_save"),
    path("forms/<int:pk>/preview/", views.electronic_form_preview, name="electronic_form_preview"),
    path("forms/<int:pk>/publish/", views.electronic_form_publish, name="electronic_form_publish"),
    path("forms/<int:pk>/pause/", views.electronic_form_pause, name="electronic_form_pause"),
    path("forms/<int:pk>/archive/", views.electronic_form_archive, name="electronic_form_archive"),
    path("forms/<int:pk>/passcode/", views.electronic_form_set_passcode, name="electronic_form_set_passcode"),
    path("forms/<int:pk>/rotate-token/", views.electronic_form_rotate_token, name="electronic_form_rotate_token"),
]
