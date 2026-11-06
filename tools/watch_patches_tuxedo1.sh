#!/bin/bash
# tools/watch_patches_tuxedo1.sh
# VERSION ID: 02
#
# ==============================================================================
# [TOOL-DEVEX-01] PONT AUTOMATIQUE TUXEDO1 (Vivaldi) -> TUXEDO2 (192.168.129.20)
# Surveille ~/Downloads sur tuxedo1 pour tout fichier YYYYMMDDTHHMMSS_patches_bundle.zip
# et le transfère immédiatement via clé SSH vers roland@192.168.129.20:/home/roland/Projets/geo-etl/tmp/
#
# Lancement en tâche de fond sur tuxedo1 :
#   nohup ./tools/watch_patches_tuxedo1.sh >/dev/null 2>&1 &
# Usage cron (toutes les minutes) :
#   * * * * * /home/roland/Projets/geo-etl/tools/watch_patches_tuxedo1.sh --once
# ==============================================================================

WATCH_DIR="${WATCH_DIR:-$HOME/Downloads}"
SYNCED_DIR="${SYNCED_DIR:-$WATCH_DIR/synced_patches}"
REMOTE_HOST="${REMOTE_HOST:-roland@192.168.129.20}"
REMOTE_DIR="${REMOTE_DIR:-/home/roland/Projets/geo-etl/tmp}"
LOCAL_TMP_DIR="${LOCAL_TMP_DIR:-/home/roland/Projets/geo-etl/tmp}"

sync_bundles_once() {
    shopt -s nullglob
    for f in "$WATCH_DIR"/[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]_patches_bundle.zip; do
        fname=$(basename "$f")
        mkdir -p "$SYNCED_DIR"
        if ssh -o BatchMode=yes -o ConnectTimeout=2 "$REMOTE_HOST" "mkdir -p '$REMOTE_DIR'" 2>/dev/null; then
            rsync -az "$f" "${REMOTE_HOST}:${REMOTE_DIR}/${fname}" && mv "$f" "$SYNCED_DIR/$fname"
            echo "✅ [$(date +%H:%M:%S)] Transféré vers ${REMOTE_HOST}:${REMOTE_DIR}/${fname}"
        elif [ -d "$LOCAL_TMP_DIR" ]; then
            cp -u "$f" "$LOCAL_TMP_DIR/$fname" && mv "$f" "$SYNCED_DIR/$fname"
            echo "✅ [$(date +%H:%M:%S)] Déplacé localement vers ${LOCAL_TMP_DIR}/${fname}"
        fi
    done
}

if [ "${1:-}" = "--once" ]; then
    sync_bundles_once
    exit 0
fi

echo "🔭 Surveillance de $WATCH_DIR pour *_patches_bundle.zip -> ${REMOTE_HOST}:${REMOTE_DIR}..."
while true; do
    sync_bundles_once
    sleep 2
done
