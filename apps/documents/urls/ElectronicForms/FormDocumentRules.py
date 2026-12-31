from django.urls import path

from apps.documents.views.ElectronicForms import FormDocumentRules as views

urlpatterns = [
    path("forms/doc-rules/", views.form_document_rule_list, name="form_document_rule_list"),
    path("forms/doc-rules/create/", views.form_document_rule_create, name="form_document_rule_create"),
    path("forms/doc-rules/<int:pk>/", views.form_document_rule_detail, name="form_document_rule_detail"),
    path("forms/doc-rules/<int:pk>/edit/", views.form_document_rule_edit, name="form_document_rule_edit"),
    path("forms/doc-rules/<int:pk>/delete/", views.form_document_rule_delete, name="form_document_rule_delete"),
    path("forms/doc-rules/<int:pk>/test-merge/", views.form_document_rule_test_merge, name="form_document_rule_test_merge"),
]
