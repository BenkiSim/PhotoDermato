#!/bin/bash
# Lanceur cliquable pour PhotoDermato.
#
# Ce script suppose que l'application a été installée dans
# ~/Documents/PhotoDermato avec un environnement virtuel dans
# ~/Documents/PhotoDermato/.venv (installation standard suivie jusqu'ici).
# Si votre installation se trouve ailleurs, changez la ligne APP_DIR
# ci-dessous.
#
# On appelle l'exécutable du venv par son chemin complet plutôt que de
# faire "source .venv/bin/activate" : une app lancée depuis le Finder
# n'a pas le même environnement qu'un terminal, et le PATH mis à jour
# par l'activation n'est pas toujours pris en compte pour trouver la
# commande ensuite.

set -u

APP_DIR="$HOME/Documents/PhotoDermato"
LOG_FILE="$APP_DIR/photodermato_launch.log"
PHOTODERMATO_BIN="$APP_DIR/.venv/bin/photodermato"

show_error() {
    osascript -e "display alert \"PhotoDermato\" message \"$1\" as critical" >/dev/null 2>&1
}

if [ ! -x "$PHOTODERMATO_BIN" ]; then
    show_error "Application introuvable dans ~/Documents/PhotoDermato/.venv/bin. Vérifiez que l'environnement virtuel y est bien installé."
    exit 1
fi

cd "$APP_DIR" || {
    show_error "Le dossier ~/Documents/PhotoDermato est introuvable."
    exit 1
}

"$PHOTODERMATO_BIN" --config config.json >> "$LOG_FILE" 2>&1
STATUS=$?

if [ $STATUS -ne 0 ]; then
    show_error "L'application s'est arrêtée avec une erreur. Consultez le fichier photodermato_launch.log dans le dossier PhotoDermato pour plus de détails."
fi
