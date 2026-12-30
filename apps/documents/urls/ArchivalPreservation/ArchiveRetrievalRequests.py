from django.urls import path

from apps.documents import views

urlpatterns = [
    path("archival/retrievals/", views.archive_retrieval_request_list, name="archive_retrieval_request_list"),
    path("archival/retrievals/create/", views.archive_retrieval_request_create, name="archive_retrieval_request_create"),
    path("archival/retrievals/grant/<str:token>/", views.archive_retrieval_request_grant_view, name="archive_retrieval_request_grant_view"),
    path("archival/retrievals/<int:pk>/", views.archive_retrieval_request_detail, name="archive_retrieval_request_detail"),
    path("archival/retrievals/<int:pk>/edit/", views.archive_retrieval_request_edit, name="archive_retrieval_request_edit"),
    path("archival/retrievals/<int:pk>/delete/", views.archive_retrieval_request_delete, name="archive_retrieval_request_delete"),
    path("archival/retrievals/<int:pk>/approve/", views.archive_retrieval_request_approve, name="archive_retrieval_request_approve"),
    path("archival/retrievals/<int:pk>/reject/", views.archive_retrieval_request_reject, name="archive_retrieval_request_reject"),
    path("archival/retrievals/<int:pk>/mark-ready/", views.archive_retrieval_request_mark_ready, name="archive_retrieval_request_mark_ready"),
    path("archival/retrievals/<int:pk>/issue-grant/", views.archive_retrieval_request_issue_grant, name="archive_retrieval_request_issue_grant"),
    path("archival/retrievals/<int:pk>/revoke-grant/", views.archive_retrieval_request_revoke_grant, name="archive_retrieval_request_revoke_grant"),
]
