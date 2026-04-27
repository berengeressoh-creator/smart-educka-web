from django import forms
from django.core.exceptions import ValidationError

from enseignements.models import Enseignant, FaireCourEns
from .models import (
    AnneeScolaire,
    Classe,
    Groupe,
    Niveau,
    Periode,
    SalleDeCours,
)


class BootstrapFormMixin:
    """Apply consistent Bootstrap classes to all form fields."""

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


class ClasseForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Classe
        fields = [
            "niveau",
            "groupe",
            "salle",
            "annee_scolaire",
            "capacite_max",
            "cycle",
            "prof_principal",
            "is_active",
            "libelle",
        ]

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)
        self.fields["libelle"].required = False
        self.fields["libelle"].widget.attrs["readonly"] = True
        self.fields["libelle"].label = "Libellé (auto)"
        self._apply_bootstrap()

        if self.ecole:
            self.fields["niveau"].queryset = Niveau.objects.order_by("libelle")
            self.fields["groupe"].queryset = Groupe.objects.filter(ecole=self.ecole).order_by("libelle")
            self.fields["salle"].queryset = SalleDeCours.objects.filter(ecole=self.ecole).order_by("libelle")
            self.fields["prof_principal"].queryset = Enseignant.objects.none()
        else:
            self.fields["prof_principal"].queryset = Enseignant.objects.none()

        # Les annees scolaires sont globales (admin Django), visibles pour toutes les ecoles.
        self.fields["annee_scolaire"].queryset = AnneeScolaire.objects.order_by("-libelle")

        # En mode edition, ne proposer que les enseignants affectes a cette classe.
        if self.instance and self.instance.pk:
            prof_ids = (
                FaireCourEns.objects.filter(classe_de_cour=self.instance)
                .values_list("enseignant_id", flat=True)
                .distinct()
            )
            qs = Enseignant.objects.filter(id__in=prof_ids).order_by("nom_ens", "prenom_ens")
            self.fields["prof_principal"].queryset = qs
            self.fields["prof_principal"].help_text = "Enseignants déjà affectés à cette classe."
        else:
            self.fields["prof_principal"].help_text = "Affecte d'abord les enseignants à la classe."

    def clean(self):
        cleaned = super().clean()

        if not self.ecole:
            return cleaned

        niveau = cleaned.get("niveau")
        groupe = cleaned.get("groupe")
        salle = cleaned.get("salle")
        annee = cleaned.get("annee_scolaire")

        if not niveau:
            raise ValidationError("Veuillez sélectionner un niveau avant d'enregistrer.")

        if groupe and groupe.ecole_id != self.ecole.id:
            raise ValidationError("Le groupe choisi n'appartient pas a l'ecole active.")

        if salle and salle.ecole_id != self.ecole.id:
            raise ValidationError("La salle choisie n'appartient pas a l'ecole active.")

        if niveau:
            grp = cleaned.get("groupe")
            cleaned["libelle"] = f"{niveau.libelle}{' ' + grp.libelle if grp else ''}".strip()

        return cleaned


class AnneeScolaireForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = AnneeScolaire
        fields = ["libelle"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class NiveauForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Niveau
        fields = ["libelle"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class GroupeForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Groupe
        fields = ["libelle"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class SalleDeCoursForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = SalleDeCours
        fields = ["libelle", "capacite", "type_salle"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["libelle"].label = "Libelle salle"
        self.fields["capacite"].label = "Nombre de place"
        self.fields["type_salle"].label = "Type salle"
        self._apply_bootstrap()


class PeriodeForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Periode
        fields = ["libelle", "ordre"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["libelle"].label = "Libelle periode"
        self.fields["ordre"].label = "Ordre"
        self._apply_bootstrap()
