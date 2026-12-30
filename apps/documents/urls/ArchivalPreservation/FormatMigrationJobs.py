from django.urls import path

from apps.documents import views

urlpatterns = [
    path("archival/migrations/", views.format_migration_job_list, name="format_migration_job_list"),
    path("archival/migrations/create/", views.format_migration_job_create, name="format_migration_job_create"),
    path("archival/migrations/<int:pk>/", views.format_migration_job_detail, name="format_migration_job_detail"),
    path("archival/migrations/<int:pk>/edit/", views.format_migration_job_edit, name="format_migration_job_edit"),
    path("archival/migrations/<int:pk>/delete/", views.format_migration_job_delete, name="format_migration_job_delete"),
    path("archival/migrations/<int:pk>/complete/", views.format_migration_job_complete, name="format_migration_job_complete"),
    path("archival/migrations/<int:pk>/cancel/", views.format_migration_job_cancel, name="format_migration_job_cancel"),
]
