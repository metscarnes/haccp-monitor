#!/usr/bin/env bash
# =============================================================================
# HACCP Monitor — contrôle quotidien des sauvegardes (v2, 18/12/2026)
#
# Lancé chaque matin par haccp-backup-check.timer (user debian).
#   - Si la dernière sauvegarde Google Drive réussie a plus de MAX_HEURES :
#     e-mail d'alerte (couvre le cas où le script de nuit n'a même pas pu prévenir).
#   - Le lundi (ou avec --recap) : récapitulatif des 7 dernières nuits, même si tout va bien.
# =============================================================================
set -uo pipefail

APP_DIR="${APP_DIR:-/home/debian/haccp-monitor}"
DATA_DIR="$APP_DIR/data"
RCLONE_CONFIG="${RCLONE_CONFIG:-/home/debian/.config/rclone/rclone.conf}"
RCLONE_DEST="${RCLONE_DEST:-gdrive:haccp-backups}"
LOCAL_ROOT="${LOCAL_ROOT:-/home/debian/haccp-backups-local}"
HISTORY="$LOCAL_ROOT/historique.tsv"
LOG_FILE="${LOG_FILE:-/var/log/haccp-backup.log}"
NOTIFY_PY="$(dirname "$(readlink -f "$0")")/notify.py"
MAX_HEURES="${MAX_HEURES:-26}"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] [contrôle] $*" | tee -a "$LOG_FILE"; }
envoyer_mail() {  # $1 = objet, corps sur stdin
  python3 "$NOTIFY_PY" "$APP_DIR/.env" "$1" >> "$LOG_FILE" 2>&1 || log "!! envoi de l'e-mail impossible"
}

# --- Âge de la dernière sauvegarde Google Drive réussie ---------------------------------
if [ -f "$DATA_DIR/last_backup.txt" ] && derniere_ts="$(date -d "$(cat "$DATA_DIR/last_backup.txt")" +%s 2>/dev/null)"; then
  age_h=$(( ( $(date +%s) - derniere_ts ) / 3600 ))
  derniere_txt="$(date -d "@$derniere_ts" '+%d/%m/%Y à %Hh%M')"
else
  age_h=99999
  derniere_txt="une date inconnue"
fi

# --- Résumé des 7 dernières nuits ------------------------------------------------------------
resume_nuits() {
  if [ ! -s "$HISTORY" ]; then
    echo "  (aucun historique pour l'instant)"
    return
  fi
  local noms=(x Lun Mar Mer Jeu Ven Sam Dim)
  tail -n 7 "$HISTORY" | while IFS=$'\t' read -r quand statut local detail; do
    if n="$(date -d "${quand%_*}" '+%u' 2>/dev/null)"; then
      jour="${noms[$n]} $(date -d "${quand%_*}" '+%d/%m')"
    else
      jour="$quand"
    fi
    if [ "$statut" = "OK" ]; then
      echo "  ✅ $jour — $detail"
    else
      echo "  ❌ $jour — $detail (copie serveur : $local)"
    fi
  done
}
nb_ok="$( [ -s "$HISTORY" ] && tail -n 7 "$HISTORY" | awk -F'\t' '$2=="OK"' | wc -l || echo 0)"
nb_total="$( [ -s "$HISTORY" ] && tail -n 7 "$HISTORY" | wc -l || echo 0)"

etat_stockage() {
  nb_local="$(ls -1d "$LOCAL_ROOT"/20??-??-??_??h?? 2>/dev/null | wc -l)"
  taille_local="$(du -sh "$LOCAL_ROOT" 2>/dev/null | cut -f1)"
  libre_serveur="$(df -Ph "$LOCAL_ROOT" 2>/dev/null | awk 'NR==2 {print $4}')"
  echo "Sur le serveur : $nb_local sauvegardes ($taille_local) — place libre : $libre_serveur"
  nb_drive="$(timeout 2m rclone --config "$RCLONE_CONFIG" lsf "$RCLONE_DEST" --dirs-only 2>/dev/null \
              | grep -cE '^[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}h[0-9]{2}/$')"
  libre_drive="$(timeout 2m rclone --config "$RCLONE_CONFIG" about gdrive: 2>/dev/null | awk -F': *' '/^Free/ {print $2}')"
  echo "Sur Google Drive : ${nb_drive:-?} dossiers de sauvegarde — place libre : ${libre_drive:-?}"
}

# --- Alerte si trop ancienne ----------------------------------------------------------------
alerte="non"
if [ "$age_h" -gt "$MAX_HEURES" ]; then
  alerte="oui"
  log "ALERTE : dernière sauvegarde Google Drive réussie il y a ${age_h} h ($derniere_txt)"
  envoyer_mail "🚨 HACCP Monitor — aucune sauvegarde réussie depuis $derniere_txt" <<EOF
Aucune sauvegarde complète (serveur + Google Drive) n'a réussi depuis $derniere_txt.

7 dernières nuits :
$(resume_nuits)

$(etat_stockage)

Les données de l'application ne sont pas touchées : c'est la copie de secours qui manque.
Journal détaillé sur le serveur : $LOG_FILE
EOF
fi

# --- Récapitulatif du lundi ------------------------------------------------------------------
if [ "$(date +%u)" = "1" ] || [ "${1:-}" = "--recap" ]; then
  if [ "$alerte" = "oui" ] || [ "$nb_ok" != "$nb_total" ] || [ "$nb_total" = "0" ]; then
    icone="⚠️"
  else
    icone="✅"
  fi
  log "Récapitulatif hebdomadaire : $nb_ok/$nb_total OK"
  envoyer_mail "$icone HACCP Monitor — sauvegardes de la semaine : $nb_ok/$nb_total OK" <<EOF
Récapitulatif des sauvegardes de la semaine.

$(resume_nuits)

$(etat_stockage)
Dernière sauvegarde Google Drive réussie : $derniere_txt

Rien à faire si toutes les lignes sont ✅.
Si cet e-mail n'arrive pas un lundi, le serveur ou l'envoi d'e-mails a un problème : à vérifier.
EOF
fi

[ "$alerte" = "non" ] && log "OK : dernière sauvegarde réussie il y a ${age_h} h"
exit 0
