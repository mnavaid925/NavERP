from django.urls import path

from apps.documents import views

urlpatterns = [
    path("archival/policies/", views.archive_policy_list, name="archive_policy_list"),
    path("archival/policies/create/", views.archive_policy_create, name="archive_policy_create"),
    path("archival/policies/<int:pk>/", views.archive_policy_detail, name="archive_policy_detail"),
    path("archival/policies/<int:pk>/edit/", views.archive_policy_edit, name="archive_policy_edit"),
    path("archival/policies/<int:pk>/delete/", views.archive_policy_delete, name="archive_policy_delete"),
    path("archival/policies/<int:pk>/preview/", views.archive_policy_preview, name="archive_policy_preview"),
]
