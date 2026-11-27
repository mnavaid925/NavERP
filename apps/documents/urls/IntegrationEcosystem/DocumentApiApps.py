from django.urls import path

from apps.documents import views

urlpatterns = [
    path(
        "integrations/api-apps/",
        views.document_api_app_list,
        name="document_api_app_list",
    ),
    path(
        "integrations/api-apps/create/",
        views.document_api_app_create,
        name="document_api_app_create",
    ),
    path(
        "integrations/api-apps/explorer/",
        views.document_api_explorer,
        name="document_api_explorer",
    ),
    path(
        "integrations/api-apps/<int:pk>/",
        views.document_api_app_detail,
        name="document_api_app_detail",
    ),
    path(
        "integrations/api-apps/<int:pk>/edit/",
        views.document_api_app_edit,
        name="document_api_app_edit",
    ),
    path(
        "integrations/api-apps/<int:pk>/delete/",
        views.document_api_app_delete,
        name="document_api_app_delete",
    ),
    path(
        "integrations/api/v1/documents/",
        views.api_v1_documents_list,
        name="api_v1_documents_list",
    ),
    path(
        "integrations/api/v1/documents/<int:pk>/",
        views.api_v1_document_detail,
        name="api_v1_document_detail",
    ),
]
