from django.urls import path

from apps.documents import views

urlpatterns = [
    path("mobile/devices/", views.mobile_device_list, name="mobile_device_list"),
    path("mobile/devices/create/", views.mobile_device_create, name="mobile_device_create"),
    path("mobile/devices/<int:pk>/", views.mobile_device_detail, name="mobile_device_detail"),
    path("mobile/devices/<int:pk>/edit/", views.mobile_device_edit, name="mobile_device_edit"),
    path("mobile/devices/<int:pk>/delete/", views.mobile_device_delete, name="mobile_device_delete"),
]
