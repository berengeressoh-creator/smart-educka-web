import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.contrib.auth.models import User
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from classes.models import AnneeScolaire, Classe, Groupe, Niveau, Periode, SalleDeCours
from ecoles.models import Ecole, FonctionAdmin
from students.models import Eleve


def normalize_referential_label(value: str) -> str:
    text = (value or "").replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_curriculum_label(value: str) -> str:
    text = normalize_referential_label(value).lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text


def matiere_allowed_for_niveau(matiere, niveau) -> bool:
    if not matiere or not niveau:
        return True

    matiere_label = normalize_curriculum_label(getattr(matiere, "libelle_matiere", str(matiere)))
    niveau_label = normalize_curriculum_label(getattr(niveau, "libelle", str(niveau)))

    if matiere_label == "philosophie":
        return niveau_label.startswith(("1ere", "1re", "tle", "terminale"))

    if matiere_label in {"espagnol", "allemand"}:
        if niveau_label.startswith(("6", "5")):
            return False
        if niveau_label.startswith(("1ere c", "1re c", "1ere d", "1re d", "tle c", "tle d", "terminale c", "terminale d")):
            return False
        return niveau_label.startswith(("4", "3", "2nde", "2nd", "seconde", "1ere a", "1re a", "tle a", "terminale a"))

    return True


class RegroupementMatiere(models.Model):
    libelle_regroupement = models.CharField(max_length=120, unique=True)

    class Meta:
        ordering = ["libelle_regroupement"]
        verbose_name = "Regroupement matiere"
        verbose_name_plural = "Regroupements matieres"

    def __str__(self) -> str:
        return self.libelle_regroupement


class Matiere(models.Model):
    libelle_matiere = models.CharField(max_length=120)
    libelle_regroupement = models.CharField(max_length=120, blank=True)
    regroupement = models.ForeignKey(
        RegroupementMatiere,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="matieres",
    )

    class Meta:
        ordering = ["libelle_matiere"]
        constraints = [
            models.UniqueConstraint(Lower("libelle_matiere"), name="uniq_matiere_libelle_ci")
        ]

    def __str__(self) -> str:
        return self.libelle_matiere

    def clean(self):
        self.libelle_matiere = normalize_referential_label(self.libelle_matiere)
        self.libelle_regroupement = normalize_referential_label(self.libelle_regroupement)
        if self.regroupement_id:
            self.libelle_regroupement = self.regroupement.libelle_regroupement

        if not self.libelle_matiere:
            raise ValidationError({"libelle_matiere": "Le libelle de la matiere est obligatoire."})

        duplicate_qs = Matiere.objects.exclude(pk=self.pk).filter(libelle_matiere__iexact=self.libelle_matiere)
        if duplicate_qs.exists():
            raise ValidationError({"libelle_matiere": "Cette matiere existe deja et est commune a toutes les ecoles."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class SouMatiere(models.Model):
    libelle_soumatiere = models.CharField(max_length=120)
    matiere = models.ForeignKey(Matiere, on_delete=models.CASCADE, related_name="soumatiques")

    class Meta:
        ordering = ["libelle_soumatiere"]
        constraints = [
            models.UniqueConstraint(fields=["matiere", "libelle_soumatiere"], name="uniq_soumatiere_par_matiere")
        ]

    def __str__(self) -> str:
        return self.libelle_soumatiere

    def clean(self):
        self.libelle_soumatiere = normalize_referential_label(self.libelle_soumatiere)
        if not self.libelle_soumatiere:
            raise ValidationError({"libelle_soumatiere": "Le libelle de la soumatiere est obligatoire."})

        if self.matiere_id:
            duplicate_qs = SouMatiere.objects.exclude(pk=self.pk).filter(
                matiere_id=self.matiere_id,
                libelle_soumatiere__iexact=self.libelle_soumatiere,
            )
            if duplicate_qs.exists():
                raise ValidationError({"libelle_soumatiere": "Cette soumatiere existe deja pour cette matiere."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class Enseignant(models.Model):
    matricule_ens = models.CharField(max_length=50, unique=True)
    civilite_ens = models.CharField(max_length=20, blank=True)
    civilite_en_texte = models.CharField(max_length=60, blank=True)
    nom_ens = models.CharField(max_length=100)
    prenom_ens = models.CharField(max_length=100, blank=True)
    date_naiss_ens = models.DateField(null=True, blank=True)
    lieu_naiss_ens = models.CharField(max_length=120, blank=True)
    contact_ens = models.CharField(max_length=30, blank=True)
    contact_ens2 = models.CharField(max_length=30, blank=True)
    libelle_matiere = models.CharField(max_length=120, blank=True)
    type_prof_en_combo = models.CharField(max_length=80, blank=True)
    type_prof_en_texte = models.CharField(max_length=80, blank=True)
    sexe_ens = models.CharField(max_length=20, blank=True)
    libelle_sexe_ens = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    situation_matri = models.CharField(max_length=60, blank=True)
    domicile_prof = models.CharField(max_length=255, blank=True)
    photo_ens = models.ImageField(upload_to="enseignants/photos/", null=True, blank=True)
    nom_urgence = models.CharField(max_length=100, blank=True)
    prenom_urgence = models.CharField(max_length=100, blank=True)
    contact_urgence1 = models.CharField(max_length=30, blank=True)
    contact_urgence2 = models.CharField(max_length=30, blank=True)
    nom_et_prenom_prof = models.CharField(max_length=220, blank=True)
    volume_horaire = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    salaire_fixe = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    domicile_urgence = models.CharField(max_length=255, blank=True)
    libelle_lien_parental = models.CharField(max_length=80, blank=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="enseignants")
    matiere = models.ForeignKey(Matiere, on_delete=models.SET_NULL, null=True, blank=True, related_name="enseignants")
    autre_matiere_1 = models.ForeignKey(
        Matiere,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enseignants_autre_matiere_1",
    )
    autre_matiere_2 = models.ForeignKey(
        Matiere,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enseignants_autre_matiere_2",
    )
    identifiant_unique_professeur = models.CharField(max_length=80, unique=True, null=True, blank=True)
    mot_de_passe_professeur = models.CharField(max_length=128, blank=True, default="")
    compte_utilisateur = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enseignant_profile",
    )
    synchronisation = models.BooleanField(default=False)
    libelle_classe = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["nom_ens", "prenom_ens"]
        constraints = [
            models.UniqueConstraint(fields=["ecole", "matricule_ens"], name="uniq_matricule_ens_par_ecole")
        ]

    def __str__(self) -> str:
        return f"{self.nom_ens} {self.prenom_ens}".strip()

    def matieres_enseignables(self):
        matieres = []
        seen = set()
        for matiere in (self.matiere, self.autre_matiere_1, self.autre_matiere_2):
            if matiere and matiere.id not in seen:
                seen.add(matiere.id)
                matieres.append(matiere)
        return matieres

    def matieres_enseignables_label(self) -> str:
        labels = [matiere.libelle_matiere for matiere in self.matieres_enseignables()]
        return ", ".join(labels) or (self.libelle_matiere or "-")

    def clean(self):
        matiere_ids = [
            matiere_id
            for matiere_id in (self.matiere_id, self.autre_matiere_1_id, self.autre_matiere_2_id)
            if matiere_id
        ]
        if len(matiere_ids) != len(set(matiere_ids)):
            raise ValidationError("Un professeur ne peut pas avoir deux fois la meme matiere.")

    def build_identifiant_unique_professeur(self) -> str:
        school_code = normalize_curriculum_label(getattr(self.ecole, "code_unique", ""))[:10].upper()
        school_code = school_code or f"ECOLE{self.ecole_id or 0}"
        return f"PROF-{school_code}-{self.pk:05d}"

    def save(self, *args, **kwargs):
        self.nom_et_prenom_prof = f"{self.nom_ens} {self.prenom_ens}".strip()
        super().save(*args, **kwargs)
        if not self.identifiant_unique_professeur and self.pk and self.ecole_id:
            identifiant = self.build_identifiant_unique_professeur()
            type(self).objects.filter(pk=self.pk).update(identifiant_unique_professeur=identifiant)
            self.identifiant_unique_professeur = identifiant


class PersonnelAdministratif(models.Model):
    CIVILITE_CHOICES = (
        ("", "---------"),
        ("M.", "M."),
        ("Mme", "Mme"),
        ("Mlle", "Mlle"),
    )
    SEXE_CHOICES = (
        ("", "---------"),
        ("Masculin", "Masculin"),
        ("Feminin", "Feminin"),
    )
    SITUATION_MATRI_CHOICES = (
        ("", "---------"),
        ("Marie(e)", "Marie(e)"),
        ("Celibataire", "Celibataire"),
        ("En concubinage", "En concubinage"),
        ("Divorce(e)", "Divorce(e)"),
        ("Veuf(ve)", "Veuf(ve)"),
    )

    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="personnels_admin")
    user = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="personnel_admin_profile",
    )
    fonction_admin = models.ForeignKey(
        FonctionAdmin,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="personnels_admin",
    )

    civilite_en_texte = models.CharField(max_length=20, choices=CIVILITE_CHOICES, blank=True)
    matricule_personnel = models.CharField(max_length=50)
    nom_personnel = models.CharField(max_length=120)
    prenoms_personnel = models.CharField(max_length=120, blank=True)
    date_naissan_personnel = models.DateField(null=True, blank=True)
    lieu_naiss_personnel = models.CharField(max_length=120, blank=True)
    telephone_personnel1 = models.CharField(max_length=30, blank=True)
    telephone_personnel2 = models.CharField(max_length=30, blank=True)
    sexe_en_texte = models.CharField(max_length=20, choices=SEXE_CHOICES, blank=True)
    email = models.EmailField(blank=True)
    situation_matrimo_en_texte = models.CharField(max_length=40, choices=SITUATION_MATRI_CHOICES, blank=True)
    nom_epoux_personnel = models.CharField(max_length=120, blank=True)
    photo_personnel = models.ImageField(upload_to="personnel_admin/photos/", null=True, blank=True)
    nom_et_prenoms_personnel = models.CharField(max_length=260, blank=True)
    domicile_personnel = models.CharField(max_length=255, blank=True)

    nom_urgence_personne = models.CharField(max_length=120, blank=True)
    prenom_urgence_personne = models.CharField(max_length=120, blank=True)
    contact1_urgence_personne = models.CharField(max_length=30, blank=True)
    contact2_urgence_personne = models.CharField(max_length=30, blank=True)
    domicile_urgence = models.CharField(max_length=255, blank=True)
    libelle_lien_parental = models.CharField(max_length=80, blank=True)

    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom_personnel", "prenoms_personnel"]
        constraints = [
            models.UniqueConstraint(fields=["ecole", "matricule_personnel"], name="uniq_matricule_personnel_admin_ecole")
        ]

    def __str__(self) -> str:
        return f"{self.matricule_personnel} - {self.nom_personnel} {self.prenoms_personnel}".strip()

    def save(self, *args, **kwargs):
        self.nom_et_prenoms_personnel = f"{self.nom_personnel} {self.prenoms_personnel}".strip()
        super().save(*args, **kwargs)


class SalairePersonnelAdministratif(models.Model):
    STATUT_CHOICES = (
        ("BROUILLON", "En attente"),
        ("VALIDE", "Valide"),
        ("PAYE", "Paye"),
    )

    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="salaires_personnels_admin")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="salaires_personnels_admin",
    )
    personnel = models.ForeignKey(
        PersonnelAdministratif,
        on_delete=models.CASCADE,
        related_name="salaires",
    )
    mois_salaire = models.CharField(max_length=7)
    nom_complet = models.CharField(max_length=260, blank=True)
    fonction = models.CharField(max_length=120, blank=True)
    salaire_base = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    avs = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cotisation_exceptionnelle = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    montant_net = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default="BROUILLON")
    date_calcul = models.DateTimeField(auto_now=True)
    date_paiement = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-mois_salaire", "personnel__nom_personnel", "personnel__prenoms_personnel"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "personnel", "mois_salaire"],
                name="uniq_salaire_personnel_admin_mois",
            )
        ]

    def __str__(self) -> str:
        return f"{self.personnel} - {self.mois_salaire}"

    def recalculer(self, save=False):
        self.nom_complet = self.personnel.nom_et_prenoms_personnel or str(self.personnel)
        self.fonction = self.personnel.fonction_admin.libelle_fonction if self.personnel.fonction_admin_id else "-"
        self.salaire_base = self.personnel.fonction_admin.salaire_base if self.personnel.fonction_admin_id else Decimal("0")
        self.montant_net = (
            (self.salaire_base or Decimal("0"))
            - (self.avs or Decimal("0"))
            - (self.cotisation_exceptionnelle or Decimal("0"))
        )
        if save:
            self.save()
        return self

    def save(self, *args, **kwargs):
        self.nom_complet = self.personnel.nom_et_prenoms_personnel or str(self.personnel)
        if not self.fonction:
            self.fonction = self.personnel.fonction_admin.libelle_fonction if self.personnel.fonction_admin_id else "-"
        super().save(*args, **kwargs)


class Jour(models.Model):
    jour = models.CharField(max_length=20, unique=True)
    ordre_jour = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["ordre_jour", "jour"]

    def __str__(self) -> str:
        return self.jour


class PlageHoraire(models.Model):
    heure_debut = models.TimeField()
    heure_fin = models.TimeField()
    plage_horaire = models.CharField(max_length=80, blank=True)
    creneau = models.CharField(max_length=80, blank=True)
    ordre_creneau = models.PositiveIntegerField(default=0)
    actif = models.BooleanField(default=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="plages_horaires")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="plages_horaires",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["ordre_creneau", "heure_debut"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "heure_debut", "heure_fin"],
                name="uniq_plage_horaire_ecole_annee",
            )
        ]

    def __str__(self) -> str:
        if self.plage_horaire:
            return self.plage_horaire
        return f"{self.heure_debut.strftime('%H:%M')} - {self.heure_fin.strftime('%H:%M')}"

    def save(self, *args, **kwargs):
        self.plage_horaire = f"{self.heure_debut.strftime('%H:%M')} - {self.heure_fin.strftime('%H:%M')}"
        super().save(*args, **kwargs)


class Cours(models.Model):
    libelle_cour = models.CharField(max_length=120)
    enseignant = models.ForeignKey(
        Enseignant,
        on_delete=models.PROTECT,
        related_name="cours",
        null=True,
        blank=True,
    )
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.PROTECT, related_name="cours_programmes")
    plage_horaire = models.ForeignKey(PlageHoraire, on_delete=models.PROTECT, related_name="cours_programmes")
    jour = models.ForeignKey(Jour, on_delete=models.PROTECT, related_name="cours_programmes")
    libelle_annee_scolaire = models.CharField(max_length=20, blank=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="cours_programmes")
    salle_de_cour = models.ForeignKey(
        SalleDeCours,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cours_programmes",
    )
    matiere = models.ForeignKey(
        Matiere,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cours_programmes",
    )
    genere_automatiquement = models.BooleanField(default=False)
    valide_manuellement = models.BooleanField(default=False)
    date_generation = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    synchronisation = models.BooleanField(default=False)

    class Meta:
        ordering = ["libelle_cour"]
        constraints = [
            models.UniqueConstraint(
                fields=["classe_de_cour", "jour", "plage_horaire"],
                name="uniq_cours_classe_jour_plage",
            )
        ]

    def __str__(self) -> str:
        return self.libelle_cour

    def clean(self):
        if self.matiere_id and self.classe_de_cour_id and not matiere_allowed_for_niveau(self.matiere, self.classe_de_cour.niveau):
            raise ValidationError({"matiere": "Cette matiere n'est pas autorisee pour le niveau de la classe selectionnee."})

        conflict_filters = {
            "ecole": self.ecole,
            "jour_id": self.jour_id,
            "plage_horaire_id": self.plage_horaire_id,
        }
        if self.pk:
            base_qs = Cours.objects.exclude(pk=self.pk)
        else:
            base_qs = Cours.objects.all()

        if self.classe_de_cour_id and getattr(self.classe_de_cour, "annee_scolaire_id", None):
            conflict_filters["classe_de_cour__annee_scolaire_id"] = self.classe_de_cour.annee_scolaire_id

        if self.enseignant_id and self.jour_id and self.plage_horaire_id and self.ecole_id:
            teacher_conflict = (
                base_qs.filter(**conflict_filters, enseignant_id=self.enseignant_id)
                .select_related("classe_de_cour")
                .first()
            )
            if teacher_conflict:
                raise ValidationError(
                    {
                        "enseignant": (
                            f"Ce professeur a deja cours en {teacher_conflict.classe_de_cour.libelle} "
                            "sur ce jour et cette plage horaire."
                        )
                    }
                )

        if self.salle_de_cour_id and self.jour_id and self.plage_horaire_id and self.ecole_id:
            room_conflict = (
                base_qs.filter(**conflict_filters, salle_de_cour_id=self.salle_de_cour_id)
                .select_related("classe_de_cour")
                .first()
            )
            if room_conflict:
                raise ValidationError(
                    {
                        "salle_de_cour": (
                            f"Cette salle est deja utilisee par la classe {room_conflict.classe_de_cour.libelle} "
                            "sur ce jour et cette plage horaire."
                        )
                    }
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class ClasseDeCourSoumatiere(models.Model):
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="soumatiere_links")
    soumatiere = models.ForeignKey(SouMatiere, on_delete=models.CASCADE, related_name="classe_links")
    libelle_soumatiere = models.CharField(max_length=120, blank=True)
    coef_matiere = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    niveau = models.ForeignKey(Niveau, on_delete=models.SET_NULL, null=True, blank=True, related_name="soumatiere_links")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["classe_de_cour", "soumatiere"], name="uniq_classe_soumatiere")
        ]

    def __str__(self) -> str:
        return f"{self.classe_de_cour} - {self.soumatiere}"

    def save(self, *args, **kwargs):
        if not self.libelle_soumatiere:
            self.libelle_soumatiere = self.soumatiere.libelle_soumatiere
        super().save(*args, **kwargs)


class FaireCourEns(models.Model):
    annee_scolaire = models.CharField(max_length=20)
    libelle_classe = models.CharField(max_length=120, blank=True)
    enseignant = models.ForeignKey(Enseignant, on_delete=models.CASCADE, related_name="faire_cours")
    matricule_ens = models.CharField(max_length=50, blank=True)
    contact_ens = models.CharField(max_length=30, blank=True)
    libelle_salle_cour = models.CharField(max_length=120, blank=True)
    libelle_niveau = models.CharField(max_length=120, blank=True)
    groupe = models.ForeignKey(Groupe, on_delete=models.SET_NULL, null=True, blank=True, related_name="faire_cours")
    nom_et_prenom_ens = models.CharField(max_length=220, blank=True)
    classe_et_annee_scolaire = models.CharField(max_length=160, blank=True)
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.SET_NULL, null=True, blank=True, related_name="faire_cours")
    matiere = models.ForeignKey(Matiere, on_delete=models.SET_NULL, null=True, blank=True, related_name="faire_cours")
    libelle_periode = models.CharField(max_length=80, blank=True)
    coef_matiere = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    nombre_heures_par_semaine = models.PositiveIntegerField(default=1)
    actif = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Faire cour enseignant"
        verbose_name_plural = "Faire cours enseignant"
        constraints = [
            models.UniqueConstraint(
                fields=["classe_de_cour", "matiere"],
                condition=models.Q(classe_de_cour__isnull=False, matiere__isnull=False),
                name="uniq_faire_cours_classe_matiere",
            )
        ]

    def __str__(self) -> str:
        return f"{self.enseignant} - {self.annee_scolaire}"

    def clean(self):
        if self.enseignant_id and not self.enseignant.matiere_id:
            raise ValidationError({"enseignant": "L'enseignant selectionne n'a pas de matiere principale."})

        if self.enseignant_id:
            self.matiere = self.enseignant.matiere

        if self.classe_de_cour_id and self.matiere_id:
            if not matiere_allowed_for_niveau(self.matiere, self.classe_de_cour.niveau):
                raise ValidationError({"enseignant": "Cette matiere n'est pas autorisee pour le niveau de la classe selectionnee."})

            duplicate_qs = FaireCourEns.objects.exclude(pk=self.pk).filter(
                classe_de_cour_id=self.classe_de_cour_id,
                matiere_id=self.matiere_id,
            )
            if duplicate_qs.exists():
                raise ValidationError({"enseignant": "Cette classe a deja un professeur pour cette matiere."})

    def save(self, *args, **kwargs):
        self.matricule_ens = self.enseignant.matricule_ens
        self.contact_ens = self.enseignant.contact_ens
        self.nom_et_prenom_ens = str(self.enseignant)
        self.matiere = self.enseignant.matiere
        if self.classe_de_cour:
            self.libelle_classe = self.classe_de_cour.libelle
            self.classe_et_annee_scolaire = f"{self.classe_de_cour.libelle} - {self.annee_scolaire}"
        self.full_clean()
        super().save(*args, **kwargs)


class HoraireOfficielNiveau(models.Model):
    TYPE_VOLUME_CHOICES = (
        ("global", "Global"),
        ("cours", "Cours"),
        ("tp", "TP"),
        ("pratique", "Pratique"),
        ("mixte", "Cours / TP"),
    )

    ecole = models.ForeignKey(
        Ecole,
        on_delete=models.CASCADE,
        related_name="horaires_officiels_niveau",
        null=True,
        blank=True,
    )
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="horaires_officiels_niveau",
    )
    niveau = models.ForeignKey(Niveau, on_delete=models.PROTECT, related_name="horaires_officiels")
    serie = models.CharField(max_length=20, blank=True, default="")
    matiere = models.ForeignKey(Matiere, on_delete=models.PROTECT, related_name="horaires_officiels_niveau")
    nombre_heures_semaine = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    volume_reference = models.CharField(max_length=80, blank=True)
    charge_professeur = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    type_volume = models.CharField(max_length=20, choices=TYPE_VOLUME_CHOICES, default="global", blank=True)
    actif = models.BooleanField(default=True)
    source_reference = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["annee_scolaire__libelle", "niveau__libelle", "serie", "matiere__libelle_matiere"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "niveau", "serie", "matiere"],
                name="uniq_horaire_officiel_niveau",
            )
        ]

    def __str__(self) -> str:
        scope = self.ecole.nom_ecole if self.ecole_id else "National"
        suffix = f" {self.serie}".strip() if self.serie else ""
        return f"{scope} - {self.niveau}{suffix} - {self.matiere}: {self.nombre_heures_semaine}h"

    @property
    def scope_label(self) -> str:
        return self.ecole.nom_ecole if self.ecole_id else "National"

    def clean(self):
        self.serie = normalize_referential_label(self.serie)
        self.volume_reference = normalize_referential_label(self.volume_reference)
        self.source_reference = normalize_referential_label(self.source_reference)

        if self.matiere_id and self.niveau_id and not matiere_allowed_for_niveau(self.matiere, self.niveau):
            raise ValidationError({"matiere": "Cette matiere n'est pas autorisee pour ce niveau."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class ConfigurationPedagogiqueMatiere(models.Model):
    DUREE_SEANCE_CHOICES = (
        (1, "1 heure"),
        (2, "2 heures"),
    )

    ecole = models.ForeignKey(
        Ecole,
        on_delete=models.CASCADE,
        related_name="configurations_pedagogiques_matieres",
        null=True,
        blank=True,
    )
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="configurations_pedagogiques_matieres",
    )
    niveau = models.ForeignKey(
        Niveau,
        on_delete=models.PROTECT,
        related_name="configurations_pedagogiques_matieres",
    )
    serie = models.CharField(max_length=20, blank=True, default="")
    matiere = models.ForeignKey(
        Matiere,
        on_delete=models.PROTECT,
        related_name="configurations_pedagogiques",
    )
    duree_seance_preferee = models.PositiveSmallIntegerField(choices=DUREE_SEANCE_CHOICES, default=1)
    bloc_consecutif_obligatoire = models.BooleanField(default=False)
    decoupage_autorise = models.BooleanField(default=True)
    actif = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["annee_scolaire__libelle", "niveau__libelle", "serie", "matiere__libelle_matiere"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "niveau", "serie", "matiere"],
                name="uniq_config_pedagogique_matiere",
            )
        ]

    def __str__(self) -> str:
        scope = self.ecole.nom_ecole if self.ecole_id else "Global"
        serie_suffix = f" {self.serie}".strip() if self.serie else ""
        return f"{scope} - {self.niveau}{serie_suffix} - {self.matiere}"

    @property
    def scope_label(self) -> str:
        return self.ecole.nom_ecole if self.ecole_id else "Global"

    def clean(self):
        self.serie = normalize_referential_label(self.serie)
        if self.matiere_id and self.niveau_id and not matiere_allowed_for_niveau(self.matiere, self.niveau):
            raise ValidationError({"matiere": "Cette matiere n'est pas autorisee pour ce niveau."})
        if self.duree_seance_preferee == 1 and self.bloc_consecutif_obligatoire:
            raise ValidationError({"bloc_consecutif_obligatoire": "Un bloc consecutif obligatoire n'est valable que pour une duree preferee de 2h."})
        if self.duree_seance_preferee == 1:
            self.decoupage_autorise = True

        duplicate_qs = ConfigurationPedagogiqueMatiere.objects.exclude(pk=self.pk).filter(
            annee_scolaire=self.annee_scolaire,
            niveau=self.niveau,
            serie=self.serie,
            matiere=self.matiere,
        )
        if self.ecole_id:
            duplicate_qs = duplicate_qs.filter(ecole=self.ecole)
        else:
            duplicate_qs = duplicate_qs.filter(ecole__isnull=True)
        if duplicate_qs.exists():
            raise ValidationError(
                "Une configuration pedagogique existe deja pour cette annee, ce niveau, cette serie et cette matiere."
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class BesoinHoraireNiveau(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="besoins_horaires_niveau")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="besoins_horaires_niveau",
    )
    niveau = models.ForeignKey(Niveau, on_delete=models.PROTECT, related_name="besoins_horaires")
    matiere = models.ForeignKey(Matiere, on_delete=models.PROTECT, related_name="besoins_horaires_niveau")
    nombre_heures = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["niveau__libelle", "matiere__libelle_matiere"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "niveau", "matiere"],
                name="uniq_besoin_horaire_niveau",
            )
        ]

    def __str__(self) -> str:
        return f"{self.niveau} - {self.matiere}: {self.nombre_heures}h"

    def clean(self):
        if self.matiere_id and self.niveau_id and not matiere_allowed_for_niveau(self.matiere, self.niveau):
            raise ValidationError({"matiere": "Cette matiere n'est pas autorisee pour ce niveau."})


class BesoinHoraireClasse(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="besoins_horaires_classe")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="besoins_horaires_classe",
    )
    classe = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="besoins_horaires")
    matiere = models.ForeignKey(Matiere, on_delete=models.PROTECT, related_name="besoins_horaires_classe")
    nombre_heures = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["classe__libelle", "matiere__libelle_matiere"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "classe", "matiere"],
                name="uniq_besoin_horaire_classe",
            )
        ]

    def __str__(self) -> str:
        return f"{self.classe} - {self.matiere}: {self.nombre_heures}h"

    def clean(self):
        if self.classe_id and self.annee_scolaire_id and self.classe.annee_scolaire_id != self.annee_scolaire_id:
            raise ValidationError({"classe": "La classe doit appartenir a l'annee scolaire selectionnee."})
        if self.matiere_id and self.classe_id and not matiere_allowed_for_niveau(self.matiere, self.classe.niveau):
            raise ValidationError({"matiere": "Cette matiere n'est pas autorisee pour le niveau de cette classe."})


class AffectationNiveauEnseignant(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="affectations_niveaux_enseignants")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="affectations_niveaux_enseignants",
    )
    professeur = models.ForeignKey(
        Enseignant,
        on_delete=models.CASCADE,
        related_name="affectations_niveaux",
    )
    niveau = models.ForeignKey(Niveau, on_delete=models.CASCADE, related_name="affectations_enseignants")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["professeur__nom_ens", "niveau__libelle"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "professeur", "niveau"],
                name="uniq_affectation_niveau_enseignant",
            )
        ]

    def __str__(self) -> str:
        return f"{self.professeur} - {self.niveau}"

    def clean(self):
        if self.ecole_id and self.professeur_id and self.professeur.ecole_id != self.ecole_id:
            raise ValidationError({"professeur": "Ce professeur n'appartient pas a l'ecole selectionnee."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class DisponibiliteProfesseur(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="disponibilites_professeurs")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="disponibilites_professeurs",
    )
    professeur = models.ForeignKey(
        Enseignant,
        on_delete=models.CASCADE,
        related_name="disponibilites_timetable",
    )
    jour = models.ForeignKey(
        Jour,
        on_delete=models.CASCADE,
        related_name="disponibilites_professeurs",
    )
    plage_horaire = models.ForeignKey(
        PlageHoraire,
        on_delete=models.CASCADE,
        related_name="disponibilites_professeurs",
    )
    disponible = models.BooleanField(default=True)

    class Meta:
        ordering = ["professeur__nom_ens", "jour__ordre_jour", "plage_horaire__ordre_creneau", "plage_horaire__heure_debut"]
        constraints = [
            models.UniqueConstraint(
                fields=["annee_scolaire", "professeur", "jour", "plage_horaire"],
                name="uniq_disponibilite_prof_jour_plage_annee",
            )
        ]

    def __str__(self) -> str:
        state = "Disponible" if self.disponible else "Indisponible"
        return f"{self.professeur} - {self.jour} - {self.plage_horaire} ({state})"


class GenerationEmploiDuTempsLog(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="generation_edt_logs")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="generation_edt_logs",
    )
    date_generation = models.DateTimeField(default=timezone.now)
    total_cours_a_placer = models.PositiveIntegerField(default=0)
    total_cours_places = models.PositiveIntegerField(default=0)
    total_cours_non_places = models.PositiveIntegerField(default=0)
    details_json = models.JSONField(default=dict, blank=True)
    cree_par = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="generation_edt_logs",
    )
    simulation = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date_generation"]

    def __str__(self) -> str:
        return f"Generation EDT {self.ecole} - {self.annee_scolaire} - {self.date_generation:%d/%m/%Y %H:%M}"


class CoursNonPlace(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="cours_non_places")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="cours_non_places",
    )
    classe = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="cours_non_places")
    matiere = models.ForeignKey(
        Matiere,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cours_non_places",
    )
    professeur = models.ForeignKey(
        Enseignant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cours_non_places",
    )
    raison = models.CharField(max_length=255)
    date_generation = models.DateTimeField(default=timezone.now)
    log = models.ForeignKey(
        GenerationEmploiDuTempsLog,
        on_delete=models.CASCADE,
        related_name="cours_non_places",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-date_generation", "classe__libelle", "matiere__libelle_matiere"]

    def __str__(self) -> str:
        return f"{self.classe} - {self.matiere or '-'}"


class Pointage(models.Model):
    mois_pointage = models.CharField(max_length=20)
    date_debut = models.DateField()
    date_fin = models.DateField()
    nbre_heure = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    enseignant = models.ForeignKey(Enseignant, on_delete=models.CASCADE, related_name="pointages")
    nom_prenom_ens = models.CharField(max_length=220, blank=True)
    combo_mois = models.CharField(max_length=20, blank=True)
    libelle_annee_scolaire = models.CharField(max_length=20, blank=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="pointages")

    class Meta:
        ordering = ["-date_debut"]

    def __str__(self) -> str:
        return f"{self.enseignant} - {self.mois_pointage}"

    def save(self, *args, **kwargs):
        previous_key = None
        if self.pk:
            previous_key = (
                Pointage.objects.filter(pk=self.pk)
                .values_list("ecole_id", "enseignant_id", "mois_pointage", "libelle_annee_scolaire")
                .first()
            )
        self.nom_prenom_ens = str(self.enseignant)
        if not self.combo_mois:
            self.combo_mois = self.mois_pointage
        super().save(*args, **kwargs)
        _recalculer_salaires_depuis_pointages(
            previous_key,
            (self.ecole_id, self.enseignant_id, self.mois_pointage, self.libelle_annee_scolaire),
        )

    def delete(self, *args, **kwargs):
        current_key = (self.ecole_id, self.enseignant_id, self.mois_pointage, self.libelle_annee_scolaire)
        super().delete(*args, **kwargs)
        _recalculer_salaires_depuis_pointages(current_key)


class TauxHoraire(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="taux_horaires_enseignants")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="taux_horaires_enseignants",
    )
    libelle = models.CharField(max_length=120)
    montant_taux_horaire = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    taxe_prelever_pourcentage = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["libelle"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "libelle"],
                name="uniq_taux_horaire_ecole_annee_libelle",
            )
        ]

    def __str__(self) -> str:
        return f"{self.libelle} - {self.montant_taux_horaire}"


class TauxPermanent(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="taux_permanents_enseignants")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="taux_permanents_enseignants",
    )
    libelle = models.CharField(max_length=120)
    montant_heure_supplementaire = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    taxe_pourcentage = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["libelle"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "libelle"],
                name="uniq_taux_permanent_ecole_annee_libelle",
            )
        ]

    def __str__(self) -> str:
        return f"{self.libelle} - {self.montant_heure_supplementaire}"


class AvanceSalaire(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="avances_salaires_enseignants")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="avances_salaires_enseignants",
    )
    enseignant = models.ForeignKey(Enseignant, on_delete=models.CASCADE, related_name="avances_salaires")
    libelle = models.CharField(max_length=120, default="Avance sur salaire")
    montant_avance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    mois_deduction = models.CharField(max_length=7)
    date_avance = models.DateField(default=timezone.now)
    note = models.CharField(max_length=255, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_avance", "enseignant__nom_ens", "enseignant__prenom_ens"]

    def __str__(self) -> str:
        return f"{self.enseignant} - {self.mois_deduction} - {self.montant_avance}"


class CotisationExceptionnelle(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="cotisations_exceptionnelles_enseignants")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="cotisations_exceptionnelles_enseignants",
    )
    libelle = models.CharField(max_length=120)
    montant_cotisation = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    mois_execution = models.CharField(max_length=7)
    date_decision = models.DateField(default=timezone.now)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_decision", "libelle"]

    def __str__(self) -> str:
        return f"{self.libelle} - {self.mois_execution} - {self.montant_cotisation}"


class SalaireEnseignant(models.Model):
    STATUT_CHOICES = (
        ("BROUILLON", "Brouillon"),
        ("VALIDE", "Valide"),
        ("PAYE", "Paye"),
    )

    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="salaires_enseignants")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.PROTECT,
        related_name="salaires_enseignants",
    )
    enseignant = models.ForeignKey(Enseignant, on_delete=models.CASCADE, related_name="salaires")
    taux_horaire = models.ForeignKey(
        TauxHoraire,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="salaires_generes",
    )
    taux_permanent = models.ForeignKey(
        TauxPermanent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="salaires_generes",
    )
    mois_salaire = models.CharField(max_length=7)
    matricule_ens = models.CharField(max_length=50, blank=True)
    nom_prenom_ens = models.CharField(max_length=220, blank=True)
    type_prof = models.CharField(max_length=80, blank=True)
    total_heures_effectuees = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    montant_brut = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    prime = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    taxe_preleve = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    avance_salaire = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cotisation_exceptionnelle = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    heure_supplementaire = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    montant_heure_supplementaire = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    montant_net = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default="BROUILLON")
    date_calcul = models.DateTimeField(auto_now=True)
    date_paiement = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-mois_salaire", "enseignant__nom_ens", "enseignant__prenom_ens"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "enseignant", "mois_salaire"],
                name="uniq_salaire_enseignant_mois",
            )
        ]

    def __str__(self) -> str:
        return f"{self.enseignant} - {self.mois_salaire}"

    def _type_prof_normalized(self) -> str:
        return (self.enseignant.type_prof_en_texte or self.type_prof or "").strip().lower()

    def _sum_pointages_mois(self) -> Decimal:
        total = Pointage.objects.filter(
            ecole=self.ecole,
            enseignant=self.enseignant,
            mois_pointage=self.mois_salaire,
            libelle_annee_scolaire=self.annee_scolaire.libelle,
        ).aggregate(total=models.Sum("nbre_heure"))["total"]
        return total or Decimal("0")

    def _sum_avances(self) -> Decimal:
        total = AvanceSalaire.objects.filter(
            ecole=self.ecole,
            annee_scolaire=self.annee_scolaire,
            enseignant=self.enseignant,
            mois_deduction=self.mois_salaire,
        ).aggregate(total=models.Sum("montant_avance"))["total"]
        return total or Decimal("0")

    def _sum_cotisations(self) -> Decimal:
        total = CotisationExceptionnelle.objects.filter(
            ecole=self.ecole,
            annee_scolaire=self.annee_scolaire,
            mois_execution=self.mois_salaire,
            actif=True,
        ).aggregate(total=models.Sum("montant_cotisation"))["total"]
        return total or Decimal("0")

    def recalculer(self, save=False):
        self.matricule_ens = self.enseignant.matricule_ens
        self.nom_prenom_ens = str(self.enseignant)
        self.type_prof = self.enseignant.type_prof_en_texte or self.type_prof or ""
        self.total_heures_effectuees = self._sum_pointages_mois()
        self.avance_salaire = self._sum_avances()
        self.cotisation_exceptionnelle = self._sum_cotisations()

        type_prof = self._type_prof_normalized()
        is_vacataire = "vacataire" in type_prof
        is_permanent = "permanent" in type_prof

        if is_vacataire and self.taux_horaire is None:
            self.taux_horaire = (
                TauxHoraire.objects.filter(
                    ecole=self.ecole,
                    annee_scolaire=self.annee_scolaire,
                    actif=True,
                )
                .order_by("-date_creation", "-id")
                .first()
            )
        if is_permanent and self.taux_permanent is None:
            self.taux_permanent = (
                TauxPermanent.objects.filter(
                    ecole=self.ecole,
                    annee_scolaire=self.annee_scolaire,
                    actif=True,
                )
                .order_by("-date_creation", "-id")
                .first()
            )

        self.montant_heure_supplementaire = Decimal("0")
        self.taxe_preleve = Decimal("0")

        if is_vacataire:
            taux_horaire = self.taux_horaire.montant_taux_horaire if self.taux_horaire else Decimal("0")
            taxe_pct = self.taux_horaire.taxe_prelever_pourcentage if self.taux_horaire else Decimal("0")
            self.montant_brut = self.total_heures_effectuees * taux_horaire
            self.taxe_preleve = (self.montant_brut * taxe_pct) / Decimal("100") if taxe_pct else Decimal("0")
            self.heure_supplementaire = Decimal("0")
            self.montant_heure_supplementaire = Decimal("0")
            self.montant_net = (
                self.montant_brut
                + (self.prime or Decimal("0"))
                - self.taxe_preleve
                - self.avance_salaire
                - self.cotisation_exceptionnelle
            )
        else:
            self.montant_brut = self.enseignant.salaire_fixe or Decimal("0")
            montant_heure_supp = (
                self.taux_permanent.montant_heure_supplementaire if self.taux_permanent else Decimal("0")
            )
            volume_horaire = self.enseignant.volume_horaire or Decimal("0")
            heures_effectuees = self.total_heures_effectuees or Decimal("0")
            self.heure_supplementaire = heures_effectuees - volume_horaire
            self.montant_heure_supplementaire = self.heure_supplementaire * montant_heure_supp
            taxe_pct = self.taux_permanent.taxe_pourcentage if self.taux_permanent else Decimal("0")
            if self.montant_heure_supplementaire > 0 and taxe_pct:
                self.taxe_preleve = (self.montant_heure_supplementaire * taxe_pct) / Decimal("100")
            self.montant_net = (
                self.montant_brut
                + (self.prime or Decimal("0"))
                + self.montant_heure_supplementaire
                - self.taxe_preleve
                - self.avance_salaire
                - self.cotisation_exceptionnelle
            )
            if not is_permanent:
                self.type_prof = self.type_prof or "Permanent"

        if save:
            self.save()
        return self

    def save(self, *args, **kwargs):
        self.matricule_ens = self.enseignant.matricule_ens
        self.nom_prenom_ens = str(self.enseignant)
        if not self.type_prof:
            self.type_prof = self.enseignant.type_prof_en_texte or ""
        super().save(*args, **kwargs)


def _recalculer_salaires_depuis_pointages(*keys):
    normalized_keys = {
        key
        for key in keys
        if key and key[0] and key[1] and key[2] and key[3]
    }
    for ecole_id, enseignant_id, mois_salaire, annee_libelle in normalized_keys:
        salaires = (
            SalaireEnseignant.objects.filter(
                ecole_id=ecole_id,
                enseignant_id=enseignant_id,
                mois_salaire=mois_salaire,
                annee_scolaire__libelle=annee_libelle,
            )
            .exclude(statut="PAYE")
            .select_related("enseignant", "annee_scolaire", "taux_horaire", "taux_permanent")
        )
        for salaire in salaires:
            salaire.recalculer(save=True)


class Evaluation(models.Model):
    TYPE_EVALUATION_CHOICES = (
        ("DEVOIR", "Devoir"),
        ("INTERRO", "Interro"),
        ("COMPOSITION", "Composition"),
        ("ORAL", "Oral"),
        ("TP", "TP"),
        ("AUTRE", "Autre"),
    )

    libelle_evaluation = models.CharField(max_length=150)
    type_evaluation = models.CharField(max_length=30, choices=TYPE_EVALUATION_CHOICES, default="DEVOIR")
    coef_evaluation = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    bareme = models.DecimalField(max_digits=6, decimal_places=2, default=20)
    date_evaluation = models.DateField()

    professeur = models.ForeignKey(
        Enseignant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="evaluations",
    )
    soumatiere = models.ForeignKey(SouMatiere, on_delete=models.PROTECT, related_name="evaluations")
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="evaluations")
    periode = models.ForeignKey(Periode, on_delete=models.PROTECT, related_name="evaluations")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="evaluations")
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="evaluations")
    valider_export = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date_evaluation", "libelle_evaluation"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "ecole",
                    "annee_scolaire",
                    "periode",
                    "classe_de_cour",
                    "soumatiere",
                    "libelle_evaluation",
                    "date_evaluation",
                ],
                name="uniq_evaluation_classe_soumatiere",
            )
        ]

    def __str__(self) -> str:
        return f"{self.libelle_evaluation} - {self.classe_de_cour}"

    def clean(self):
        if self.bareme <= 0:
            raise ValidationError({"bareme": "Le bareme doit etre superieur a 0."})
        if self.coef_evaluation <= 0:
            raise ValidationError({"coef_evaluation": "Le coefficient doit etre superieur a 0."})
        if self.ecole_id and self.classe_de_cour_id and self.classe_de_cour.ecole_id != self.ecole_id:
            raise ValidationError({"classe_de_cour": "La classe n'appartient pas a cette ecole."})
        if self.soumatiere_id and self.classe_de_cour_id and not matiere_allowed_for_niveau(self.soumatiere.matiere, self.classe_de_cour.niveau):
            raise ValidationError({"soumatiere": "Cette matiere n'est pas autorisee pour le niveau de la classe selectionnee."})


class NoteEvaluation(models.Model):
    evaluation = models.ForeignKey(Evaluation, on_delete=models.CASCADE, related_name="notes")
    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="notes_evaluations")
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="notes_evaluations")

    note = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    coef_evaluation = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    note_coef = models.DecimalField(max_digits=8, decimal_places=2, default=0)

    class Meta:
        ordering = ["evaluation_id", "eleve__nom", "eleve__prenoms"]
        constraints = [
            models.UniqueConstraint(fields=["evaluation", "eleve"], name="uniq_note_par_evaluation")
        ]

    def __str__(self) -> str:
        return f"{self.eleve} - {self.evaluation}"

    @property
    def note_sur_20(self) -> Decimal:
        bareme = self.evaluation.bareme or Decimal("0")
        if bareme <= 0:
            return Decimal("0")
        return (self.note * Decimal("20")) / bareme

    def clean(self):
        if self.ecole_id and self.evaluation_id and self.evaluation.ecole_id != self.ecole_id:
            raise ValidationError({"ecole": "Evaluation et note doivent etre dans la meme ecole."})
        if self.ecole_id and self.eleve_id and self.eleve.ecole_id != self.ecole_id:
            raise ValidationError({"eleve": "L'eleve n'appartient pas a cette ecole."})
        if self.evaluation_id and self.eleve_id and self.eleve.classe_id != self.evaluation.classe_de_cour_id:
            raise ValidationError({"eleve": "L'eleve n'appartient pas a la classe de l'evaluation."})
        if self.note < 0:
            raise ValidationError({"note": "La note doit etre positive."})
        if self.evaluation_id and self.note > self.evaluation.bareme:
            raise ValidationError({"note": "La note ne peut pas depasser le bareme."})

    def save(self, *args, **kwargs):
        self.coef_evaluation = self.evaluation.coef_evaluation
        if self.evaluation_id:
            raw_note_coef = self.note_sur_20 * self.coef_evaluation
            self.note_coef = raw_note_coef.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            self.note_coef = Decimal("0.00")
        self.full_clean()
        super().save(*args, **kwargs)


class MoyenneEleve(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="moyennes_eleves")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="moyennes_eleves")
    periode = models.ForeignKey(Periode, on_delete=models.PROTECT, related_name="moyennes_eleves")
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="moyennes_eleves")
    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="moyennes")
    soumatiere = models.ForeignKey(SouMatiere, on_delete=models.PROTECT, related_name="moyennes")

    moyenne_matiere = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    coefficient = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    moy_coef = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    rang = models.PositiveIntegerField(null=True, blank=True)
    appreciation = models.CharField(max_length=255, blank=True)
    verifie_enregistrement = models.BooleanField(default=False)

    professeur = models.ForeignKey(
        Enseignant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moyennes_eleves",
    )

    class Meta:
        ordering = ["classe_de_cour", "eleve__nom", "soumatiere__libelle_soumatiere"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "ecole",
                    "annee_scolaire",
                    "periode",
                    "classe_de_cour",
                    "eleve",
                    "soumatiere",
                ],
                name="uniq_moyenne_eleve_soumatiere",
            )
        ]

    def __str__(self) -> str:
        return f"{self.eleve} - {self.soumatiere} ({self.periode})"

    def save(self, *args, **kwargs):
        self.moy_coef = self.moyenne_matiere * self.coefficient
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = set(update_fields) | {"moy_coef"}
        super().save(*args, **kwargs)


class Bulletin(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="bulletins")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="bulletins")
    periode = models.ForeignKey(Periode, on_delete=models.PROTECT, related_name="bulletins")
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="bulletins")
    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="bulletins")

    moy_generale = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    rang_general = models.PositiveIntegerField(null=True, blank=True)
    appreciation_conseil = models.CharField(max_length=255, blank=True)
    moy_classe = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    moy_plus_faible = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    moy_plus_forte = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    heure_total_absence = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    heure_justifiees = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    heure_non_justifiees = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    verifie_enregistrement = models.BooleanField(default=False)
    verifie_par_eleve = models.BooleanField(default=False)
    synchronisation = models.BooleanField(default=False)

    class Meta:
        ordering = ["classe_de_cour", "rang_general", "eleve__nom", "eleve__prenoms"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "periode", "classe_de_cour", "eleve"],
                name="uniq_bulletin_eleve_periode",
            )
        ]

    def __str__(self) -> str:
        return f"{self.eleve} - Bulletin {self.periode}"


class AbsenceEleve(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="absences_eleves")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="absences_eleves")
    periode = models.ForeignKey(Periode, on_delete=models.PROTECT, related_name="absences_eleves")
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="absences_eleves")
    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="absences")
    date_absence = models.DateField()
    heures = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("24"))],
    )
    est_justifiee = models.BooleanField(default=False)
    motif = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date_absence", "classe_de_cour", "eleve__nom", "eleve__prenoms"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "periode", "classe_de_cour", "eleve", "date_absence"],
                name="uniq_absence_eleve_date_periode",
            )
        ]

    def __str__(self) -> str:
        return f"{self.eleve} - {self.date_absence}"


class ConduiteEleve(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="conduites_eleves")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="conduites_eleves")
    periode = models.ForeignKey(Periode, on_delete=models.PROTECT, related_name="conduites_eleves")
    classe_de_cour = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="conduites_eleves")
    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="conduites")
    note = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("20"))],
    )
    appreciation = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["classe_de_cour", "eleve__nom", "eleve__prenoms"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "periode", "classe_de_cour", "eleve"],
                name="uniq_conduite_eleve_periode",
            )
        ]

    def __str__(self) -> str:
        return f"{self.eleve} - Conduite {self.periode}"


class CoefficientSoumatiereNiveau(models.Model):
    """
    Referentiel global (commun a toutes les ecoles):
    coefficient d'une soumatiere pour un niveau.
    """

    soumatiere = models.ForeignKey(SouMatiere, on_delete=models.CASCADE, related_name="coefficients_niveau")
    niveau = models.ForeignKey(Niveau, on_delete=models.CASCADE, related_name="coefficients_soumatieres")
    coefficient = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["niveau__libelle", "soumatiere__libelle_soumatiere"]
        constraints = [
            models.UniqueConstraint(
                fields=["soumatiere", "niveau"],
                name="uniq_coef_soumatiere_niveau_global",
            )
        ]

    def __str__(self) -> str:
        return f"{self.niveau} - {self.soumatiere}: {self.coefficient}"
