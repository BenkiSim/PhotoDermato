# PhotoDermato

Outil local de tri des photos médicales : surveille un dossier entrant
(alimenté par Syncthing depuis un smartphone), regroupe les photos en
sessions par patient (détection d'une étiquette code-barre = IPP), affiche
une fenêtre de confirmation avec tags, puis déplace les photos vers un
dossier partagé selon la convention `IPP_tag1_tag2_..._AAAAMMJJ`.

**100% local** : aucun appel réseau, aucune bibliothèque cloud, aucune
télémétrie. Toutes les données (photos, IPP, tags, logs) restent sur le
disque de l'ordinateur.

## Prérequis système

`pyzbar` s'appuie sur la bibliothèque native `zbar`, qui doit être installée
séparément selon l'OS :

- **Linux (Debian/Ubuntu)** : `sudo apt install libzbar0`
- **macOS** : `brew install zbar`
- **Windows** : rien à faire, les DLL nécessaires sont incluses dans le
  paquet `pyzbar`.

Python 3.10+ est requis.

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -e .
```

## Configuration

- `config.json` : chemins des dossiers, expression régulière d'extraction de
  l'IPP, durée de la fenêtre de regroupement, intervalle de surveillance.
  Voir les commentaires ci-dessous pour chaque clé.
- `tags.txt` : un tag prédéfini par ligne. Modifiable à tout moment par un
  utilisateur non technique ; relu à chaque nouvelle session (pas besoin de
  redémarrer l'application).

Clés de `config.json` :

| Clé                     | Rôle                                                                 |
|--------------------------|-----------------------------------------------------------------------|
| `incoming_folder`        | Dossier alimenté par Syncthing                                       |
| `shared_folder`          | Dossier partagé de destination                                       |
| `unidentified_subfolder` | Sous-dossier de `shared_folder` pour les sessions sans IPP           |
| `ipp_regex`              | Regex appliquée au contenu du code-barre pour extraire l'IPP         |
| `session_window_minutes` | Minutes d'inactivité avant clôture automatique d'une session          |
| `poll_interval_seconds`  | Fréquence de scrutation du dossier entrant                            |
| `stability_checks`       | Nombre de cycles de taille inchangée avant de considérer un fichier "arrivé" (évite de traiter un transfert Syncthing en cours) |
| `image_extensions`       | Extensions de fichiers traitées comme photos                          |
| `tags_file`              | Chemin du fichier de tags prédéfinis                                   |
| `log_file` / `log_level` | Journalisation locale (fichier tournant, 5 x 5 Mo)                    |

**Important : `ipp_regex` par défaut.** Le format réel du contenu encodé
dans le code-barre de l'étiquette n'était pas connu au moment du
développement. La valeur par défaut `^(\d+)$` suppose que le code-barre ne
contient que des chiffres (l'IPP seul). Si le code-barre réel contient un
identifiant plus complexe (préfixe établissement, suffixe...), ajustez cette
regex avec un groupe de capture `(...)` isolant l'IPP, à partir d'un exemple
réel (anonymisé) de contenu de code-barre.

## Lancement

```bash
photodermato --config config.json
# ou : python -m photodermato.main --config config.json
```

Une icône apparaît dans la zone de notification (Windows/Linux) avec un
menu Pause/Reprise, la liste des sessions différées, et Quitter. **Sous
macOS**, cette icône est désactivée automatiquement (limitation connue de la
bibliothèque `pystray` combinée à Tkinter) ; l'application continue de
fonctionner normalement en arrière-plan, simplement sans icône visible.

Aucune fenêtre ne s'affiche tant qu'aucune session n'est prête. Une session
se clôture :
- après `session_window_minutes` minutes sans nouvelle photo, ou
- dès qu'une nouvelle étiquette (IPP différent) est détectée.

## Comportement de la fenêtre de confirmation

- Vignettes des photos dans l'ordre chronologique de prise de vue.
- IPP détecté affiché en évidence ; si absent, saisie manuelle obligatoire
  avec bandeau d'avertissement.
- Date de prise de vue déduite de la première métadonnée EXIF disponible
  parmi les photos de la session ; si aucune photo n'a d'EXIF exploitable,
  saisie manuelle obligatoire (JJ/MM/AAAA).
- Tags prédéfinis à cocher (ordre de sélection conservé) + champ libre pour
  des tags supplémentaires (séparés par des virgules), ajoutés après les
  tags cochés.
- **Valider et déplacer** : crée le dossier `IPP_tag1_..._AAAAMMJJ` dans le
  dossier partagé et y déplace les photos.
- **Différer** : ferme la fenêtre sans déplacer les photos ; la session
  reste accessible depuis le menu de l'icône de zone de notification
  (« Sessions différées ») pour la reprendre plus tard.
- **Classer en non identifié** : déplace les photos vers
  `_non_identifiees/<horodatage>/` dans le dossier partagé, pour un tri
  manuel ultérieur, sans exiger d'IPP.

## Gestion des erreurs

- Photo illisible/corrompue : journalisée, ignorée pour la lecture du
  code-barre/EXIF, mais conservée dans la session (déplacée avec les autres).
- Code-barre non détecté : ne bloque jamais — la fenêtre de confirmation
  s'ouvre avec saisie manuelle de l'IPP.
- Dossier partagé temporairement inaccessible : le déplacement échoue
  proprement, les photos restent dans le dossier entrant (ni supprimées, ni
  dupliquées) ; l'utilisateur peut réessayer via le bouton "Valider" une fois
  le dossier de nouveau accessible.

## À vérifier avant mise en production

Les tests automatisés utilisent des codes-barres Code128 générés en local
(bibliothèque `python-barcode`). Au cours du développement, une
incompatibilité a été identifiée entre l'optimisation de démarrage de
certains encodeurs Code128 (fusion du symbole de start avec la première
paire de chiffres) et le décodeur `zbar`/`pyzbar` utilisé ici : selon
l'encodeur, un contenu commençant par deux chiffres identiques peut être
tronqué à la lecture. Les tests de ce projet contournent le problème côté
génération de test, mais **avant la mise en production, testez la lecture
sur quelques vraies étiquettes imprimées par le système du service**
(y compris des IPP commençant par des chiffres répétés), pour confirmer
qu'aucun chiffre n'est perdu avec le système d'impression réellement utilisé.

## Limitations connues

- Formats image pris en charge : JPEG/PNG/BMP/TIFF. Le format HEIC (par
  défaut sur iPhone) n'est pas supporté nativement par Pillow/pyzbar ; si les
  photos arrivent en HEIC, soit configurer le smartphone pour exporter en
  JPEG (réglage courant), soit ajouter la dépendance `pillow-heif`.
- Icône de zone de notification non disponible sous macOS (voir plus haut).
- Pas de persistance entre redémarrages des sessions en cours de
  regroupement ou différées : si l'application est arrêtée, les photos non
  encore validées restent simplement dans le dossier entrant et seront
  regroupées à nouveau au redémarrage (aucune perte, aucun doublon).

## Tests

```bash
pip install -r requirements-dev.txt
PYTHONPATH=src pytest
```

## Hors périmètre

L'intégration avec le logiciel de dossier patient informatisé (DPI) n'est
pas traitée par cet outil, qui se limite au tri, à l'étiquetage et au
classement des photos dans le dossier partagé local.
