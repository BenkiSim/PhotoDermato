#!/bin/bash
# Lanceur cliquable pour PhotoDermato.
#
# Contrairement à un bundle .app, ce script s'exécute à l'intérieur du
# Terminal quand on double-clique dessus dans le Finder — macOS ne lui
# applique donc pas les restrictions d'accès au dossier Documents qui
# bloquent les applications .app non signées (translocation, TCC).
#
# Suppose une installation standard dans ~/Documents/PhotoDermato avec
# un environnement virtuel dans ~/Documents/PhotoDermato/.venv. Changez
# APP_DIR ci-dessous si votre installation se trouve ailleurs.

set -u

APP_DIR="$HOME/Documents/PhotoDermato"
PHOTODERMATO_BIN="$APP_DIR/.venv/bin/photodermato"

if [ ! -x "$PHOTODERMATO_BIN" ]; then
    echo "Erreur : application introuvable dans $APP_DIR/.venv/bin"
    echo "Vérifiez que PhotoDermato est bien installé à cet endroit."
    read -r -p "Appuyez sur Entrée pour fermer cette fenêtre..."
    exit 1
fi

cd "$APP_DIR" || {
    echo "Erreur : le dossier $APP_DIR est introuvable."
    read -r -p "Appuyez sur Entrée pour fermer cette fenêtre..."
    exit 1
}

"$PHOTODERMATO_BIN" --config config.json
STATUS=$?

if [ $STATUS -ne 0 ]; then
    echo ""
    echo "L'application s'est arrêtée avec une erreur (code $STATUS)."
    read -r -p "Appuyez sur Entrée pour fermer cette fenêtre..."
fi
