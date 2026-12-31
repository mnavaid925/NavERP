from django.urls import path

from apps.documents.views.ElectronicForms import ElectronicFormSubmissions as views

urlpatterns = [
    path("forms/submissions/", views.electronic_form_submission_list, name="electronic_form_submission_list"),
    path("forms/submissions/create/", views.electronic_form_submission_create, name="electronic_form_submission_create"),
    path("forms/submissions/inbox/", views.form_approval_inbox, name="form_approval_inbox"),
    path("forms/submissions/analytics/", views.electronic_form_analytics, name="electronic_form_analytics"),
    path("forms/submissions/export/", views.electronic_form_submission_export, name="electronic_form_submission_export"),
    path("forms/submissions/resume/<str:token>/", views.electronic_form_submission_resume, name="electronic_form_submission_resume"),
    path("forms/submissions/<int:pk>/", views.electronic_form_submission_detail, name="electronic_form_submission_detail"),
    path("forms/submissions/<int:pk>/edit/", views.electronic_form_submission_edit, name="electronic_form_submission_edit"),
    path("forms/submissions/<int:pk>/delete/", views.electronic_form_submission_delete, name="electronic_form_submission_delete"),
    path("forms/submissions/<int:pk>/step-action/", views.electronic_form_submission_step_action, name="electronic_form_submission_step_action"),
    path("forms/submissions/<int:pk>/generate-doc/", views.electronic_form_submission_generate_doc, name="electronic_form_submission_generate_doc"),
]
