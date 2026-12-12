from django.urls import path

from apps.documents import views

urlpatterns = [
    path("mobile/capture-jobs/", views.mobile_capture_job_list, name="mobile_capture_job_list"),
    path(
        "mobile/capture-jobs/create/",
        views.mobile_capture_job_create,
        name="mobile_capture_job_create",
    ),
    path(
        "mobile/capture-jobs/<int:pk>/",
        views.mobile_capture_job_detail,
        name="mobile_capture_job_detail",
    ),
    path(
        "mobile/capture-jobs/<int:pk>/edit/",
        views.mobile_capture_job_edit,
        name="mobile_capture_job_edit",
    ),
    path(
        "mobile/capture-jobs/<int:pk>/delete/",
        views.mobile_capture_job_delete,
        name="mobile_capture_job_delete",
    ),
]
