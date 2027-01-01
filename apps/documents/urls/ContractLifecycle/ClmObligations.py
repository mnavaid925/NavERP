from django.urls import path

from apps.documents import views

urlpatterns = [
    path("clm/obligations/", views.clm_obligation_list, name="clm_obligation_list"),
    path("clm/obligations/create/", views.clm_obligation_create, name="clm_obligation_create"),
    path("clm/obligations/<int:pk>/", views.clm_obligation_detail, name="clm_obligation_detail"),
    path("clm/obligations/<int:pk>/edit/", views.clm_obligation_edit, name="clm_obligation_edit"),
    path("clm/obligations/<int:pk>/delete/", views.clm_obligation_delete, name="clm_obligation_delete"),
    path("clm/obligations/<int:pk>/transition/", views.clm_obligation_transition, name="clm_obligation_transition"),
]
