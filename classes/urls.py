from django.urls import path
from . import views

app_name = "classes"

urlpatterns = [
    # Classes
    path("", views.classe_list, name="classe_list"),
    path("ajouter/", views.classe_create, name="classe_create"),
    path("<int:pk>/modifier/", views.classe_update, name="classe_update"),
    path("<int:pk>/supprimer/", views.classe_delete, name="classe_delete"),
    path("<int:pk>/ajouter-eleve-prof/", views.classe_ajouter_eleve_prof, name="classe_ajouter_eleve_prof"),

    # Années scolaires
    path("annees/", views.annee_list, name="annee_list"),
    path("annees/ajouter/", views.annee_create, name="annee_create"),
    path("annees/<int:pk>/activer/", views.annee_activer, name="annee_activer"),
    path("annees/activer/<int:annee_id>/", views.annee_activer_par_annee, name="annee_activer_par_annee"),
    path("annees/<int:pk>/modifier/", views.annee_update, name="annee_update"),
    path("annees/<int:pk>/supprimer/", views.annee_delete, name="annee_delete"),


    # Niveaux
    path("niveaux/", views.niveau_list, name="niveau_list"),
    path("niveaux/ajouter/", views.niveau_create, name="niveau_create"),
    path("niveaux/<int:pk>/modifier/", views.niveau_update, name="niveau_update"),
    path("niveaux/<int:pk>/supprimer/", views.niveau_delete, name="niveau_delete"),


    # Groupes
    path("groupes/", views.groupe_list, name="groupe_list"),
    path("groupes/ajouter/", views.groupe_create, name="groupe_create"),
    path("groupes/<int:pk>/modifier/", views.groupe_update, name="groupe_update"),
    path("groupes/<int:pk>/supprimer/", views.groupe_delete, name="groupe_delete"),

    # Salles
    path("salles/", views.salle_list, name="salle_list"),
    path("salles/ajouter/", views.salle_create, name="salle_create"),
    path("salles/<int:pk>/modifier/", views.salle_update, name="salle_update"),
    path("salles/<int:pk>/supprimer/", views.salle_delete, name="salle_delete"),

    # Periodes
    path("periodes/", views.periode_list, name="periode_list"),
    path("periodes/ajouter/", views.periode_create, name="periode_create"),
    path("periodes/<int:pk>/modifier/", views.periode_update, name="periode_update"),
    path("periodes/<int:pk>/supprimer/", views.periode_delete, name="periode_delete"),

]
