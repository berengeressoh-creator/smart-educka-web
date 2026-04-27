from datetime import date

from django import forms
from django.contrib.auth.models import User
from django.db.models import Q
from ecoles.models import FonctionAdmin
from students.models import LienParental

from .models import (
    Bulletin,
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
    SalaireEnseignant,
    SalairePersonnelAdministratif,
    SouMatiere,
    TauxHoraire,
    TauxPermanent,
    AvanceSalaire,
    AffectationNiveauEnseignant,
    BesoinHoraireClasse,
    BesoinHoraireNiveau,
    ConfigurationPedagogiqueMatiere,
    CotisationExceptionnelle,
)
from classes.models import AnneeScolaire, Classe, Niveau, Periode, SalleDeCours
from classes.utils import annee_active_pour_ecole


class EnseignantChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        base_matiere = obj.matiere.libelle_matiere if obj.matiere_id and obj.matiere else (obj.libelle_matiere or "-")
        return f"{obj} - {base_matiere}"


class BootstrapFormMixin:
    def _apply_bootstrap(self):
        for field in self.fields.values():
            widget = field.widget
            css_class = widget.attrs.get("class", "")
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = f"{css_class} form-check-input".strip()
            elif isinstance(widget, forms.Select):
                widget.attrs["class"] = f"{css_class} form-select".strip()
            else:
                widget.attrs["class"] = f"{css_class} form-control".strip()


class RegroupementMatiereForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = RegroupementMatiere
        fields = ["libelle_regroupement"]

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class MatiereForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Matiere
        fields = ["libelle_matiere", "libelle_regroupement", "regroupement"]

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class SouMatiereForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = SouMatiere
        fields = ["libelle_soumatiere", "matiere"]

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class EnseignantForm(BootstrapFormMixin, forms.ModelForm):
    login_identifier = forms.CharField(
        required=False,
        disabled=True,
        label="Identifiant de connexion",
        help_text="Genere automatiquement et utilise pour la connexion professeur.",
    )
    password_status = forms.CharField(
        required=False,
        disabled=True,
        label="Etat du mot de passe portail",
    )

    CIVILITE_CHOICES = (
        ("", "---------"),
        ("M.", "M."),
        ("Mme", "Mme"),
        ("Mlle", "Mlle"),
    )
    TYPE_PROF_CHOICES = (
        ("", "---------"),
        ("Permanent", "Permanent"),
        ("Vacataire", "Vacataire"),
    )
    SEXE_CHOICES = (
        ("", "---------"),
        ("Masculin", "Masculin"),
        ("Féminin", "Féminin"),
    )
    SITUATION_MATRI_CHOICES = (
        ("", "---------"),
        ("Marié(e)", "Marié(e)"),
        ("Célibataire", "Célibataire"),
        ("En concubinage", "En concubinage"),
    )

    class Meta:
        model = Enseignant
        exclude = [
            "ecole",
            "identifiant_unique_professeur",
            "mot_de_passe_professeur",
            "compte_utilisateur",
        ]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self.fields["civilite_ens"].widget = forms.Select(choices=self.CIVILITE_CHOICES)
        self.fields["type_prof_en_texte"].widget = forms.Select(choices=self.TYPE_PROF_CHOICES)
        self.fields["sexe_ens"].widget = forms.Select(choices=self.SEXE_CHOICES)
        self.fields["situation_matri"].widget = forms.Select(choices=self.SITUATION_MATRI_CHOICES)
        liens_parentaux = list(LienParental.objects.order_by("libelle").values_list("libelle", flat=True))
        current_lien = ""
        if self.instance and self.instance.pk:
            current_lien = self.instance.libelle_lien_parental or ""
        lien_choices = [("", "---------")] + [(item, item) for item in liens_parentaux]
        if current_lien and current_lien not in liens_parentaux:
            lien_choices.append((current_lien, f"{current_lien} (actuel)"))
        self.fields["libelle_lien_parental"].widget = forms.Select(choices=lien_choices)
        self.fields["libelle_lien_parental"].choices = lien_choices
        if current_lien:
            self.fields["libelle_lien_parental"].initial = current_lien
        self.fields["date_naiss_ens"].widget = forms.DateInput(attrs={"type": "date"})

        self.fields["matricule_ens"].label = "Matricule"
        self.fields["civilite_ens"].label = "Civilité"
        self.fields["nom_ens"].label = "Nom"
        self.fields["prenom_ens"].label = "Prénoms"
        self.fields["date_naiss_ens"].label = "Né(e) le"
        self.fields["lieu_naiss_ens"].label = "à"
        self.fields["contact_ens"].label = "Téléphone"
        self.fields["contact_ens2"].label = "Téléphone 2"
        self.fields["matiere"].label = "Matiere"
        self.fields["autre_matiere_1"].label = "Autre matiere 1"
        self.fields["autre_matiere_2"].label = "Autre matiere 2"
        self.fields["type_prof_en_texte"].label = "Type Prof"
        self.fields["situation_matri"].label = "Situation Matrimoniale"
        self.fields["nom_urgence"].label = "Nom"
        self.fields["prenom_urgence"].label = "Prénoms"
        self.fields["contact_urgence1"].label = "Téléphone 1"
        self.fields["contact_urgence2"].label = "Téléphone 2"
        self.fields["libelle_lien_parental"].label = "Lien de parenté"

        identifier = ""
        if self.instance and self.instance.pk:
            identifier = self.instance.identifiant_unique_professeur or ""
        self.fields["login_identifier"].initial = identifier or "Genere apres enregistrement"
        self.fields["password_status"].initial = (
            "Mot de passe initialise"
            if getattr(self.instance, "mot_de_passe_professeur", "")
            else "Mot de passe a definir lors de la premiere connexion"
        )

        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        cleaned["civilite_en_texte"] = cleaned.get("civilite_ens", "") or ""
        cleaned["type_prof_en_combo"] = cleaned.get("type_prof_en_texte", "") or ""
        cleaned["libelle_sexe_ens"] = cleaned.get("sexe_ens", "") or ""
        return cleaned


class JourForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Jour
        fields = ["jour", "ordre_jour"]

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class PlageHoraireForm(BootstrapFormMixin, forms.ModelForm):
    CRENEAU_CHOICES = (
        ("Matin", "Matin"),
        ("Apres Midi", "Apres Midi"),
    )

    class Meta:
        model = PlageHoraire
        fields = ["heure_debut", "heure_fin", "creneau", "ordre_creneau", "actif"]
        widgets = {
            "heure_debut": forms.TimeInput(format="%H:%M", attrs={"type": "time", "step": 60}),
            "heure_fin": forms.TimeInput(format="%H:%M", attrs={"type": "time", "step": 60}),
        }

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self.fields["heure_debut"].input_formats = ["%H:%M"]
        self.fields["heure_fin"].input_formats = ["%H:%M"]
        self.fields["creneau"] = forms.ChoiceField(choices=self.CRENEAU_CHOICES)
        self._apply_bootstrap()


class CoursForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Cours
        exclude = ["ecole"]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()
        if self.ecole:
            annee_active = annee_active_pour_ecole(self.ecole)
            self.fields["enseignant"].queryset = Enseignant.objects.filter(ecole=self.ecole).order_by("nom_ens", "prenom_ens")
            if annee_active:
                self.fields["classe_de_cour"].queryset = (
                    Classe.objects.filter(ecole=self.ecole, is_active=True, annee_scolaire=annee_active)
                    .order_by("libelle")
                )
                self.fields["plage_horaire"].queryset = (
                    PlageHoraire.objects.filter(ecole=self.ecole, annee_scolaire=annee_active).order_by("heure_debut")
                )
            else:
                self.fields["classe_de_cour"].queryset = Classe.objects.none()
                self.fields["plage_horaire"].queryset = PlageHoraire.objects.none()


class ClasseDeCourSoumatiereForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ClasseDeCourSoumatiere
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class SoumatiereNiveauCoefForm(BootstrapFormMixin, forms.Form):
    soumatiere = forms.ModelChoiceField(queryset=SouMatiere.objects.none(), label="Soumatiere")
    niveau = forms.ModelChoiceField(queryset=Niveau.objects.none(), label="Niveau")
    coef_matiere = forms.DecimalField(max_digits=6, decimal_places=2, min_value=0, label="Coefficient")
    libelle_soumatiere = forms.CharField(required=False, label="Libelle (auto)")

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self.fields["soumatiere"].queryset = SouMatiere.objects.select_related("matiere").order_by("libelle_soumatiere")
        self.fields["niveau"].queryset = Niveau.objects.order_by("libelle")
        self.fields["libelle_soumatiere"].widget.attrs["readonly"] = True
        self.fields["libelle_soumatiere"].help_text = "Genere automatiquement: Soumatiere - Niveau"
        self._apply_bootstrap()


class FaireCourEnsForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = FaireCourEns
        exclude = ["matiere"]

    def __init__(self, *args, **kwargs):
        ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        if ecole:
            self.fields["enseignant"].queryset = Enseignant.objects.filter(ecole=ecole).select_related("matiere").order_by("nom_ens", "prenom_ens")
            self.fields["classe_de_cour"].queryset = Classe.objects.filter(ecole=ecole, is_active=True).select_related("niveau", "annee_scolaire").order_by("libelle")

        self.fields["nombre_heures_par_semaine"].label = "Heures par semaine"
        self._apply_bootstrap()


def _matieres_pour_niveau(niveau):
    if not niveau:
        return Matiere.objects.none()

    linked_matiere_ids = (
        ClasseDeCourSoumatiere.objects.filter(niveau=niveau)
        .values_list("soumatiere__matiere_id", flat=True)
        .distinct()
    )
    queryset = Matiere.objects.filter(id__in=linked_matiere_ids).order_by("libelle_matiere")
    if queryset.exists():
        return queryset
    return Matiere.objects.order_by("libelle_matiere")


class BesoinHoraireNiveauForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = BesoinHoraireNiveau
        fields = ["annee_scolaire", "niveau", "matiere", "nombre_heures"]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        active_year = annee_active_pour_ecole(self.ecole) if self.ecole else None
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.none()
        self.fields["niveau"].queryset = Niveau.objects.none()
        self.fields["matiere"].queryset = Matiere.objects.none()

        if self.ecole:
            self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.filter(ecoles__ecole=self.ecole).distinct().order_by("-libelle")
            niveau_ids = Classe.objects.filter(ecole=self.ecole, is_active=True).values_list("niveau_id", flat=True).distinct()
            self.fields["niveau"].queryset = Niveau.objects.filter(id__in=niveau_ids).order_by("libelle")
            if active_year:
                self.fields["annee_scolaire"].initial = active_year

        selected_niveau_id = self.data.get("niveau") or self.initial.get("niveau") or getattr(self.instance, "niveau_id", None)
        if selected_niveau_id:
            self.fields["matiere"].queryset = _matieres_pour_niveau(selected_niveau_id)
        elif self.instance and self.instance.pk:
            self.fields["matiere"].queryset = _matieres_pour_niveau(self.instance.niveau)
        else:
            self.fields["matiere"].queryset = Matiere.objects.order_by("libelle_matiere")

        self.fields["nombre_heures"].label = "Heures hebdomadaires"
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        niveau = cleaned.get("niveau")
        matiere = cleaned.get("matiere")
        if niveau and matiere and not _matieres_pour_niveau(niveau).filter(pk=matiere.pk).exists():
            self.add_error("matiere", "Cette matiere n'est pas enseignee dans ce niveau.")
        return cleaned


class BesoinHoraireClasseForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = BesoinHoraireClasse
        fields = ["annee_scolaire", "classe", "matiere", "nombre_heures"]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        active_year = annee_active_pour_ecole(self.ecole) if self.ecole else None
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.none()
        self.fields["classe"].queryset = Classe.objects.none()
        self.fields["matiere"].queryset = Matiere.objects.none()
        if self.ecole:
            annees = AnneeScolaire.objects.filter(ecoles__ecole=self.ecole).distinct().order_by("-libelle")
            classes = Classe.objects.filter(ecole=self.ecole, is_active=True).select_related("niveau", "annee_scolaire").order_by("libelle")
            self.fields["annee_scolaire"].queryset = annees
            self.fields["classe"].queryset = classes
            if active_year:
                self.fields["annee_scolaire"].initial = active_year

        selected_annee_id = self.data.get("annee_scolaire") or self.initial.get("annee_scolaire") or getattr(self.instance, "annee_scolaire_id", None)
        if selected_annee_id and self.ecole:
            self.fields["classe"].queryset = self.fields["classe"].queryset.filter(annee_scolaire_id=selected_annee_id)

        selected_classe_id = self.data.get("classe") or self.initial.get("classe") or getattr(self.instance, "classe_id", None)
        if selected_classe_id:
            try:
                classe = Classe.objects.select_related("niveau").get(pk=selected_classe_id)
                self.fields["matiere"].queryset = _matieres_pour_niveau(classe.niveau)
            except Classe.DoesNotExist:
                self.fields["matiere"].queryset = Matiere.objects.none()
        else:
            self.fields["matiere"].queryset = Matiere.objects.order_by("libelle_matiere")

        self.fields["nombre_heures"].label = "Heures hebdomadaires"
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        annee = cleaned.get("annee_scolaire")
        classe = cleaned.get("classe")
        matiere = cleaned.get("matiere")
        if annee and classe and classe.annee_scolaire_id != annee.id:
            self.add_error("classe", "La classe doit appartenir a l'annee scolaire choisie.")
        if classe and matiere and not _matieres_pour_niveau(classe.niveau).filter(pk=matiere.pk).exists():
            self.add_error("matiere", "Cette matiere n'est pas enseignee dans le niveau de cette classe.")
        return cleaned


class OfficialHoursLoadForm(BootstrapFormMixin, forms.Form):
    annee_scolaire = forms.ModelChoiceField(queryset=AnneeScolaire.objects.none(), label="Annee scolaire")
    niveau = forms.ModelChoiceField(queryset=Niveau.objects.none(), label="Niveau")
    overwrite_existing = forms.BooleanField(required=False, label="Ecraser les besoins existants")
    update_missing_only = forms.BooleanField(required=False, label="Mettre a jour uniquement les matieres absentes")

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        active_year = annee_active_pour_ecole(self.ecole) if self.ecole else None
        if self.ecole:
            self.fields["annee_scolaire"].queryset = (
                AnneeScolaire.objects.filter(ecoles__ecole=self.ecole).distinct().order_by("-libelle")
            )
            niveau_ids = (
                Classe.objects.filter(ecole=self.ecole, is_active=True)
                .values_list("niveau_id", flat=True)
                .distinct()
            )
            self.fields["niveau"].queryset = Niveau.objects.filter(id__in=niveau_ids).order_by("libelle")
            if active_year:
                self.fields["annee_scolaire"].initial = active_year

        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("overwrite_existing") and cleaned.get("update_missing_only"):
            self.add_error("update_missing_only", "Choisis soit l'ecrasement, soit la mise a jour des matieres absentes.")
        return cleaned


class HoraireOfficielNiveauForm(BootstrapFormMixin, forms.ModelForm):
    PORTEE_CHOICES = (
        ("global", "Reference nationale"),
        ("ecole", "Reference propre a cette ecole"),
    )

    portee = forms.ChoiceField(choices=PORTEE_CHOICES, label="Portee")

    class Meta:
        model = HoraireOfficielNiveau
        fields = [
            "annee_scolaire",
            "niveau",
            "serie",
            "matiere",
            "nombre_heures_semaine",
            "volume_reference",
            "charge_professeur",
            "type_volume",
            "actif",
            "source_reference",
        ]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        active_year = annee_active_pour_ecole(self.ecole) if self.ecole else None
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.none()
        self.fields["niveau"].queryset = Niveau.objects.order_by("libelle")
        self.fields["matiere"].queryset = Matiere.objects.order_by("libelle_matiere")
        self.fields["type_volume"].label = "Type de volume"
        self.fields["nombre_heures_semaine"].label = "Heures eleves / semaine"
        self.fields["charge_professeur"].label = "Charge professeur / semaine"
        self.fields["volume_reference"].label = "Volume officiel brut"
        self.fields["source_reference"].label = "Source"
        self.fields["serie"].help_text = "Laisser vide pour les niveaux sans serie."
        self.fields["volume_reference"].help_text = "Ex.: 1 + (2h), 0 + (1h30), 4h"
        self.fields["charge_professeur"].help_text = "Optionnel: charge hebdomadaire du professeur si differente."
        self.fields["source_reference"].initial = "DPFC - Horaires dans l'enseignement secondaire general"
        if self.ecole:
            self.fields["annee_scolaire"].queryset = (
                AnneeScolaire.objects.filter(ecoles__ecole=self.ecole).distinct().order_by("-libelle")
            )
            if active_year:
                self.fields["annee_scolaire"].initial = active_year

        if self.instance and self.instance.pk:
            self.fields["portee"].initial = "ecole" if self.instance.ecole_id else "global"
        else:
            self.fields["portee"].initial = "global"

        selected_niveau_id = (
            self.data.get("niveau")
            or self.initial.get("niveau")
            or getattr(self.instance, "niveau_id", None)
        )
        if selected_niveau_id:
            self.fields["matiere"].queryset = _matieres_pour_niveau(selected_niveau_id)

        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        niveau = cleaned.get("niveau")
        matiere = cleaned.get("matiere")
        if niveau and matiere and not _matieres_pour_niveau(niveau).filter(pk=matiere.pk).exists():
            self.add_error("matiere", "Cette matiere n'est pas enseignee dans ce niveau.")
        return cleaned


class ConfigurationPedagogiqueMatiereForm(BootstrapFormMixin, forms.ModelForm):
    PORTEE_CHOICES = (
        ("global", "Configuration globale"),
        ("ecole", "Configuration de cette ecole"),
    )

    portee = forms.ChoiceField(choices=PORTEE_CHOICES, label="Portee")

    class Meta:
        model = ConfigurationPedagogiqueMatiere
        fields = [
            "annee_scolaire",
            "niveau",
            "serie",
            "matiere",
            "duree_seance_preferee",
            "bloc_consecutif_obligatoire",
            "decoupage_autorise",
            "actif",
        ]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        active_year = annee_active_pour_ecole(self.ecole) if self.ecole else None
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.none()
        self.fields["niveau"].queryset = Niveau.objects.order_by("libelle")
        self.fields["matiere"].queryset = Matiere.objects.order_by("libelle_matiere")
        self.fields["duree_seance_preferee"].label = "Duree preferee de la seance"
        self.fields["bloc_consecutif_obligatoire"].label = "Bloc consecutif obligatoire"
        self.fields["decoupage_autorise"].label = "Autoriser le decoupage"
        self.fields["serie"].help_text = "Laisser vide si la configuration vaut pour tout le niveau."
        if self.ecole:
            self.fields["annee_scolaire"].queryset = (
                AnneeScolaire.objects.filter(ecoles__ecole=self.ecole).distinct().order_by("-libelle")
            )
            if active_year:
                self.fields["annee_scolaire"].initial = active_year

        if self.instance and self.instance.pk:
            self.fields["portee"].initial = "ecole" if self.instance.ecole_id else "global"
        else:
            self.fields["portee"].initial = "ecole"

        selected_niveau_id = (
            self.data.get("niveau")
            or self.initial.get("niveau")
            or getattr(self.instance, "niveau_id", None)
        )
        if selected_niveau_id:
            self.fields["matiere"].queryset = _matieres_pour_niveau(selected_niveau_id)

        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        niveau = cleaned.get("niveau")
        matiere = cleaned.get("matiere")
        if niveau and matiere and not _matieres_pour_niveau(niveau).filter(pk=matiere.pk).exists():
            self.add_error("matiere", "Cette matiere n'est pas enseignee dans ce niveau.")
        return cleaned


class AffectationNiveauEnseignantForm(BootstrapFormMixin, forms.Form):
    annee_scolaire = forms.ModelChoiceField(queryset=AnneeScolaire.objects.none(), label="Annee scolaire")
    professeur = EnseignantChoiceField(queryset=Enseignant.objects.none(), label="Professeur")
    niveaux = forms.ModelMultipleChoiceField(
        queryset=Niveau.objects.none(),
        required=False,
        label="Niveaux autorises",
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        active_year = annee_active_pour_ecole(self.ecole) if self.ecole else None
        if self.ecole:
            self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.filter(ecoles__ecole=self.ecole).distinct().order_by("-libelle")
            self.fields["professeur"].queryset = (
                Enseignant.objects.filter(ecole=self.ecole)
                .select_related("matiere", "autre_matiere_1", "autre_matiere_2")
                .order_by("nom_ens", "prenom_ens")
            )
            niveau_ids = Classe.objects.filter(ecole=self.ecole, is_active=True).values_list("niveau_id", flat=True).distinct()
            self.fields["niveaux"].queryset = Niveau.objects.filter(id__in=niveau_ids).order_by("libelle")
            if active_year:
                self.fields["annee_scolaire"].initial = active_year

        annee_id = self.data.get("annee_scolaire") or self.initial.get("annee_scolaire")
        professeur_id = self.data.get("professeur") or self.initial.get("professeur")
        if not self.is_bound and self.ecole and annee_id and professeur_id:
            selected = AffectationNiveauEnseignant.objects.filter(
                ecole=self.ecole,
                annee_scolaire_id=annee_id,
                professeur_id=professeur_id,
                actif=True,
            ).values_list("niveau_id", flat=True)
            self.fields["niveaux"].initial = list(selected)

        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        annee = cleaned.get("annee_scolaire")
        professeur = cleaned.get("professeur")
        niveaux = cleaned.get("niveaux")
        if self.ecole and professeur and professeur.ecole_id != self.ecole.id:
            self.add_error("professeur", "Ce professeur n'appartient pas a l'ecole active.")
        if self.ecole and annee and niveaux:
            available_ids = set(
                Classe.objects.filter(
                    ecole=self.ecole,
                    annee_scolaire=annee,
                    is_active=True,
                ).values_list("niveau_id", flat=True)
            )
            invalid = [niveau.libelle for niveau in niveaux if niveau.id not in available_ids]
            if invalid:
                self.add_error("niveaux", "Ces niveaux n'ont pas de classe active pour l'annee choisie: " + ", ".join(invalid))
        return cleaned


class DisponibiliteProfesseurFilterForm(BootstrapFormMixin, forms.Form):
    professeur = forms.ModelChoiceField(queryset=Enseignant.objects.none(), required=False, label="Professeur")
    annee_scolaire = forms.ModelChoiceField(queryset=AnneeScolaire.objects.none(), required=False, label="Annee scolaire")

    def __init__(self, *args, **kwargs):
        ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        if ecole:
            self.fields["professeur"].queryset = Enseignant.objects.filter(ecole=ecole).order_by("nom_ens", "prenom_ens")
            self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct().order_by("-libelle")
        self._apply_bootstrap()


class TimetableGenerationForm(BootstrapFormMixin, forms.Form):
    annee_scolaire = forms.ModelChoiceField(queryset=AnneeScolaire.objects.none(), label="Annee scolaire")
    niveau = forms.ModelChoiceField(
        queryset=Niveau.objects.none(),
        required=False,
        label="Niveau cible",
        help_text="Optionnel. Si renseigne sans classes, toutes les classes actives de ce niveau seront generees.",
    )
    classes = forms.ModelMultipleChoiceField(
        queryset=Classe.objects.none(),
        required=False,
        label="Classes cibles",
        help_text="Laisser vide pour generer toutes les classes actives.",
        widget=forms.SelectMultiple(attrs={"size": 8}),
    )

    def __init__(self, *args, **kwargs):
        ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        if ecole:
            annees_qs = AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct().order_by("-libelle")
            classes_qs = Classe.objects.filter(ecole=ecole, is_active=True).select_related("annee_scolaire").order_by("libelle")
            niveau_ids = classes_qs.values_list("niveau_id", flat=True).distinct()
            self.fields["annee_scolaire"].queryset = annees_qs
            self.fields["niveau"].queryset = Niveau.objects.filter(id__in=niveau_ids).order_by("libelle")
            self.fields["classes"].queryset = classes_qs
            active_year = annee_active_pour_ecole(ecole)
            selected_year_id = self.data.get("annee_scolaire") or self.initial.get("annee_scolaire")
            selected_niveau_id = self.data.get("niveau") or self.initial.get("niveau")
            if hasattr(selected_year_id, "id"):
                selected_year_id = selected_year_id.id
            if active_year:
                self.fields["annee_scolaire"].initial = active_year
            if selected_year_id:
                self.fields["classes"].queryset = classes_qs.filter(annee_scolaire_id=selected_year_id)
            elif active_year:
                self.fields["classes"].queryset = classes_qs.filter(annee_scolaire=active_year)
            if selected_niveau_id:
                self.fields["classes"].queryset = self.fields["classes"].queryset.filter(niveau_id=selected_niveau_id)
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        annee = cleaned.get("annee_scolaire")
        niveau = cleaned.get("niveau")
        classes = cleaned.get("classes")
        if annee and classes:
            invalid = [item.libelle for item in classes if item.annee_scolaire_id != annee.id]
            if invalid:
                self.add_error("classes", "Toutes les classes selectionnees doivent appartenir a l'annee scolaire choisie.")
        if niveau and classes:
            invalid = [item.libelle for item in classes if item.niveau_id != niveau.id]
            if invalid:
                self.add_error("classes", "Toutes les classes selectionnees doivent appartenir au niveau choisi.")
        return cleaned


class TimetableManualMoveForm(BootstrapFormMixin, forms.Form):
    cours = forms.ModelChoiceField(queryset=Cours.objects.none(), label="Cours a deplacer")
    jour = forms.ModelChoiceField(queryset=Jour.objects.none(), label="Nouveau jour")
    plage_horaire = forms.ModelChoiceField(queryset=PlageHoraire.objects.none(), label="Nouvelle plage horaire")
    salle_de_cour = forms.ModelChoiceField(queryset=SalleDeCours.objects.none(), required=False, label="Salle")
    valide_manuellement = forms.BooleanField(required=False, initial=True, label="Marquer comme valide manuellement")

    def __init__(self, *args, **kwargs):
        ecole = kwargs.pop("ecole", None)
        annee_scolaire = kwargs.pop("annee_scolaire", None)
        super().__init__(*args, **kwargs)
        self.fields["salle_de_cour"].queryset = SalleDeCours.objects.none()
        if ecole:
            cours_qs = Cours.objects.filter(ecole=ecole).select_related("classe_de_cour", "matiere", "enseignant")
            if annee_scolaire:
                cours_qs = cours_qs.filter(classe_de_cour__annee_scolaire=annee_scolaire)
                self.fields["plage_horaire"].queryset = PlageHoraire.objects.filter(ecole=ecole, annee_scolaire=annee_scolaire, actif=True).order_by("ordre_creneau", "heure_debut")
            else:
                self.fields["plage_horaire"].queryset = PlageHoraire.objects.filter(ecole=ecole, actif=True).order_by("ordre_creneau", "heure_debut")
            self.fields["cours"].queryset = cours_qs.filter(matiere__isnull=False).order_by("classe_de_cour__libelle", "jour__ordre_jour", "plage_horaire__ordre_creneau")
            self.fields["jour"].queryset = Jour.objects.order_by("ordre_jour", "jour")
            self.fields["salle_de_cour"].queryset = SalleDeCours.objects.filter(ecole=ecole).order_by("libelle")
        self._apply_bootstrap()


class PointageForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Pointage
        exclude = ["ecole"]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()
        if self.ecole:
            self.fields["enseignant"].queryset = Enseignant.objects.filter(ecole=self.ecole).order_by("nom_ens", "prenom_ens")


class ManualPointageForm(BootstrapFormMixin, forms.Form):
    mois_pointage = forms.CharField(
        label="Mois concerne",
        widget=forms.TextInput(attrs={"type": "month"}),
    )
    date_debut = forms.DateField(
        label="Date de debut",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_fin = forms.DateField(
        label="Date de fin",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()

    def clean_mois_pointage(self):
        value = (self.cleaned_data.get("mois_pointage") or "").strip()
        try:
            year_str, month_str = value.split("-", 1)
            date(int(year_str), int(month_str), 1)
        except (TypeError, ValueError):
            raise forms.ValidationError("Selectionne le mois concerne.")
        return value

    def clean(self):
        cleaned = super().clean()
        mois_pointage = cleaned.get("mois_pointage")
        date_debut = cleaned.get("date_debut")
        date_fin = cleaned.get("date_fin")

        selected_year = None
        selected_month = None
        if mois_pointage:
            try:
                selected_year, selected_month = [int(part) for part in mois_pointage.split("-", 1)]
            except (TypeError, ValueError):
                selected_year = None
                selected_month = None

        if selected_year and selected_month:
            if date_debut and (date_debut.year != selected_year or date_debut.month != selected_month):
                self.add_error("date_debut", "La date de debut doit appartenir au mois concerne.")
            if date_fin and (date_fin.year != selected_year or date_fin.month != selected_month):
                self.add_error("date_fin", "La date de fin doit appartenir au mois concerne.")

        if date_debut and date_fin and date_debut > date_fin:
            self.add_error("date_fin", "La date de fin doit etre superieure ou egale a la date de debut.")
        return cleaned


class PointageHoursRangeForm(BootstrapFormMixin, forms.Form):
    date_debut = forms.DateField(
        label="Date de debut",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_fin = forms.DateField(
        label="Date de fin",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        date_debut = cleaned.get("date_debut")
        date_fin = cleaned.get("date_fin")
        if date_debut and date_fin and date_debut > date_fin:
            self.add_error("date_fin", "La date de fin doit etre superieure ou egale a la date de debut.")
        return cleaned


class PointageHoursTeacherForm(PointageHoursRangeForm):
    enseignant = forms.ModelChoiceField(
        queryset=Enseignant.objects.none(),
        label="Enseignant",
    )

    def __init__(self, *args, **kwargs):
        ecole = kwargs.pop("ecole", None)
        annee_active = kwargs.pop("annee_active", None)
        super().__init__(*args, **kwargs)
        queryset = Enseignant.objects.none()
        if ecole and annee_active:
            queryset = (
                Enseignant.objects.filter(
                    ecole=ecole,
                    faire_cours__classe_de_cour__annee_scolaire=annee_active,
                )
                .distinct()
                .order_by("nom_ens", "prenom_ens")
            )
        self.fields["enseignant"].queryset = queryset


class SalaryGenerationForm(BootstrapFormMixin, forms.Form):
    mois_salaire = forms.CharField(
        label="Mois du salaire",
        widget=forms.TextInput(attrs={"type": "month"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()

    def clean_mois_salaire(self):
        value = (self.cleaned_data.get("mois_salaire") or "").strip()
        if len(value) != 7 or value[4] != "-":
            raise forms.ValidationError("Selectionne le mois du salaire.")
        return value


class TauxHoraireForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = TauxHoraire
        fields = ["libelle", "montant_taux_horaire", "taxe_prelever_pourcentage", "annee_scolaire", "actif"]
        labels = {
            "libelle": "Libelle du taux vacataire",
            "montant_taux_horaire": "Montant horaire vacataire",
            "taxe_prelever_pourcentage": "Taxe a prelever (%)",
            "annee_scolaire": "Annee scolaire",
            "actif": "Actif",
        }

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.order_by("-libelle")
        self._apply_bootstrap()


class TauxPermanentForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = TauxPermanent
        fields = ["libelle", "montant_heure_supplementaire", "taxe_pourcentage", "annee_scolaire", "actif"]
        labels = {
            "libelle": "Libelle du taux permanent",
            "montant_heure_supplementaire": "Montant heure supplementaire",
            "taxe_pourcentage": "Taxe (%)",
            "annee_scolaire": "Annee scolaire",
            "actif": "Actif",
        }

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.order_by("-libelle")
        self._apply_bootstrap()


class AvanceSalaireForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = AvanceSalaire
        fields = ["enseignant", "libelle", "montant_avance", "mois_deduction", "date_avance", "note", "annee_scolaire"]
        widgets = {
            "mois_deduction": forms.TextInput(attrs={"type": "month"}),
            "date_avance": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        ecole = kwargs.pop("ecole", None)
        annee_active = kwargs.pop("annee_active", None)
        super().__init__(*args, **kwargs)
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.order_by("-libelle")
        queryset = Enseignant.objects.none()
        if ecole and annee_active:
            queryset = (
                Enseignant.objects.filter(
                    ecole=ecole,
                    faire_cours__classe_de_cour__annee_scolaire=annee_active,
                )
                .distinct()
                .order_by("nom_ens", "prenom_ens")
            )
        elif ecole:
            queryset = Enseignant.objects.filter(ecole=ecole).order_by("nom_ens", "prenom_ens")
        self.fields["enseignant"].queryset = queryset
        self._apply_bootstrap()


class CotisationExceptionnelleForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = CotisationExceptionnelle
        fields = ["libelle", "montant_cotisation", "mois_execution", "date_decision", "annee_scolaire", "actif"]
        widgets = {
            "mois_execution": forms.TextInput(attrs={"type": "month"}),
            "date_decision": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.order_by("-libelle")
        self._apply_bootstrap()


class SalaireEnseignantForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = SalaireEnseignant
        fields = [
            "taux_horaire",
            "taux_permanent",
            "prime",
            "statut",
            "date_paiement",
        ]
        widgets = {
            "date_paiement": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        ecole = kwargs.pop("ecole", None)
        annee_active = kwargs.pop("annee_active", None)
        super().__init__(*args, **kwargs)
        self.fields["taux_horaire"].queryset = TauxHoraire.objects.none()
        self.fields["taux_permanent"].queryset = TauxPermanent.objects.none()
        if ecole and annee_active:
            self.fields["taux_horaire"].queryset = TauxHoraire.objects.filter(
                ecole=ecole,
                annee_scolaire=annee_active,
            ).order_by("libelle")
            self.fields["taux_permanent"].queryset = TauxPermanent.objects.filter(
                ecole=ecole,
                annee_scolaire=annee_active,
            ).order_by("libelle")
        self._apply_bootstrap()


class SalairePersonnelAdministratifForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = SalairePersonnelAdministratif
        fields = [
            "avs",
            "cotisation_exceptionnelle",
            "statut",
            "date_paiement",
        ]
        widgets = {
            "date_paiement": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class EvaluationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Evaluation
        exclude = ["ecole", "valider_export"]
        widgets = {
            "date_evaluation": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()
        if self.ecole:
            self.fields["classe_de_cour"].queryset = Classe.objects.filter(ecole=self.ecole, is_active=True).order_by("libelle")
            self.fields["periode"].queryset = Periode.objects.filter(ecole=self.ecole).order_by("ordre")
            self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.order_by("-libelle")

            selected_classe_id = self.data.get("classe_de_cour") or (self.instance.classe_de_cour_id if self.instance.pk else None)
            if selected_classe_id:
                matiere_ids = (
                    Cours.objects.filter(
                        ecole=self.ecole,
                        classe_de_cour_id=selected_classe_id,
                        matiere__isnull=False,
                    )
                    .values_list("matiere_id", flat=True)
                    .distinct()
                )
                self.fields["soumatiere"].queryset = (
                    SouMatiere.objects.filter(matiere_id__in=matiere_ids)
                    .distinct()
                    .order_by("libelle_soumatiere")
                )
            else:
                self.fields["soumatiere"].queryset = SouMatiere.objects.none()

            selected_soumatiere_id = self.data.get("soumatiere") or (self.instance.soumatiere_id if self.instance.pk else None)
            if selected_soumatiere_id:
                try:
                    selected_soumatiere = SouMatiere.objects.get(pk=selected_soumatiere_id)
                    prof_ids = (
                        Cours.objects.filter(
                            ecole=self.ecole,
                            classe_de_cour_id=selected_classe_id,
                            matiere=selected_soumatiere.matiere,
                            enseignant__isnull=False,
                        )
                        .values_list("enseignant_id", flat=True)
                        .distinct()
                    )
                    self.fields["professeur"].queryset = Enseignant.objects.filter(
                        ecole=self.ecole, id__in=prof_ids
                    ).order_by("nom_ens", "prenom_ens")
                except SouMatiere.DoesNotExist:
                    self.fields["professeur"].queryset = Enseignant.objects.none()
            else:
                self.fields["professeur"].queryset = Enseignant.objects.none()

    def clean(self):
        cleaned = super().clean()
        classe = cleaned.get("classe_de_cour")
        soumatiere = cleaned.get("soumatiere")
        professeur = cleaned.get("professeur")

        if classe and soumatiere:
            ok = Cours.objects.filter(
                ecole=self.ecole,
                classe_de_cour=classe,
                matiere=soumatiere.matiere,
            ).exists()
            if not ok:
                self.add_error("soumatiere", "Cette soumatiere ne correspond pas a une matiere enseignee dans la classe selectionnee.")

        if professeur and classe and soumatiere:
            affecte = Cours.objects.filter(
                ecole=self.ecole,
                classe_de_cour=classe,
                matiere=soumatiere.matiere,
                enseignant=professeur,
            ).exists()
            if not affecte:
                self.add_error("professeur", "Ce professeur n'enseigne pas cette matiere dans la classe selectionnee.")

        return cleaned


class NoteEvaluationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = NoteEvaluation
        fields = ["evaluation", "eleve", "note"]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()
        if self.ecole:
            self.fields["evaluation"].queryset = Evaluation.objects.filter(ecole=self.ecole).order_by("-date_evaluation")
            self.fields["eleve"].queryset = self.fields["eleve"].queryset.filter(ecole=self.ecole).order_by("nom", "prenoms")


class MoyenneEleveForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = MoyenneEleve
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class BulletinForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Bulletin
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class FonctionAdminForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = FonctionAdmin
        fields = ["libelle_fonction", "salaire_base", "annee_scolaire", "actif"]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        if self.ecole:
            self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.order_by("-libelle")
        self._apply_bootstrap()


class PersonnelAdministratifForm(BootstrapFormMixin, forms.ModelForm):
    account_username = forms.CharField(
        max_length=150,
        required=False,
        label="Nom d'utilisateur (logiciel)",
    )
    account_password = forms.CharField(
        required=False,
        label="Mot de passe (logiciel)",
        widget=forms.PasswordInput(render_value=False),
        help_text="Renseigner uniquement si ce personnel doit se connecter au logiciel.",
    )

    class Meta:
        model = PersonnelAdministratif
        fields = [
            "matricule_personnel",
            "civilite_en_texte",
            "nom_personnel",
            "prenoms_personnel",
            "date_naissan_personnel",
            "lieu_naiss_personnel",
            "sexe_en_texte",
            "telephone_personnel1",
            "telephone_personnel2",
            "domicile_personnel",
            "fonction_admin",
            "situation_matrimo_en_texte",
            "email",
            "nom_epoux_personnel",
            "photo_personnel",
            "nom_urgence_personne",
            "prenom_urgence_personne",
            "contact1_urgence_personne",
            "contact2_urgence_personne",
            "domicile_urgence",
            "libelle_lien_parental",
            "actif",
        ]
        widgets = {
            "date_naissan_personnel": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)

        self.order_fields(
            [
                "matricule_personnel",
                "civilite_en_texte",
                "nom_personnel",
                "prenoms_personnel",
                "date_naissan_personnel",
                "lieu_naiss_personnel",
                "sexe_en_texte",
                "telephone_personnel1",
                "telephone_personnel2",
                "domicile_personnel",
                "fonction_admin",
                "situation_matrimo_en_texte",
                "email",
                "nom_epoux_personnel",
                "photo_personnel",
                "nom_urgence_personne",
                "prenom_urgence_personne",
                "contact1_urgence_personne",
                "contact2_urgence_personne",
                "domicile_urgence",
                "libelle_lien_parental",
                "actif",
                "account_username",
                "account_password",
            ]
        )

        self.fields["matricule_personnel"].label = "Matricule"
        self.fields["civilite_en_texte"].label = "Civilite"
        self.fields["nom_personnel"].label = "Nom"
        self.fields["prenoms_personnel"].label = "Prenoms"
        self.fields["date_naissan_personnel"].label = "Ne(e) le"
        self.fields["lieu_naiss_personnel"].label = "a"
        self.fields["sexe_en_texte"].label = "Sexe"
        self.fields["telephone_personnel1"].label = "Telephone 1"
        self.fields["telephone_personnel2"].label = "Telephone 2"
        self.fields["domicile_personnel"].label = "Domicile"
        self.fields["fonction_admin"].label = "Fonction admin"
        self.fields["situation_matrimo_en_texte"].label = "Situation matrimoniale"
        self.fields["email"].label = "Mail"
        self.fields["nom_epoux_personnel"].label = "Nom epoux/epouse"
        self.fields["photo_personnel"].label = "Photo"
        self.fields["nom_urgence_personne"].label = "Nom (urgence)"
        self.fields["prenom_urgence_personne"].label = "Prenoms (urgence)"
        self.fields["contact1_urgence_personne"].label = "Telephone (urgence)"
        self.fields["contact2_urgence_personne"].label = "Telephone 2 (urgence)"
        self.fields["domicile_urgence"].label = "Domicile (urgence)"
        self.fields["libelle_lien_parental"].label = "Lien de parente"
        self.fields["actif"].label = "Actif"

        if self.ecole:
            fonction_qs = FonctionAdmin.objects.filter(ecole=self.ecole)
            if self.instance and self.instance.pk and self.instance.fonction_admin_id:
                fonction_qs = fonction_qs.filter(Q(actif=True) | Q(pk=self.instance.fonction_admin_id))
            else:
                fonction_qs = fonction_qs.filter(actif=True)
            self.fields["fonction_admin"].queryset = fonction_qs.order_by("libelle_fonction")

        if self.instance and self.instance.pk and self.instance.user:
            self.fields["account_username"].initial = self.instance.user.username

        self._apply_bootstrap()

    def clean_account_username(self):
        username = (self.cleaned_data.get("account_username") or "").strip()
        if not username:
            return ""
        qs = User.objects.filter(username__iexact=username)
        if self.instance and self.instance.pk and self.instance.user_id:
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise forms.ValidationError("Ce nom d'utilisateur existe deja.")
        return username

    def clean(self):
        cleaned = super().clean()
        username = cleaned.get("account_username")
        password = cleaned.get("account_password")

        # Creation de compte: si username saisi, mot de passe obligatoire pour nouvel utilisateur
        if username and not (self.instance and self.instance.pk and self.instance.user_id) and not password:
            self.add_error("account_password", "Le mot de passe est obligatoire pour creer le compte logiciel.")
        return cleaned
