from django import forms
from classes.models import Niveau
from students.models import Eleve

from .models import Scolarite, ModalitePaiement, FraisScolarite, Paiement


class ScolariteForm(forms.ModelForm):
    class Meta:
        model = Scolarite
        fields = ["libelle", "niveau", "montant_total", "is_active"]

    def __init__(self, *args, ecole=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["niveau"].queryset = Niveau.objects.order_by("libelle")
        self.fields["libelle"].widget.attrs.update({
            "class": "form-control form-control-lg",
            "placeholder": "Ex: Scolarite college affecte",
        })
        self.fields["niveau"].widget.attrs.update({"class": "form-select form-select-lg"})
        self.fields["montant_total"].widget.attrs.update({
            "class": "form-control form-control-lg",
            "min": "0",
            "step": "100",
            "placeholder": "Ex: 120000",
        })
        self.fields["is_active"].widget.attrs.update({"class": "form-check-input"})


class ModalitePaiementForm(forms.ModelForm):
    class Meta:
        model = ModalitePaiement
        fields = ["libelle", "ordre", "montant", "date_echeance"]


class ScolariteCheckboxField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        niveau = obj.niveau.libelle if obj.niveau else "Tous niveaux"
        return f"{obj.libelle} - {niveau} - {obj.montant_total} FCFA"


class FraisScolariteForm(forms.ModelForm):
    scolarites = ScolariteCheckboxField(
        queryset=Scolarite.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        required=True,
        label="Scolarites disponibles",
    )

    class Meta:
        model = FraisScolarite
        fields = ["eleve", "actif"]

    def __init__(self, *args, ecole=None, annee=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["eleve"].widget.attrs["class"] = "form-select"
        self.fields["actif"].widget.attrs["class"] = "form-check-input"

        scolarites_qs = Scolarite.objects.none()
        if ecole:
            self.fields["eleve"].queryset = Eleve.objects.filter(ecole=ecole).order_by("nom", "prenoms")
            scolarites_qs = Scolarite.objects.filter(ecole=ecole, is_active=True).select_related("niveau", "annee_scolaire")

        if ecole and annee:
            scolarites_qs = scolarites_qs.filter(annee_scolaire=annee)

        self.fields["scolarites"].queryset = scolarites_qs.order_by("libelle")

        if self.instance and self.instance.pk and self.instance.scolarite_id:
            self.initial.setdefault("scolarites", [self.instance.scolarite_id])
        elif self.initial.get("scolarite"):
            self.initial.setdefault("scolarites", [self.initial["scolarite"]])

    def clean_scolarites(self):
        scolarites = self.cleaned_data.get("scolarites")
        if not scolarites or len(scolarites) == 0:
            raise forms.ValidationError("Veuillez cocher une seule scolarite.")
        if len(scolarites) > 1:
            raise forms.ValidationError("Veuillez cocher une seule scolarite.")
        return scolarites

    def save(self, commit=True):
        obj = super().save(commit=False)
        scolarites = self.cleaned_data.get("scolarites")
        if scolarites:
            obj.scolarite = scolarites[0]
        if commit:
            obj.save()
        return obj


class PaiementForm(forms.ModelForm):
    class Meta:
        model = Paiement
        fields = ["eleve", "montant", "mode", "libelle"]

    def __init__(self, *args, ecole=None, **kwargs):
        super().__init__(*args, **kwargs)
        if ecole:
            self.fields["eleve"].queryset = Eleve.objects.filter(ecole=ecole).order_by("nom", "prenoms")
