from django.urls import path

from apps.documents import views

urlpatterns = [
    path("mobile/approvals/", views.mobile_approval_action_list, name="mobile_approval_action_list"),
    path(
        "mobile/approvals/create/",
        views.mobile_approval_action_create,
        name="mobile_approval_action_create",
    ),
    path(
        "mobile/approvals/<int:pk>/",
        views.mobile_approval_action_detail,
        name="mobile_approval_action_detail",
    ),
    path(
        "mobile/approvals/<int:pk>/edit/",
        views.mobile_approval_action_edit,
        name="mobile_approval_action_edit",
    ),
    path(
        "mobile/approvals/<int:pk>/delete/",
        views.mobile_approval_action_delete,
        name="mobile_approval_action_delete",
    ),
]
