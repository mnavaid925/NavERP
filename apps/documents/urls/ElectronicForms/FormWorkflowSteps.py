from django.urls import path

from apps.documents.views.ElectronicForms import FormWorkflowSteps as views

urlpatterns = [
    path("forms/workflow-steps/", views.form_workflow_step_list, name="form_workflow_step_list"),
    path("forms/workflow-steps/create/", views.form_workflow_step_create, name="form_workflow_step_create"),
    path("forms/workflow-steps/reorder/", views.form_workflow_step_reorder, name="form_workflow_step_reorder"),
    path("forms/workflow-steps/<int:pk>/", views.form_workflow_step_detail, name="form_workflow_step_detail"),
    path("forms/workflow-steps/<int:pk>/edit/", views.form_workflow_step_edit, name="form_workflow_step_edit"),
    path("forms/workflow-steps/<int:pk>/delete/", views.form_workflow_step_delete, name="form_workflow_step_delete"),
]
