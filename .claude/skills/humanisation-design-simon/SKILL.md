---
name: humanisation-design-simon
description: >
  Applique à toute interface web, texte d'interface, landing page ou copy marketing de ce dépôt
  (webapp PhotoDermato : HTML, CSS, JS) une liste de règles interdisant les clichés visuels et
  rédactionnels typiques de l'IA ("AI slop"). À utiliser systématiquement avant de livrer ou de
  revoir un design ou un texte d'interface sur ce projet, et chaque fois que l'utilisateur
  demande d'"humaniser le design", de rendre une interface "moins IA", ou de vérifier le respect
  de ces règles. Ce fichier est un canevas : Simon peut l'éditer directement (ajouter, retirer ou
  reformuler des règles) avant de redemander son application au code.
---

# Humanisation de design (Simon)

Lors de la génération de toute interface web, landing page, composant ou texte marketing, les clichés listés ci-dessous sont interdits. Chaque règle est une contrainte négative stricte, sauf demande explicite et spécifique de l'utilisateur pour un projet donné.

## 1. Typographie et micro-copy

- **Polices interdites par défaut :** ne jamais utiliser `Instrument Serif` ni l'associer automatiquement à `Inter`. Choisir des typographies intentionnelles et adaptées au contexte (par exemple `Geist`, `Plus Jakarta Sans`, `Newsreader`, `IBM Plex`, `Space Grotesk`, ou une pile de polices système).
- **Pas de mot unique en italique dans un titre :** ne jamais mettre en italique un seul mot dramatique dans le titre d'un hero (exemple à éviter : "Ship from the *shell*."). Le style d'un titre reste uniforme.
- **Pas de fragments percutants de deux mots :** éviter les phrases marketing staccato (exemple à éviter : "One gateway. Every agent."). Écrire des phrases complètes, naturelles, au rythme varié.
- **Mots creux interdits :** ne pas employer "quiet" ("Four quiet rules") ni "real" ("Real speed", "Real results") comme adjectifs de remplissage. Équivalents français à proscrire de la même façon : "réel", "véritable", "discret", "silencieux" utilisés comme remplissage.
- **Aucune métrique inventée :** ne jamais fabriquer de preuve sociale ou de statistique non vérifiée (exemples à éviter : "99,99 % de disponibilité garantie", "12 Md+ d'étapes par mois"). Utiliser un placeholder réaliste du type `[Métrique]` uniquement si l'utilisateur le demande, sinon omettre les chiffres.

## 2. Structure et mise en page

- **Pas de trois cartes à icône alignées :** ne jamais produire la grille de fonctionnalités classique à trois colonnes (icône en haut, titre en gras, deux lignes de texte). Préférer des grilles asymétriques, des mises en page éditoriales, des aperçus interactifs ou de simples listes typographiques.
- **Ne pas tout mettre dans des cartes :** ne pas envelopper chaque contenu dans un conteneur bordé ou ombré. La hiérarchie vient de la typographie, de l'espace et de l'alignement, directement sur le fond.
- **Pas de surtitres (eyebrows) :** pas de petits libellés de catégorie en majuscules espacées au-dessus d'un titre (exemples à éviter : `LE PROBLÈME`, `COMMENT ÇA MARCHE`). Le titre se suffit à lui-même.
- **Pas de pastille d'annonce dans le hero :** pas de badge arrondi au-dessus du titre principal (exemples à éviter : `v2.4 est disponible ->`, `Nouveau : ...`).
- **Pas de sections numérotées :** ne pas préfixer les titres de section ou les éléments de liste de numéros décoratifs (`01`, `02`, `03`).
- **Pas de bordure gauche colorée :** ne jamais utiliser d'épaisse bordure gauche colorée (`border-l-4`) pour des encadrés, citations ou blocs de fonctionnalités.

## 3. Couleur, effets et iconographie

- **Pas de fond crème par défaut :** ne pas utiliser un fond blanc cassé chaud (`#F4F1EA` ou similaire) comme béquille pour paraître "éditorial". Utiliser un blanc franc (`#FFFFFF`), de vrais gris neutres, un mode sombre (`#0A0A0A`) ou une palette de marque intentionnelle.
- **Pas de halos flous sans source :** aucun blob de dégradé radial ni lueur néon floue derrière un hero ou des cartes.
- **Pas d'icône étincelle :** aucune icône sparkle/magie sur les boutons, badges ou titres, en particulier pour les fonctions d'IA.
- **Pas de flèche sur chaque bouton :** ne pas ajouter `->`, `↗` ou un chevron aux boutons d'appel à l'action standards (écrire "Déployer l'agent", pas "Déployer l'agent ↗"). Réserver les flèches aux liens externes.
- **Pas de séparateur point médian (`·`) :** ne pas séparer étiquettes, plateformes ou métadonnées en ligne avec des points médians (éviter `macOS · Linux · Windows`). Utiliser des virgules, des barres verticales ou un simple espacement.
- **Pas de faux indicateur "live" :** jamais de point vert pulsant animé (`animate-ping`) à côté d'une fausse télémétrie (par exemple `48/48 NOMINAL`).
- **Pas de dithering décoratif :** ne pas appliquer de shaders de dithering rétro, de trames en demi-teintes ni de textures de dégradé bruité, sauf demande explicite pour une esthétique rétro précise.

## 4. Mouvement et interaction

- **Pas d'animations de révélation au scroll répétitives :** ne pas appliquer un fondu montant (`opacity-0 translate-y-4`) à chaque section. Le mouvement reste utile, immédiat et sobre.

## 5. Règles de rédaction propres à Simon

- Ne jamais utiliser le tiret long "—" dans les textes générés (interface, copy, documents).
- Aucun emoji dans les textes ni dans les interfaces, sauf demande explicite.
- Écrire en français quand le projet est en français, avec un ton clair et direct.

## 6. Auto-vérification avant livraison

Avant de finaliser du code ou du texte, passer la sortie en revue :

- [ ] Trois cartes à icône alignées ? Refondre la mise en page.
- [ ] Flèches sur les boutons, étincelles, points médians, pastilles d'annonce ? Les supprimer.
- [ ] `#F4F1EA` ou `Instrument Serif` utilisés ? Les remplacer.
- [ ] Fausses statistiques, surtitres, mots "quiet" ou "real" (ou leurs équivalents français) ? Les supprimer.
- [ ] Tout est-il emballé dans des cartes, avec des sections numérotées ou des bordures gauches colorées ? Simplifier.
- [ ] Halos flous, points verts pulsants, dithering, révélations au scroll sur chaque section ? Retirer.
- [ ] Tiret long ou emoji dans le texte ? Remplacer.

## Utilisation avec d'autres skills

Ce skill s'applique en complément de `frontend-design` (direction esthétique) et `design-elevation` (finition). En cas de conflit, les règles de ce skill priment.
