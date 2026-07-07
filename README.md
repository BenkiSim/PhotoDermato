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

Aucun. La lecture des codes-barres utilise `zxing-cpp`, qui embarque son
propre décodeur (contrairement à `pyzbar`, utilisé dans une version
précédente, qui dépendait de la bibliothèque système `zbar` — abandonnée
après des plantages natifs observés sur de vraies photos de smartphone en
macOS/Homebrew).

Python 3.9+ est requis.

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

La lecture de code-barres s'exécute dans un processus séparé (voir
`barcode.py`), par précaution : un décodeur natif de code-barres peut en
théorie planter sur une image inattendue (déjà observé avec la bibliothèque
`zbar`, abandonnée pour cette raison), et un tel plantage ne doit jamais
affecter l'application principale. **Avant la mise en production, testez
tout de même la lecture sur plusieurs vraies étiquettes imprimées par le
système du service**, dans des conditions réelles (luminosité, angle,
netteté), pour confirmer la fiabilité de la détection.

## Limitations connues

- Formats image pris en charge : JPEG/PNG/BMP/TIFF. Le format HEIC (par
  défaut sur iPhone) n'est pas supporté nativement par Pillow ; si les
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
