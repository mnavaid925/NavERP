from django.urls import path

from apps.documents import views

urlpatterns = [
    path("mobile/notifications/", views.mobile_notification_list, name="mobile_notification_list"),
    path(
        "mobile/notifications/create/",
        views.mobile_notification_create,
        name="mobile_notification_create",
    ),
    path(
        "mobile/notifications/<int:pk>/",
        views.mobile_notification_detail,
        name="mobile_notification_detail",
    ),
    path(
        "mobile/notifications/<int:pk>/edit/",
        views.mobile_notification_edit,
        name="mobile_notification_edit",
    ),
    path(
        "mobile/notifications/<int:pk>/delete/",
        views.mobile_notification_delete,
        name="mobile_notification_delete",
    ),
]
