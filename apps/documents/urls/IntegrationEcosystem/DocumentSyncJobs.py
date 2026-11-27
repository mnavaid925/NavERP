from django.urls import path

from apps.documents import views

urlpatterns = [
    path(
        "integrations/sync-jobs/",
        views.document_sync_job_list,
        name="document_sync_job_list",
    ),
    path(
        "integrations/sync-jobs/create/",
        views.document_sync_job_create,
        name="document_sync_job_create",
    ),
    path(
        "integrations/sync-jobs/<int:pk>/",
        views.document_sync_job_detail,
        name="document_sync_job_detail",
    ),
    path(
        "integrations/sync-jobs/<int:pk>/edit/",
        views.document_sync_job_edit,
        name="document_sync_job_edit",
    ),
    path(
        "integrations/sync-jobs/<int:pk>/delete/",
        views.document_sync_job_delete,
        name="document_sync_job_delete",
    ),
    path(
        "integrations/sync-jobs/<int:pk>/run/",
        views.document_sync_job_run,
        name="document_sync_job_run",
    ),
]
