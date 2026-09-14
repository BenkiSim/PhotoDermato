# PhotoDermato

Outil local de tri des photos médicales : une fenêtre permanente affiche en
continu les photos du dossier entrant (alimenté par Syncthing depuis un
smartphone) ; vous sélectionnez vous-même les photos d'un même patient et
créez la session manuellement. L'IPP est alors recherché automatiquement
(code-barre de l'étiquette) dans la sélection, une fenêtre de confirmation
avec tags s'affiche, puis les photos sont déplacées vers un dossier partagé
selon la convention `tag1_tag2_..._JJ-MM-AAAA_IPP`.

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
  l'IPP, intervalle de rafraîchissement. Voir les commentaires ci-dessous
  pour chaque clé.
- `tags.txt` : un tag prédéfini par ligne. Modifiable à tout moment par un
  utilisateur non technique ; relu à chaque session (pas besoin de
  redémarrer l'application).

Clés de `config.json` :

| Clé                     | Rôle                                                                 |
|--------------------------|-----------------------------------------------------------------------|
| `incoming_folder`        | Dossier alimenté par Syncthing                                       |
| `shared_folder`          | Dossier partagé de destination                                       |
| `unidentified_subfolder` | Sous-dossier de `shared_folder` pour les sessions sans IPP           |
| `ipp_regex`              | Regex appliquée au contenu du code-barre pour extraire l'IPP         |
| `poll_interval_seconds`  | Fréquence de rafraîchissement de l'affichage du dossier entrant       |
| `stability_checks`       | Nombre de cycles de taille inchangée avant d'afficher un fichier (évite d'afficher un transfert Syncthing en cours) |
| `image_extensions`       | Extensions de fichiers traitées comme photos                          |
| `tags_file`              | Chemin du fichier de tags prédéfinis                                   |
| `log_file` / `log_level` | Journalisation locale (fichier tournant, 5 x 5 Mo)                    |

Un dossier `vignettes_cache/` est aussi créé automatiquement à côté de
`log_file` : il contient les vignettes déjà décodées, pour accélérer les
rafraîchissements et démarrages suivants. Purement un cache de
performance — sans conséquence de le supprimer, il se reconstruit tout
seul.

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

Une fenêtre s'ouvre et reste affichée en permanence, mais **ne scanne pas
le dossier entrant toute seule** : elle s'ouvre vide, et c'est le bouton
« 🔄 Actualiser » qui déclenche la vérification du dossier et le
chargement des vignettes (avec une barre de progression), à la demande.
Deux boutons permettent d'ouvrir directement le dossier entrant et le
dossier partagé dans l'explorateur de fichiers du système.

### Interface

- **Liste des photos** : présentation plate (sans effet de carte/relief),
  regroupée automatiquement par jour. La liste est « virtualisée » : quel
  que soit le nombre de photos accumulées dans le dossier entrant (de
  quelques-unes à plusieurs milliers), seule une petite quantité fixe de
  lignes est réellement construite à l'écran — juste de quoi couvrir la
  zone visible, plus une marge. Faire défiler la liste change simplement
  quelle photo chaque ligne affiche, au lieu de créer/détruire des
  éléments d'affichage à chaque photo : le chargement et le défilement
  restent rapides indépendamment du nombre total de photos.
- **Bouton Actualiser** : scanne le dossier entrant et charge les nouvelles
  vignettes plusieurs à la fois (barre de progression), chacune décodée
  dans son propre thread de travail, séparé du reste de l'interface.
  Une photo anormalement longue à décoder (fichier énorme, corrompu...)
  est ainsi automatiquement laissée de côté après quelques secondes au
  lieu de bloquer indéfiniment le chargement des suivantes — elle reste
  listée (sans vignette) plutôt que d'être cachée. Les vignettes déjà
  décodées sont mises en cache sur le disque (à côté du fichier de log) :
  un rafraîchissement ou un redémarrage répété sur un dossier qui n'a pas
  beaucoup changé devient quasi instantané. Un fichier tout juste
  synchronisé peut avoir besoin d'être revu une seconde fois pour être
  jugé stable (transfert terminé) : une seule relance automatique et
  bornée s'en charge, jamais de scan continu en arrière-plan.
- **Tri** : un menu déroulant trie par date de prise de vue (regroupement
  automatique par jour, le plus récent en premier), nom de fichier ou
  ordre d'arrivée — la molette/le trackpad change directement le tri
  quand le menu est survolé, sans avoir besoin de l'ouvrir. (Pas de barre
  de recherche : retirée, elle ne servait pas.)
- **Sélection rapide** : boutons « Tout sélectionner », « Aucune »,
  « Inverser », un clic sur une photo (dé)sélectionne juste celle-ci (un
  second clic l'annule), et le glisser-déposer pour plusieurs à la fois.
- **Repère visuel des rafales** : les groupes de 2 photos ou plus prises à
  moins de 5 minutes d'intervalle sont teintés discrètement dans la liste
  (deux teintes neutres alternées d'un groupe au suivant), pour les
  repérer d'un coup d'œil avant même de cliquer sur « Trouver une
  rafale ». Une photo cochée reste mise en évidence par la couleur de
  sélection, prioritaire sur cette teinte.
- **« 🔗 Trouver une rafale »** (à côté du bouton « Créer une session »,
  en bas) : au clic (jamais en continu), sélectionne — à la place de la
  sélection précédente, jamais en s'y ajoutant — le groupe de photos
  repéré ci-dessus qui apparaît en premier dans la liste telle
  qu'affichée (pas nécessairement le plus ancien : avec le tri par
  défaut, c'est le plus récent, en haut). Cliquer à nouveau propose la
  rafale suivante, en boucle.
- **« 🗑 Supprimer définitivement »** : pour les photos inutiles (doublons,
  ratées...) qu'il ne sert à rien de garder jusqu'au tri — efface du
  disque les photos cochées, après confirmation (irréversible). À ne pas
  confondre avec le bouton « ✕ » de la fenêtre de session, qui lui ne fait
  que retirer une photo d'une session en cours, sans rien supprimer.
- **« ➕ Ajouter à un dossier existant »** : ajoute les photos cochées à un
  dossier de session déjà créé dans le dossier partagé, sans repasser par
  une nouvelle session complète (IPP, tags...) — pour une photo oubliée
  après coup. Le dossier le plus récemment créé/modifié est proposé en
  premier (et présélectionné), une barre de recherche permet d'en choisir
  un autre.
- **Défilement** : à la molette/au trackpad, où que le pointeur se trouve
  dans la liste (photo, texte, boutons...), pas seulement dans les
  espaces vides entre les lignes ; et au clavier (flèches Haut/Bas, Page
  précédente/suivante, Origine/Fin) comme alternative fiable, indépendante
  de la molette.
- Le bouton « Créer une session avec la sélection » est présélectionné dès
  l'ouverture de l'application, et la touche Entrée est contextuelle :
  si rien n'est encore coché, elle cherche d'abord une rafale (comme
  « Trouver une rafale ») ; une fois une sélection en place, elle crée la
  session. Enchaîne ainsi rafale → session au clavier, sans toucher la
  souris (Entrée, Entrée...).
- **Fenêtre de session** : indicateur d'avancement (photos → patient/date →
  tags → confirmation), un aperçu agrandi au survol (sans clic) de chaque
  vignette pour vérifier son contenu, un bouton « ✕ » pour retirer une
  photo non pertinente de la session (elle redevient disponible, décochée,
  dans la fenêtre principale — rien n'est déplacé ni supprimé), validation
  de l'IPP et de la date en temps réel, aperçu du nom de dossier final
  avant validation, navigation des photos par flèches, pastille de couleur
  par catégorie de tag (déduite des sections du fichier `tags.txt`), et le
  bouton « Valider et déplacer » est présélectionné à l'ouverture : une
  fois l'IPP saisi/détecté, la touche Entrée suffit pour valider et passer
  à la session suivante.
- Une notification discrète confirme la création de la session, sans
  bloquer l'interface.

### Icône cliquable (macOS)

Pour éviter de repasser par le terminal à chaque utilisation, deux
lanceurs sont fournis dans `macos-app/` :

**`PhotoDermato.command` (recommandé)** — un script qui s'exécute à
l'intérieur du Terminal quand on double-clique dessus. C'est l'option
fiable : macOS applique aux bundles `.app` non signés des restrictions
d'accès au dossier Documents (translocation, TCC) qui provoquent des
erreurs de permission ; un `.command` s'exécute via Terminal.app, qui
n'a pas ce problème.

Pour l'utiliser :
1. Copiez `PhotoDermato.command` où vous voulez (Bureau, etc.). Modifiez
   la variable `APP_DIR` en haut du fichier si votre installation n'est
   pas dans `~/Documents/PhotoDermato`.
2. Premier lancement : clic droit → « Ouvrir » (avertissement de
   sécurité standard pour un script téléchargé), puis confirmez. Les
   lancements suivants se font par simple double-clic.
3. Une fenêtre de Terminal s'ouvre et affiche les messages ; elle se
   ferme avec l'application, ou reste ouverte avec un message d'erreur
   en cas de problème.

Vous pouvez lui donner une icône personnalisée comme à n'importe quel
fichier : sélectionnez une image, copiez-la (Cmd+C), puis dans le Finder
sélectionnez `PhotoDermato.command`, faites Cmd+I, cliquez sur la petite
icône en haut à gauche du panneau d'informations, et collez (Cmd+V).

**`PhotoDermato.app`** — une vraie application sans fenêtre de Terminal
visible. À éviter pour l'instant : selon la configuration de sécurité du
Mac, macOS peut refuser l'accès au dossier Documents à cette application
non signée (`PermissionError` / `Operation not permitted`), sans
solution fiable pour un bundle non signé. Le `.command` ci-dessus fait
le même travail sans ce risque.

## Créer une session

1. Cochez les photos d'un même patient dans la fenêtre principale (étiquette
   + photos cliniques).
2. Cliquez sur **Créer une session avec la sélection**.
3. Une fenêtre de confirmation s'ouvre :
   - Vignettes des photos sélectionnées, dans l'ordre chronologique de prise
     de vue.
   - IPP détecté automatiquement (code-barre lu dans la sélection) affiché
     en évidence ; si absent, saisie manuelle obligatoire avec bandeau
     d'avertissement.
   - Date de prise de vue déduite de la première métadonnée EXIF disponible
     parmi les photos sélectionnées ; si aucune n'a d'EXIF exploitable,
     saisie manuelle obligatoire (JJ/MM/AAAA).
   - Tags prédéfinis à cocher (ordre de sélection conservé) + champ libre
     pour des tags supplémentaires (séparés par des virgules), ajoutés après
     les tags cochés.
4. **Valider et déplacer** : crée le dossier `tag1_..._JJ-MM-AAAA_IPP` dans
   le dossier partagé et y déplace les photos (elles disparaissent alors de
   la fenêtre principale).
   **Annuler** : ferme la fenêtre sans rien déplacer ; les photos restent
   dans le dossier entrant, cochées ou non selon leur état précédent.
   **Classer en non identifié** : n'exige pas d'IPP, mais les tags cochés
   restent utilisés : déplace les photos vers
   `_non_identifiees/tag1_..._JJ-MM-AAAA_HHMMSS/` dans le dossier partagé
   (l'heure précise garantit un dossier distinct par session, faute d'IPP
   pour les différencier — deux sessions non identifiées aux mêmes tags et
   à la même date ne se retrouvent donc jamais mélangées), pour un tri
   manuel ultérieur.

## Gestion des erreurs

- Photo illisible/corrompue : journalisée, ignorée pour la lecture du
  code-barre/EXIF, mais conservée dans la sélection (déplacée avec les
  autres).
- Code-barre non détecté dans la sélection : ne bloque jamais — la fenêtre
  de confirmation s'ouvre avec saisie manuelle de l'IPP.
- Dossier partagé temporairement inaccessible : le déplacement échoue
  proprement, les photos restent dans le dossier entrant (ni supprimées, ni
  dupliquées) ; vous pouvez réessayer via le bouton "Valider" une fois le
  dossier de nouveau accessible.
- Erreur inattendue pendant l'utilisation (n'importe quelle fenêtre) :
  journalisée intégralement dans `log_file` (voir `config.json`), une
  notification discrète en informe l'utilisateur, et **l'application
  continue de fonctionner** au lieu de s'arrêter. En cas de plantage
  malgré tout (fermeture complète de l'application), la trace complète de
  l'erreur est également écrite dans ce même fichier de log juste avant la
  fermeture : à joindre en cas de signalement d'un problème.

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
- Le regroupement en sessions est entièrement manuel : aucune détection
  automatique de patient ne se fait en arrière-plan. C'est un choix
  délibéré (fiabilité avant tout face à des étiquettes parfois mal lues ou
  des imports groupés), au prix d'une action de tri à faire vous-même dans
  la fenêtre principale.

## Tests

```bash
pip install -r requirements-dev.txt
PYTHONPATH=src pytest
```

## Hors périmètre

L'intégration avec le logiciel de dossier patient informatisé (DPI) n'est
pas traitée par cet outil, qui se limite au tri, à l'étiquetage et au
classement des photos dans le dossier partagé local.
