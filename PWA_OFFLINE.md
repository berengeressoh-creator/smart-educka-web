# Smart-Educka PWA offline-first

## Installation

1. Ouvrir Smart-Educka dans le navigateur avec une connexion Internet.
2. Se connecter et sélectionner l'école active.
3. Utiliser l'action d'installation du navigateur pour installer l'application sur ordinateur, tablette ou téléphone.
4. Ouvrir la page **Synchronisation** puis cliquer sur **Précharger les données**.

## Données disponibles hors ligne

Le préchargement remplit IndexedDB avec les données autorisées pour l'utilisateur connecté :

- école et année scolaire active ;
- classes, élèves, professeurs, matières, périodes ;
- évaluations, notes et absences visibles ;
- frais, modalités, soldes estimés et paiements ;
- cache de consultation d'emploi du temps.

Les professeurs reçoivent uniquement leurs classes, élèves, matières et évaluations. Les parents reçoivent uniquement les données de leur enfant.

## Saisie hors ligne

Quand le navigateur passe hors ligne, Smart-Educka affiche un bandeau et garde les opérations dans `sync_queue`.

Modules pris en charge :

- création d'évaluations professeur ;
- saisie de notes ;
- saisie d'absences ;
- encaissement de paiement hors ligne avec reçu provisoire.

## Paiement hors ligne

Un paiement saisi sans connexion génère un numéro provisoire :

`PROV-{CAISSE_ID}-{DEVICE_ID}-{YYYYMMDD}-{SEQUENCE}`

Le reçu imprimé porte obligatoirement la mention :

`REÇU PROVISOIRE — EN ATTENTE DE SYNCHRONISATION`

Après synchronisation réussie, le serveur crée le paiement officiel, génère un numéro du type `REC-{CODE_ECOLE}-{ID}` et renvoie ce numéro au navigateur. En cas de doublon, le serveur ne recrée pas le paiement.

## Synchronisation

La synchronisation est automatique quand la connexion revient si Background Sync est disponible. Sinon, utiliser le bouton **Synchroniser maintenant**.

Endpoints principaux :

- `GET /api/sync/bootstrap-data/`
- `POST /api/sync/push/`
- `GET /api/sync/pull/`
- `GET /api/sync/status/`
- `POST /api/offline-payments/sync/`

## Conflits

Les conflits sont visibles dans **Synchronisation > Conflits**.

Règles actuelles :

- notes, évaluations et absences : validation serveur, mise à jour idempotente quand la cible est autorisée ;
- paiements : aucun écrasement automatique si le montant dépasse le solde restant ou si une donnée financière est incohérente.

## Commandes utiles

```powershell
venv\Scripts\python.exe manage.py migrate offline_sync
venv\Scripts\python.exe manage.py check
venv\Scripts\python.exe manage.py test paiements offline_sync
```
