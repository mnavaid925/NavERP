from django.urls import path

from apps.documents import views

urlpatterns = [
    path(
        "integrations/connectors/",
        views.external_connector_list,
        name="external_connector_list",
    ),
    path(
        "integrations/connectors/create/",
        views.external_connector_create,
        name="external_connector_create",
    ),
    path(
        "integrations/connectors/<int:pk>/",
        views.external_connector_detail,
        name="external_connector_detail",
    ),
    path(
        "integrations/connectors/<int:pk>/edit/",
        views.external_connector_edit,
        name="external_connector_edit",
    ),
    path(
        "integrations/connectors/<int:pk>/delete/",
        views.external_connector_delete,
        name="external_connector_delete",
    ),
    path(
        "integrations/connectors/<int:pk>/test-connection/",
        views.external_connector_test_connection,
        name="external_connector_test_connection",
    ),
    path(
        "integrations/connectors/<int:pk>/rotate-secret/",
        views.external_connector_rotate_secret,
        name="external_connector_rotate_secret",
    ),
]
