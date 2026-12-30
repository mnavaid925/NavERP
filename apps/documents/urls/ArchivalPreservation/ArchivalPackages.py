from django.urls import path

from apps.documents import views

urlpatterns = [
    path("archival/packages/", views.archival_package_list, name="archival_package_list"),
    path("archival/packages/create/", views.archival_package_create, name="archival_package_create"),
    path("archival/packages/<int:pk>/", views.archival_package_detail, name="archival_package_detail"),
    path("archival/packages/<int:pk>/edit/", views.archival_package_edit, name="archival_package_edit"),
    path("archival/packages/<int:pk>/delete/", views.archival_package_delete, name="archival_package_delete"),
    path("archival/packages/<int:pk>/verify-fixity/", views.archival_package_verify_fixity, name="archival_package_verify_fixity"),
    path("archival/packages/<int:pk>/vault-lock/", views.archival_package_advance_vault_lock, name="archival_package_advance_vault_lock"),
    path("archival/packages/<int:pk>/anchor/", views.archival_package_anchor, name="archival_package_anchor"),
    path("archival/packages/<int:pk>/export-manifest/", views.archival_package_export_manifest, name="archival_package_export_manifest"),
]
