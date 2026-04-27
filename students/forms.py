from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
import unicodedata

from classes.models import Classe, Niveau
from .models import Eleve, LienParental, ListeNoire, Localite, Nationalite, Origine


class BaseReferentielForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"
            field.widget.attrs.setdefault("placeholder", "Libelle")


class EleveForm(forms.ModelForm):
    parent_login_identifier = forms.CharField(
        required=False,
        disabled=True,
        label="Code de connexion parent",
        help_text="Genere automatiquement et utilise pour l'acces parent d'eleve.",
    )
    parent_password_status = forms.CharField(
        required=False,
        disabled=True,
        label="Etat du mot de passe parent",
    )

    class Meta:
        model = Eleve
        exclude = [
            "ecole",
            "date_creation",
            "date_modification",
            "identifiant_unique_eleve",
            "mot_de_passe_parent",
            "parent_user",
        ]
        widgets = {
            "date_naissance": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        self.ecole = kwargs.pop("ecole", None)
        super().__init__(*args, **kwargs)

        if self.ecole and "classe" in self.fields:
            self.fields["classe"].queryset = Classe.objects.filter(ecole=self.ecole, is_active=True).order_by("libelle")

        self._setup_dynamic_choices()

        for name, field in self.fields.items():
            widget = field.widget
            css_class = widget.attrs.get("class", "")

            if isinstance(widget, forms.Select):
                widget.attrs["class"] = f"{css_class} form-select".strip()
            elif isinstance(widget, forms.ClearableFileInput):
                widget.attrs["class"] = f"{css_class} form-control".strip()
            else:
                widget.attrs["class"] = f"{css_class} form-control".strip()

            field.widget.attrs.setdefault("placeholder", field.label or name.replace("_", " ").title())

        if "photo" in self.fields:
            self.fields["photo"].help_text = "Format recommande: JPG/PNG, fond clair, taille inferieure a 2 Mo."

        if "montant_scolarite" in self.fields:
            self.fields["montant_scolarite"].required = False
            self.fields["montant_scolarite"].initial = getattr(self.instance, "montant_scolarite", 0) or 0
            self.fields["montant_scolarite"].widget.attrs["min"] = "0"
            self.fields["montant_scolarite"].widget.attrs["step"] = "100"
            self.fields["montant_scolarite"].widget.attrs["placeholder"] = "Ex: 250000"

        identifier = ""
        if self.instance and self.instance.pk:
            identifier = self.instance.identifiant_unique_eleve or ""
        self.fields["parent_login_identifier"].initial = identifier or "Genere apres enregistrement"
        self.fields["parent_password_status"].initial = (
            "Mot de passe initialise"
            if getattr(self.instance, "mot_de_passe_parent", "")
            else "Mot de passe a definir lors de la premiere connexion"
        )

        # Champs obligatoires metier
        for fname in ["matricule", "nom", "prenoms", "sexe", "statut", "niveau", "classe", "telephone_representant"]:
            if fname in self.fields:
                self.fields[fname].required = True

    def _set_text_field_as_select(self, field_name, values):
        if field_name not in self.fields:
            return

        field = self.fields[field_name]
        values = [v for v in values if v]
        choices = [("", "---------")] + [(v, v) for v in values]

        current_value = ""
        if self.instance and self.instance.pk:
            current_value = getattr(self.instance, field_name, "") or ""
            if current_value and current_value not in values:
                choices.append((current_value, f"{current_value} (actuel)"))

        field.widget = forms.Select(choices=choices)
        field.choices = choices
        if current_value:
            field.initial = current_value

    def _setup_dynamic_choices(self):
        if self.ecole:
            niveaux = list(
                Niveau.objects.order_by("libelle").values_list("libelle", flat=True)
            )
            localites = list(
                Localite.objects.filter(ecole=self.ecole).order_by("libelle").values_list("libelle", flat=True)
            )
            origines = list(
                Origine.objects.filter(ecole=self.ecole).order_by("libelle").values_list("libelle", flat=True)
            )
        else:
            niveaux = []
            localites = []
            origines = []

        nationalites = list(Nationalite.objects.order_by("libelle").values_list("libelle", flat=True))
        liens_parentaux = list(LienParental.objects.order_by("libelle").values_list("libelle", flat=True))

        self._set_text_field_as_select("niveau", niveaux)
        self._set_text_field_as_select("localite", localites)
        self._set_text_field_as_select("origine_pere", origines)
        self._set_text_field_as_select("origine_mere", origines)
        self._set_text_field_as_select("nationalite", nationalites)
        self._set_text_field_as_select("lien_parental_responsable", liens_parentaux)
        self._set_text_field_as_select("lien_parental_representant", liens_parentaux)

    def clean_classe(self):
        classe = self.cleaned_data.get("classe")
        if classe and self.ecole and classe.ecole_id != self.ecole.id:
            raise ValidationError("Cette classe n'appartient pas a l'ecole active.")
        return classe

    def clean_matricule(self):
        matricule = (self.cleaned_data.get("matricule") or "").strip()
        if not matricule:
            raise ValidationError("Veuillez renseigner le matricule SVP !")
        if ListeNoire.objects.filter(matricule=matricule, actif=True).exists():
            raise ValidationError("Impossible de poursuivre ce traitement car cet élève est présent dans la liste noire.")
        return matricule

    @staticmethod
    def _prefix3(value: str) -> str:
        if not value:
            return ""
        norm = unicodedata.normalize("NFKD", value)
        compact = "".join(ch for ch in norm.lower() if ch.isalnum())
        return compact[:3]

    def clean(self):
        cleaned = super().clean()
        nom = (cleaned.get("nom") or "").strip()
        prenoms = (cleaned.get("prenoms") or "").strip()
        statut = (cleaned.get("statut") or "").strip()
        sexe = (cleaned.get("sexe") or "").strip()
        niveau = (cleaned.get("niveau") or "").strip()
        classe = cleaned.get("classe")
        contact_repr = (cleaned.get("telephone_representant") or "").strip()
        montant_scolarite = cleaned.get("montant_scolarite")

        if montant_scolarite in (None, ""):
            cleaned["montant_scolarite"] = Decimal("0")

        if not nom:
            raise ValidationError("Vous devez renseigner le nom.")
        if not prenoms:
            raise ValidationError("Vous devez renseigner les Prénoms.")
        if not statut:
            raise ValidationError("Veuillez définir le statut.")
        if not sexe:
            raise ValidationError("Veuillez renseigner le sexe SVP !")
        if not niveau:
            raise ValidationError("Veuillez renseigner le niveau SVP !")
        if not contact_repr:
            raise ValidationError("Veuillez renseigner le contact du représentant légal.")

        if niveau and classe:
            p_niveau = self._prefix3(niveau)[:1]
            p_classe = self._prefix3(classe.libelle)[:1]
            if p_niveau and p_classe and p_niveau != p_classe:
                raise ValidationError(
                    "Le Niveau et la Classe ne correspondent pas."
                )

        return cleaned


class OrigineForm(BaseReferentielForm):
    class Meta:
        model = Origine
        fields = ["libelle"]


class LocaliteForm(BaseReferentielForm):
    class Meta:
        model = Localite
        fields = ["libelle"]


class NationaliteForm(BaseReferentielForm):
    class Meta:
        model = Nationalite
        fields = ["libelle"]


class LienParentalForm(BaseReferentielForm):
    class Meta:
        model = LienParental
        fields = ["libelle"]
