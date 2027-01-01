from django.urls import path

from apps.documents import views

urlpatterns = [
    path("clm/dashboard/", views.clm_dashboard, name="clm_dashboard"),
    path("clm/dashboard/export/", views.clm_dashboard_export, name="clm_dashboard_export"),
    path("clm/execution/", views.clm_execution_queue, name="clm_execution_queue"),
    path("clm/contracts/", views.clm_contract_list, name="clm_contract_list"),
    path("clm/contracts/create/", views.clm_contract_create, name="clm_contract_create"),
    path("clm/contracts/<int:pk>/", views.clm_contract_detail, name="clm_contract_detail"),
    path("clm/contracts/<int:pk>/edit/", views.clm_contract_edit, name="clm_contract_edit"),
    path("clm/contracts/<int:pk>/delete/", views.clm_contract_delete, name="clm_contract_delete"),
    path("clm/contracts/<int:pk>/assemble/", views.clm_contract_assemble, name="clm_contract_assemble"),
    path("clm/contracts/<int:pk>/transition/", views.clm_contract_transition, name="clm_contract_transition"),
    path("clm/contracts/<int:pk>/envelope/", views.clm_contract_update_envelope, name="clm_contract_update_envelope"),
]
