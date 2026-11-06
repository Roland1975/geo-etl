#!/bin/bash
# tools/watch_patches_tuxedo1.sh
# VERSION ID: 04
#
# ==============================================================================
# [TOOL-DEVEX-01] PONT AUTOMATIQUE TUXEDO1 (Vivaldi) -> TUXEDO2 (192.168.129.20)
# Surveille ~/Downloads sur tuxedo1 pour tout fichier YYYYMMDDTHHMMSS_patches_bundle.zip
# et le transfère immédiatement via clé SSH vers tmp/sessions/<id>/bundles/ sur tuxedo2.
#
# Lancement recommandé au premier plan (visibilité complète en direct) sur tuxedo1 :
#   ./tools/watch_patches_tuxedo1.sh
# Alternative en tâche de fond :
#   nohup ./tools/watch_patches_tuxedo1.sh >/dev/null 2>&1 &
# ==============================================================================

WATCH_DIR="${WATCH_DIR:-$HOME/Downloads}"
SYNCED_DIR="${SYNCED_DIR:-$WATCH_DIR/synced_patches}"
REMOTE_HOST="${REMOTE_HOST:-roland@192.168.129.20}"
REMOTE_DIR="${REMOTE_DIR:-/home/roland/Projets/geo-etl/tmp}"
LOCAL_TMP_DIR="${LOCAL_TMP_DIR:-/home/roland/Projets/geo-etl/tmp}"
DEFAULT_SESS="7cf02118314001d7"

sync_bundles_once() {
    shopt -s nullglob
    for f in "$WATCH_DIR"/[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]_patches_bundle.zip; do
        fname=$(basename "$f")
        mkdir -p "$SYNCED_DIR"
        remote_sess=$(ssh -o BatchMode=yes -o ConnectTimeout=2 "$REMOTE_HOST" "cat '$REMOTE_DIR/.active_session' 2>/dev/null | tr -d '[:space:]'" 2>/dev/null || true)
        if [ -n "$remote_sess" ] || ssh -o BatchMode=yes -o ConnectTimeout=2 "$REMOTE_HOST" "mkdir -p '$REMOTE_DIR'" 2>/dev/null; then
            sess_id="${remote_sess:-$DEFAULT_SESS}"
            target_dir="${REMOTE_DIR}/sessions/${sess_id}/bundles"
            ssh -o BatchMode=yes -o ConnectTimeout=2 "$REMOTE_HOST" "mkdir -p '$target_dir'" 2>/dev/null
            rsync -az "$f" "${REMOTE_HOST}:${target_dir}/${fname}" && mv "$f" "$SYNCED_DIR/$fname"
            echo "✅ [$(date +%H:%M:%S)] Transféré vers ${REMOTE_HOST}:${target_dir}/${fname}"
        elif [ -d "$LOCAL_TMP_DIR" ]; then
            sess_id=$(cat "$LOCAL_TMP_DIR/.active_session" 2>/dev/null | tr -d '[:space:]' || true)
            sess_id="${sess_id:-$DEFAULT_SESS}"
            target_dir="${LOCAL_TMP_DIR}/sessions/${sess_id}/bundles"
            mkdir -p "$target_dir"
            cp -u "$f" "$target_dir/$fname" && mv "$f" "$SYNCED_DIR/$fname"
            echo "✅ [$(date +%H:%M:%S)] Déplacé localement vers ${target_dir}/${fname}"
        fi
    done
}

if [ "${1:-}" = "--once" ]; then
    sync_bundles_once
    exit 0
fi

echo "🔭 Surveillance de $WATCH_DIR pour *_patches_bundle.zip -> ${REMOTE_HOST}:${REMOTE_DIR}/sessions/<id>/bundles/..."
while true; do
    sync_bundles_once
    sleep 2
done
