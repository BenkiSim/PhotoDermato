#!/bin/bash
# Lanceur cliquable pour PhotoDermato.
#
# Ce script suppose que l'application a été installée dans
# ~/Documents/PhotoDermato avec un environnement virtuel dans
# ~/Documents/PhotoDermato/.venv (installation standard suivie jusqu'ici).
# Si votre installation se trouve ailleurs, changez la ligne APP_DIR
# ci-dessous.

set -u

APP_DIR="$HOME/Documents/PhotoDermato"
LOG_FILE="$APP_DIR/photodermato_launch.log"

show_error() {
    osascript -e "display alert \"PhotoDermato\" message \"$1\" as critical" >/dev/null 2>&1
}

if [ ! -f "$APP_DIR/.venv/bin/activate" ]; then
    show_error "Environnement introuvable dans ~/Documents/PhotoDermato. Vérifiez que l'application y est bien installée (dossier .venv manquant)."
    exit 1
fi

cd "$APP_DIR" || {
    show_error "Le dossier ~/Documents/PhotoDermato est introuvable."
    exit 1
}

# shellcheck disable=SC1091
source "$APP_DIR/.venv/bin/activate"

photodermato --config config.json >> "$LOG_FILE" 2>&1
STATUS=$?

if [ $STATUS -ne 0 ]; then
    show_error "L'application s'est arrêtée avec une erreur. Consultez le fichier photodermato_launch.log dans le dossier PhotoDermato pour plus de détails."
fi
