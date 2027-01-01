from django.urls import path

from apps.documents import views

urlpatterns = [
    path("clm/negotiations/", views.clm_negotiation_round_list, name="clm_negotiation_round_list"),
    path("clm/negotiations/create/", views.clm_negotiation_round_create, name="clm_negotiation_round_create"),
    path("clm/negotiations/<int:pk>/", views.clm_negotiation_round_detail, name="clm_negotiation_round_detail"),
    path("clm/negotiations/<int:pk>/edit/", views.clm_negotiation_round_edit, name="clm_negotiation_round_edit"),
    path("clm/negotiations/<int:pk>/delete/", views.clm_negotiation_round_delete, name="clm_negotiation_round_delete"),
    path("clm/negotiations/<int:pk>/decision/", views.clm_negotiation_round_decision, name="clm_negotiation_round_decision"),
]
