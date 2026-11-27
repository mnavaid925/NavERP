from django.urls import path

from apps.documents import views

urlpatterns = [
    path(
        "integrations/links/",
        views.external_record_link_list,
        name="external_record_link_list",
    ),
    path(
        "integrations/links/create/",
        views.external_record_link_create,
        name="external_record_link_create",
    ),
    path(
        "integrations/links/<int:pk>/",
        views.external_record_link_detail,
        name="external_record_link_detail",
    ),
    path(
        "integrations/links/<int:pk>/edit/",
        views.external_record_link_edit,
        name="external_record_link_edit",
    ),
    path(
        "integrations/links/<int:pk>/delete/",
        views.external_record_link_delete,
        name="external_record_link_delete",
    ),
    path(
        "integrations/links/<int:pk>/sync-now/",
        views.external_record_link_sync_now,
        name="external_record_link_sync_now",
    ),
]
