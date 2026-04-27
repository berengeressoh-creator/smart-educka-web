from django.contrib import admin

from .models import (
    AffectationNiveauEnseignant,
    BesoinHoraireClasse,
    BesoinHoraireNiveau,
    Bulletin,
    ConfigurationPedagogiqueMatiere,
    CoefficientSoumatiereNiveau,
    ClasseDeCourSoumatiere,
    Cours,
    CoursNonPlace,
    DisponibiliteProfesseur,
    Evaluation,
    Enseignant,
    FaireCourEns,
    GenerationEmploiDuTempsLog,
    HoraireOfficielNiveau,
    Jour,
    Matiere,
    MoyenneEleve,
    NoteEvaluation,
    PersonnelAdministratif,
    PlageHoraire,
    Pointage,
    RegroupementMatiere,
    SouMatiere,
)


@admin.register(Enseignant)
class EnseignantAdmin(admin.ModelAdmin):
    list_display = ("matricule_ens", "nom_ens", "prenom_ens", "ecole", "matiere", "autre_matiere_1", "autre_matiere_2", "contact_ens")
    search_fields = ("matricule_ens", "nom_ens", "prenom_ens", "contact_ens")
    list_filter = ("ecole", "matiere", "autre_matiere_1", "autre_matiere_2", "sexe_ens")


@admin.register(Matiere)
class MatiereAdmin(admin.ModelAdmin):
    list_display = ("libelle_matiere", "libelle_regroupement", "regroupement")
    search_fields = ("libelle_matiere", "libelle_regroupement")


@admin.register(SouMatiere)
class SouMatiereAdmin(admin.ModelAdmin):
    list_display = ("libelle_soumatiere", "matiere")
    search_fields = ("libelle_soumatiere", "matiere__libelle_matiere")


@admin.register(RegroupementMatiere)
class RegroupementMatiereAdmin(admin.ModelAdmin):
    list_display = ("libelle_regroupement",)
    search_fields = ("libelle_regroupement",)


@admin.register(Jour)
class JourAdmin(admin.ModelAdmin):
    list_display = ("jour", "ordre_jour")
    ordering = ("ordre_jour", "jour")


@admin.register(PlageHoraire)
class PlageHoraireAdmin(admin.ModelAdmin):
    list_display = ("plage_horaire", "heure_debut", "heure_fin", "ordre_creneau", "actif", "annee_scolaire", "ecole")
    list_filter = ("ecole", "annee_scolaire", "actif")


@admin.register(Cours)
class CoursAdmin(admin.ModelAdmin):
    list_display = (
        "libelle_cour",
        "enseignant",
        "classe_de_cour",
        "jour",
        "plage_horaire",
        "genere_automatiquement",
        "valide_manuellement",
        "ecole",
    )
    list_filter = ("ecole", "jour", "genere_automatiquement", "valide_manuellement")
    search_fields = ("libelle_cour", "enseignant__nom_ens", "enseignant__prenom_ens")


@admin.register(ClasseDeCourSoumatiere)
class ClasseDeCourSoumatiereAdmin(admin.ModelAdmin):
    list_display = ("classe_de_cour", "soumatiere", "coef_matiere", "niveau")


@admin.register(FaireCourEns)
class FaireCourEnsAdmin(admin.ModelAdmin):
    list_display = ("enseignant", "annee_scolaire", "libelle_classe", "nombre_heures_par_semaine", "actif", "groupe", "coef_matiere")
    list_filter = ("annee_scolaire", "actif")


@admin.register(BesoinHoraireNiveau)
class BesoinHoraireNiveauAdmin(admin.ModelAdmin):
    list_display = ("ecole", "annee_scolaire", "niveau", "matiere", "nombre_heures")
    list_filter = ("ecole", "annee_scolaire", "niveau")
    search_fields = ("niveau__libelle", "matiere__libelle_matiere")


@admin.register(HoraireOfficielNiveau)
class HoraireOfficielNiveauAdmin(admin.ModelAdmin):
    list_display = ("scope_label", "annee_scolaire", "niveau", "serie", "matiere", "nombre_heures_semaine", "actif")
    list_filter = ("ecole", "annee_scolaire", "niveau", "serie", "actif")
    search_fields = ("niveau__libelle", "serie", "matiere__libelle_matiere", "source_reference")


@admin.register(ConfigurationPedagogiqueMatiere)
class ConfigurationPedagogiqueMatiereAdmin(admin.ModelAdmin):
    list_display = (
        "scope_label",
        "annee_scolaire",
        "niveau",
        "serie",
        "matiere",
        "duree_seance_preferee",
        "bloc_consecutif_obligatoire",
        "decoupage_autorise",
        "actif",
    )
    list_filter = ("ecole", "annee_scolaire", "niveau", "matiere", "duree_seance_preferee", "bloc_consecutif_obligatoire", "decoupage_autorise", "actif")
    search_fields = ("niveau__libelle", "serie", "matiere__libelle_matiere")


@admin.register(BesoinHoraireClasse)
class BesoinHoraireClasseAdmin(admin.ModelAdmin):
    list_display = ("ecole", "annee_scolaire", "classe", "matiere", "nombre_heures")
    list_filter = ("ecole", "annee_scolaire", "classe__niveau")
    search_fields = ("classe__libelle", "matiere__libelle_matiere")


@admin.register(AffectationNiveauEnseignant)
class AffectationNiveauEnseignantAdmin(admin.ModelAdmin):
    list_display = ("ecole", "annee_scolaire", "professeur", "niveau", "actif")
    list_filter = ("ecole", "annee_scolaire", "niveau", "actif")
    search_fields = ("professeur__nom_ens", "professeur__prenom_ens", "niveau__libelle")


@admin.register(DisponibiliteProfesseur)
class DisponibiliteProfesseurAdmin(admin.ModelAdmin):
    list_display = ("professeur", "annee_scolaire", "jour", "plage_horaire", "disponible", "ecole")
    list_filter = ("ecole", "annee_scolaire", "disponible", "jour")
    search_fields = ("professeur__nom_ens", "professeur__prenom_ens")


@admin.register(GenerationEmploiDuTempsLog)
class GenerationEmploiDuTempsLogAdmin(admin.ModelAdmin):
    list_display = ("ecole", "annee_scolaire", "date_generation", "total_cours_a_placer", "total_cours_places", "total_cours_non_places", "simulation", "cree_par")
    list_filter = ("ecole", "annee_scolaire", "simulation")
    search_fields = ("ecole__nom_ecole", "annee_scolaire__libelle", "cree_par__username")


@admin.register(CoursNonPlace)
class CoursNonPlaceAdmin(admin.ModelAdmin):
    list_display = ("classe", "matiere", "professeur", "raison", "date_generation", "ecole")
    list_filter = ("ecole", "annee_scolaire", "date_generation")
    search_fields = ("classe__libelle", "matiere__libelle_matiere", "professeur__nom_ens", "raison")


@admin.register(Pointage)
class PointageAdmin(admin.ModelAdmin):
    list_display = ("enseignant", "mois_pointage", "date_debut", "date_fin", "nbre_heure", "ecole")
    list_filter = ("ecole", "mois_pointage")


@admin.register(Evaluation)
class EvaluationAdmin(admin.ModelAdmin):
    list_display = (
        "libelle_evaluation",
        "classe_de_cour",
        "soumatiere",
        "periode",
        "annee_scolaire",
        "date_evaluation",
        "coef_evaluation",
        "bareme",
        "ecole",
    )
    list_filter = ("ecole", "periode", "annee_scolaire", "classe_de_cour")
    search_fields = ("libelle_evaluation", "soumatiere__libelle_soumatiere", "classe_de_cour__libelle")


@admin.register(NoteEvaluation)
class NoteEvaluationAdmin(admin.ModelAdmin):
    list_display = ("evaluation", "eleve", "note", "coef_evaluation", "note_coef", "ecole")
    list_filter = ("ecole", "evaluation")
    search_fields = ("eleve__nom", "eleve__prenoms", "evaluation__libelle_evaluation")


@admin.register(MoyenneEleve)
class MoyenneEleveAdmin(admin.ModelAdmin):
    list_display = ("eleve", "classe_de_cour", "soumatiere", "periode", "moyenne_matiere", "coefficient", "moy_coef")
    list_filter = ("ecole", "annee_scolaire", "periode", "classe_de_cour")
    search_fields = ("eleve__nom", "eleve__prenoms", "soumatiere__libelle_soumatiere")


@admin.register(Bulletin)
class BulletinAdmin(admin.ModelAdmin):
    list_display = ("eleve", "classe_de_cour", "periode", "moy_generale", "rang_general", "moy_classe", "ecole")
    list_filter = ("ecole", "annee_scolaire", "periode", "classe_de_cour")
    search_fields = ("eleve__nom", "eleve__prenoms")


@admin.register(CoefficientSoumatiereNiveau)
class CoefficientSoumatiereNiveauAdmin(admin.ModelAdmin):
    list_display = ("niveau", "soumatiere", "coefficient", "actif")
    list_filter = ("niveau", "actif", "soumatiere__matiere")
    search_fields = ("niveau__libelle", "soumatiere__libelle_soumatiere", "soumatiere__matiere__libelle_matiere")


@admin.register(PersonnelAdministratif)
class PersonnelAdministratifAdmin(admin.ModelAdmin):
    list_display = (
        "matricule_personnel",
        "nom_personnel",
        "prenoms_personnel",
        "fonction_admin",
        "telephone_personnel1",
        "email",
        "ecole",
        "actif",
    )
    list_filter = ("ecole", "fonction_admin", "actif", "sexe_en_texte")
    search_fields = (
        "matricule_personnel",
        "nom_personnel",
        "prenoms_personnel",
        "telephone_personnel1",
        "email",
    )
