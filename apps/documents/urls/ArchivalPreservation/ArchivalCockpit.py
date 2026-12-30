from django.urls import path

from apps.documents import views

urlpatterns = [
    path("archival/worm-vault/", views.archival_worm_vault, name="archival_worm_vault"),
    path("archival/search/", views.archival_search, name="archival_search"),
    path("archival/dashboard/", views.archival_dashboard, name="archival_dashboard"),
]
