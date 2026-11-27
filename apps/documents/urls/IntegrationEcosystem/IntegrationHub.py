from django.urls import path

from apps.documents import views

urlpatterns = [
    path(
        "integrations/hub/",
        views.integration_hub,
        name="integration_hub",
    ),
]
