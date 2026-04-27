from django.urls import path
from . import views

app_name = "students"

urlpatterns = [
    path("", views.eleve_list, name="eleve_list"),
    path("info/<int:pk>/", views.eleve_detail, name="eleve_detail"),
    path("ajouter/", views.eleve_create, name="eleve_create"),
    path("modifier/<int:pk>/", views.eleve_update, name="eleve_update"),
    path("supprimer/<int:pk>/", views.eleve_delete, name="eleve_delete"),
    path("stats/eleves/", views.eleves_stats, name="eleves_stats"),
    path("stats/eleves/pdf/", views.eleves_stats_pdf, name="eleves_stats_pdf"),
    path("eleves/", views.eleve_list, name="eleve_list"),

    # Parametrage referentiels
    path("parametres/origines/", views.origine_list, name="origine_list"),
    path("parametres/origines/ajouter/", views.origine_create, name="origine_create"),
    path("parametres/origines/<int:pk>/modifier/", views.origine_update, name="origine_update"),
    path("parametres/origines/<int:pk>/supprimer/", views.origine_delete, name="origine_delete"),

    path("parametres/localites/", views.localite_list, name="localite_list"),
    path("parametres/localites/ajouter/", views.localite_create, name="localite_create"),
    path("parametres/localites/<int:pk>/modifier/", views.localite_update, name="localite_update"),
    path("parametres/localites/<int:pk>/supprimer/", views.localite_delete, name="localite_delete"),

    path("parametres/nationalites/", views.nationalite_list, name="nationalite_list"),
    path("parametres/nationalites/ajouter/", views.nationalite_create, name="nationalite_create"),
    path("parametres/nationalites/<int:pk>/modifier/", views.nationalite_update, name="nationalite_update"),
    path("parametres/nationalites/<int:pk>/supprimer/", views.nationalite_delete, name="nationalite_delete"),

    path("parametres/liens-parentaux/", views.lien_parental_list, name="lien_parental_list"),
    path("parametres/liens-parentaux/ajouter/", views.lien_parental_create, name="lien_parental_create"),
    path("parametres/liens-parentaux/<int:pk>/modifier/", views.lien_parental_update, name="lien_parental_update"),
    path("parametres/liens-parentaux/<int:pk>/supprimer/", views.lien_parental_delete, name="lien_parental_delete"),
]
