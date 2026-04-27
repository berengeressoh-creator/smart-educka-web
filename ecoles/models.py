from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class Ecole(models.Model):
    STATUT_CHOICES = (
        ("PRIVE", "Privé"),
        ("PUBLIC", "Public"),
    )

    entete_ligne1 = models.CharField(max_length=150, default="Republique de Côte d'Ivoire")
    entete_ligne2 = models.CharField(max_length=150, default="Union - Discipline - Travail")
    entete_ligne3 = models.CharField(
        max_length=200,
        default="Ministère de l'Education Nationale et de l'Alphabétisation"
    )
    annee_scolaire = models.CharField(max_length=20, default="2025-2026")

    nom_ecole = models.CharField(max_length=200)
    nom_reduit = models.CharField(max_length=80, blank=True, default="")
    ville = models.CharField(max_length=100, null=True, blank=True)
    situation_geographique = models.CharField(max_length=200, null=True, blank=True)

    adresse_postale = models.CharField(max_length=150, null=True, blank=True)
    contacts_telephoniques = models.CharField(max_length=200, null=True, blank=True)
    email_ecole = models.EmailField(null=True, blank=True)

    code_ecole = models.CharField(max_length=50, null=True, blank=True)
    statut_ecole = models.CharField(max_length=20, choices=STATUT_CHOICES, default="PRIVE")
    sigle_ecole = models.CharField(max_length=50, null=True, blank=True)
    dren = models.CharField(max_length=100, null=True, blank=True)
    directeur_des_etudes = models.CharField(max_length=150, null=True, blank=True)

    # ✅ Étape C : obligatoire
    code_unique = models.CharField(max_length=50, unique=True)

    logo = models.ImageField(upload_to="ecoles/logos/", null=True, blank=True)
    signature_cachet = models.ImageField(upload_to="ecoles/signatures/", null=True, blank=True)

    is_active = models.BooleanField(default=True)

    date_creation = models.DateTimeField(default=timezone.now)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nom_ecole"]

    def __str__(self):
        return f"{self.nom_ecole} ({self.code_unique})"


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    est_super_admin = models.BooleanField(default=False)
    photo = models.ImageField(upload_to="users/photos/", null=True, blank=True)
    date_creation = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return self.user.username


class FonctionAdmin(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="fonctions_admin")
    libelle_fonction = models.CharField(max_length=120)
    salaire_base = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    annee_scolaire = models.ForeignKey(
        "classes.AnneeScolaire",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fonctions_admin",
    )
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["libelle_fonction"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "libelle_fonction", "annee_scolaire"],
                name="uniq_fonction_admin_ecole_annee",
            )
        ]

    def __str__(self):
        if self.annee_scolaire:
            return f"{self.libelle_fonction} ({self.annee_scolaire.libelle})"
        return self.libelle_fonction


class DemandeDevis(models.Model):
    STATUT_CHOICES = (
        ("NOUVELLE", "Nouvelle"),
        ("TRAITEE", "Trait?e"),
        ("ARCHIVEE", "Archiv?e"),
    )

    SOURCE_CHOICES = (
        ("SITE_SATECH", "Site Satech"),
    )

    nom_complet = models.CharField(max_length=150)
    structure = models.CharField(max_length=180)
    email = models.EmailField()
    besoin_principal = models.CharField(max_length=120)
    message = models.TextField()
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default="NOUVELLE")
    source = models.CharField(max_length=30, choices=SOURCE_CHOICES, default="SITE_SATECH")
    origine_ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, default="")
    notification_envoyee = models.BooleanField(default=False)
    accuse_reception_envoye = models.BooleanField(default=False)
    date_notification = models.DateTimeField(null=True, blank=True)
    erreur_email = models.TextField(blank=True, default="")
    date_creation = models.DateTimeField(default=timezone.now)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self):
        return f"{self.nom_complet} - {self.besoin_principal}"


class UserEcole(models.Model):
    ROLE_CHOICES = (
        ("FONDATEUR", "Fondateur"),
        ("DIRECTION", "Direction"),
        ("PROF", "Professeur"),
        ("PARENT", "Parent"),
        ("COMPTA", "Comptabilité"),
        ("AUTRE", "Autre"),
    )

    def __str__(self):
        return f"{self.user.username} - {self.ecole.nom_ecole} - {'Active' if self.actif else 'Inactive'}"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ecoles_acces")
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="utilisateurs")
    fonction_admin = models.ForeignKey(
        FonctionAdmin,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="personnels",
    )
    role = models.CharField(max_length=30, choices=ROLE_CHOICES, default="AUTRE")

    peut_gerer_ecole = models.BooleanField(default=False)
    peut_gerer_finances = models.BooleanField(default=False)
    peut_modifier_paiements = models.BooleanField(default=False)
    peut_supprimer_paiements = models.BooleanField(default=False)
    peut_gerer_eleves = models.BooleanField(default=False)
    peut_gerer_classes = models.BooleanField(default=False)
    actif = models.BooleanField(default=True) 
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "ecole"], name="uniq_user_ecole")
        ]

    def __str__(self):
        return f"{self.user.username} -> {self.ecole.nom_ecole} ({self.role})"
