from django.urls import path

from apps.documents import views

urlpatterns = [
    path("clm/clauses/", views.clm_clause_list, name="clm_clause_list"),
    path("clm/clauses/create/", views.clm_clause_create, name="clm_clause_create"),
    path("clm/clauses/<int:pk>/", views.clm_clause_detail, name="clm_clause_detail"),
    path("clm/clauses/<int:pk>/edit/", views.clm_clause_edit, name="clm_clause_edit"),
    path("clm/clauses/<int:pk>/delete/", views.clm_clause_delete, name="clm_clause_delete"),
    path("clm/clauses/<int:pk>/transition/", views.clm_clause_transition, name="clm_clause_transition"),
]
