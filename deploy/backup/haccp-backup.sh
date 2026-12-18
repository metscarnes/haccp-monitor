#!/usr/bin/env bash
# =============================================================================
# HACCP Monitor — sauvegarde nocturne (v2, 18/12/2026)
#
# Lancé chaque nuit par haccp-backup.timer -> haccp-backup.service (user debian).
#   1. Copie de la base (VACUUM INTO) + contrôle d'intégrité
#   2. Photos / exports / rapports / factures (liens durs vers la nuit précédente :
#      un fichier inchangé ne prend pas de place en plus)
#   3. Polices perso, réglage imprimante, extraction xlsx
#   4. .env CHIFFRÉ (gpg AES256, phrase secrète dans ~/.config/haccp-backup/passphrase)
#   5. Copie locale gardée KEEP_LOCAL nuits dans ~/haccp-backups-local
#   6. Google Drive : gdrive:haccp-backups/<date>/ = base compressée + .env chiffré + config
#      (4 fichiers) ; photos/factures… en miroir dans gdrive:haccp-backups/fichiers/ (seuls
#      les nouveaux partent chaque nuit), anciennes versions dans fichiers-anciens/<date>/.
#      Tout est vérifié taille à taille après l'envoi.
#   7. Google Drive : on garde KEEP_DRIVE nuits (suppression définitive des plus vieilles)
#   8. Bilan : historique.tsv + data/last_backup.txt (si Drive OK) ; e-mail si échec
#
# Restauration : voir deploy/backup/RESTAURER.md
# =============================================================================
set -uo pipefail

APP_DIR="${APP_DIR:-/home/debian/haccp-monitor}"
DATA_DIR="$APP_DIR/data"
CONF_DIR="${CONF_DIR:-/home/debian/.config/haccp-backup}"
PASSPHRASE_FILE="$CONF_DIR/passphrase"
RCLONE_CONFIG="${RCLONE_CONFIG:-/home/debian/.config/rclone/rclone.conf}"
RCLONE_DEST="${RCLONE_DEST:-gdrive:haccp-backups}"
LOCAL_ROOT="${LOCAL_ROOT:-/home/debian/haccp-backups-local}"
HISTORY="$LOCAL_ROOT/historique.tsv"
LOG_FILE="${LOG_FILE:-/var/log/haccp-backup.log}"
NOTIFY_PY="$(dirname "$(readlink -f "$0")")/notify.py"
KEEP_LOCAL="${KEEP_LOCAL:-14}"
KEEP_DRIVE="${KEEP_DRIVE:-30}"
RCLONE_TIMEOUT="${RCLONE_TIMEOUT:-40m}"
MIN_FREE_MB="${MIN_FREE_MB:-2000}"
MIN_TABLES="${MIN_TABLES:-30}"

BACKUP_DATE="$(date '+%Y-%m-%d_%Hh%M')"
JOUR="$(date '+%d/%m/%Y')"
WORK="$LOCAL_ROOT/.en-cours-$BACKUP_DATE"
FINAL="$LOCAL_ROOT/$BACKUP_DATE"
ETAPE="démarrage"
LOCAL_OK="non"
FINI="non"

# --- Journal ------------------------------------------------------------------
# Garde le journal court : au-delà de 5 Mo on ne conserve que les 3000 dernières lignes.
if [ -f "$LOG_FILE" ] && [ "$(stat -c %s "$LOG_FILE" 2>/dev/null || echo 0)" -gt 5000000 ]; then
  tmp_log="$(mktemp)"
  tail -n 3000 "$LOG_FILE" > "$tmp_log" && cat "$tmp_log" > "$LOG_FILE"
  rm -f "$tmp_log"
fi
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

# --- Dernière sauvegarde Google Drive réussie (pour les messages) ----------------
derniere_reussite() {
  if [ -f "$DATA_DIR/last_backup.txt" ]; then
    date -d "$(cat "$DATA_DIR/last_backup.txt")" '+%d/%m/%Y à %Hh%M' 2>/dev/null || cat "$DATA_DIR/last_backup.txt"
  else
    echo "inconnue"
  fi
}

envoyer_mail() {  # $1 = objet, corps sur stdin
  if [ -f "$NOTIFY_PY" ] && [ -f "$APP_DIR/.env" ]; then
    python3 "$NOTIFY_PY" "$APP_DIR/.env" "$1" >> "$LOG_FILE" 2>&1 \
      || log "  !! envoi de l'e-mail impossible (voir ci-dessus)"
  else
    log "  !! notify.py ou .env introuvable : pas d'e-mail"
  fi
}

historique() {  # $1 = statut, $2 = détail
  mkdir -p "$LOCAL_ROOT"
  printf '%s\t%s\t%s\t%s\n' "$BACKUP_DATE" "$1" "$LOCAL_OK" "$2" >> "$HISTORY"
}

echouer() {  # $1 = message
  trap - TERM INT
  log "ÉCHEC à l'étape « $ETAPE » : $1"
  historique "ECHEC" "$ETAPE : $1"
  [ "$LOCAL_OK" = "non" ] && rm -rf "$WORK"
  envoyer_mail "⚠️ HACCP Monitor — sauvegarde du $JOUR en ÉCHEC" <<EOF
La sauvegarde de cette nuit ($BACKUP_DATE) a échoué.

Étape en échec : $ETAPE
Détail : $1

Copie sur le serveur : $( [ "$LOCAL_OK" = "oui" ] && echo "OK ($FINAL)" || echo "NON" )
Dernière sauvegarde Google Drive réussie : $(derniere_reussite)

Les données de l'application ne sont pas touchées : seule la copie de secours manque.
Journal détaillé sur le serveur : $LOG_FILE
EOF
  log "=== Backup terminé EN ÉCHEC : $BACKUP_DATE ==="
  exit 1
}

# Arrêt par systemd (délai dépassé) ou Ctrl+C : on prévient quand même.
trap 'echouer "sauvegarde interrompue (délai dépassé ou arrêt manuel)"' TERM INT
# Dossier de travail jamais laissé à moitié.
STAGE=""
trap '[ -n "$STAGE" ] && rm -rf "$STAGE"; [ "$FINI" = "oui" ] || { [ "$LOCAL_OK" = "non" ] && rm -rf "$WORK"; }' EXIT

log "=== Backup démarré : $BACKUP_DATE ==="

# --- 0. Vérifications préalables ---------------------------------------------------
ETAPE="vérifications"
mkdir -p "$LOCAL_ROOT" || echouer "impossible de créer $LOCAL_ROOT"
for outil in sqlite3 rsync gpg rclone python3 gzip tar; do
  command -v "$outil" >/dev/null 2>&1 || echouer "outil manquant : $outil"
done
[ -f "$APP_DIR/haccp.db" ] || echouer "base introuvable : $APP_DIR/haccp.db"
[ -s "$PASSPHRASE_FILE" ] || echouer "phrase secrète absente ($PASSPHRASE_FILE) : le .env ne sera pas envoyé en clair"
libre_mb="$(df -Pm "$LOCAL_ROOT" | awk 'NR==2 {print $4}')"
[ "${libre_mb:-0}" -ge "$MIN_FREE_MB" ] || echouer "place disque insuffisante sur le serveur (${libre_mb} Mo libres)"
# Restes de l'ancien script ou d'une nuit interrompue
rm -rf /tmp/haccp-backup-[0-9]* 2>/dev/null
find "$LOCAL_ROOT" -maxdepth 1 \( -name '.en-cours-*' -o -name '.envoi-*' \) -mmin +120 -exec rm -rf {} + 2>/dev/null
mkdir -p "$WORK" || echouer "impossible de créer $WORK"

# --- 1. Base de données --------------------------------------------------------------
ETAPE="copie de la base"
sqlite3 "$APP_DIR/haccp.db" "VACUUM INTO '$WORK/haccp.db'" 2>>"$LOG_FILE" || echouer "VACUUM INTO a échoué"
ETAPE="contrôle de la base"
integrite="$(sqlite3 "$WORK/haccp.db" 'PRAGMA integrity_check;' 2>&1 | head -1)"
[ "$integrite" = "ok" ] || echouer "base copiée abîmée : $integrite"
nb_tables="$(sqlite3 "$WORK/haccp.db" "SELECT count(*) FROM sqlite_master WHERE type='table';" 2>&1)"
[ "${nb_tables:-0}" -ge "$MIN_TABLES" ] 2>/dev/null || echouer "base copiée incomplète ($nb_tables tables)"
comptes=""
for t in releves receptions reception_lignes factures cuissons; do
  n="$(sqlite3 "$WORK/haccp.db" "SELECT count(*) FROM $t;" 2>/dev/null || echo '?')"
  comptes="$comptes $t=$n"
done
log "  -> haccp.db OK ($(du -h "$WORK/haccp.db" | cut -f1), $nb_tables tables,$comptes)"

# --- 2. Fichiers de l'application ------------------------------------------------------
ETAPE="copie des fichiers"
precedente="$(ls -1d "$LOCAL_ROOT"/20??-??-??_??h?? 2>/dev/null | sort | tail -1)"
for d in photos exports rapports documents_factures; do
  [ -d "$DATA_DIR/$d" ] || continue
  lien=()
  [ -n "$precedente" ] && [ -d "$precedente/$d" ] && lien=(--link-dest="$precedente/$d")
  rsync -a "${lien[@]}" "$DATA_DIR/$d/" "$WORK/$d/" 2>>"$LOG_FILE" || echouer "copie de $d"
  log "  -> $d OK ($(find "$WORK/$d" -type f | wc -l) fichiers)"
done
[ -e "$DATA_DIR/extraction_matiere_premiere.xlsx" ] && cp -p "$DATA_DIR/extraction_matiere_premiere.xlsx" "$WORK/"
mkdir -p "$WORK/config"
[ -e "$APP_DIR/printer_config.json" ] && cp -p "$APP_DIR/printer_config.json" "$WORK/config/"
if [ -d "$APP_DIR/static/fonts/custom" ]; then
  rsync -a "$APP_DIR/static/fonts/custom/" "$WORK/config/fonts-custom/" 2>>"$LOG_FILE" || echouer "copie des polices"
fi
log "  -> config OK (imprimante, polices)"

# --- 3. Mots de passe chiffrés ------------------------------------------------------------
ETAPE="chiffrement du .env"
gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$PASSPHRASE_FILE" \
    --symmetric --cipher-algo AES256 -o "$WORK/env.backup.gpg" "$APP_DIR/.env" 2>>"$LOG_FILE" \
  || echouer "gpg n'a pas pu chiffrer le .env"
log "  -> .env chiffré OK"

# --- 4. Copie locale -----------------------------------------------------------------------
ETAPE="copie sur le serveur"
{
  echo "sauvegarde=$BACKUP_DATE"
  echo "tables=$nb_tables"
  echo "comptes=$comptes"
  echo "fichiers=$(find "$WORK" -type f | wc -l)"
} > "$WORK/MANIFEST.txt"
mv "$WORK" "$FINAL" || echouer "impossible de renommer $WORK"
LOCAL_OK="oui"
log "  -> copie locale OK : $FINAL"
ls -1d "$LOCAL_ROOT"/20??-??-??_??h?? 2>/dev/null | sort | head -n -"$KEEP_LOCAL" | while read -r vieux; do
  rm -rf "$vieux" && log "  -> copie locale supprimée (plus de $KEEP_LOCAL nuits) : $(basename "$vieux")"
done

# --- 5. Google Drive ------------------------------------------------------------------------
# Google Drive est très lent pour CRÉER des fichiers (~20 fichiers/min constaté le 18/12/2026),
# quel que soit leur poids. On n'envoie donc chaque nuit QUE :
#   a) un dossier daté avec 4 fichiers : base compressée, .env chiffré, config, manifeste ;
#   b) les fichiers (photos, factures…) NOUVEAUX ou MODIFIÉS, dans un miroir unique
#      gdrive:haccp-backups/fichiers/ ; un fichier supprimé ou remplacé côté serveur n'est
#      pas perdu : il part dans fichiers-anciens/<date>/ (gardé KEEP_DRIVE nuits).
rc() { rclone --config "$RCLONE_CONFIG" "$@" --log-file="$LOG_FILE" --log-level=NOTICE; }
verifier_code() {  # $1 = code retour, $2 = quoi
  [ "$1" -eq 0 ] && return 0
  if grep -q "storageQuotaExceeded" <(tail -n 50 "$LOG_FILE"); then
    echouer "Google Drive refuse les fichiers ($2) : quota de stockage dépassé"
  fi
  [ "$1" -eq 124 ] && echouer "envoi trop long ($2), arrêté ; il reprendra où il s'est arrêté la nuit prochaine"
  echouer "rclone a échoué ($2, code $1)"
}

ETAPE="préparation de l'envoi"
STAGE="$LOCAL_ROOT/.envoi-$BACKUP_DATE"
rm -rf "$STAGE"; mkdir -p "$STAGE" || echouer "impossible de créer $STAGE"
gzip -c "$FINAL/haccp.db" > "$STAGE/haccp.db.gz" || echouer "compression de la base"
cp -p "$FINAL/env.backup.gpg" "$FINAL/MANIFEST.txt" "$STAGE/"
tar_liste=(config)
[ -e "$FINAL/extraction_matiere_premiere.xlsx" ] && tar_liste+=(extraction_matiere_premiere.xlsx)
tar -czf "$STAGE/config.tar.gz" -C "$FINAL" "${tar_liste[@]}" || echouer "archive config"

ETAPE="envoi de la base vers Google Drive"
log "Upload vers Google Drive : $RCLONE_DEST/$BACKUP_DATE ($(du -sh "$STAGE" | cut -f1))"
timeout 15m rclone --config "$RCLONE_CONFIG" copy "$STAGE/" "$RCLONE_DEST/$BACKUP_DATE/" \
    --transfers=4 --retries=3 --low-level-retries=5 --stats=0 --log-file="$LOG_FILE" --log-level=NOTICE
verifier_code $? "base"
timeout 5m rclone --config "$RCLONE_CONFIG" check "$STAGE/" "$RCLONE_DEST/$BACKUP_DATE/" \
    --one-way --size-only --log-file="$LOG_FILE" --log-level=NOTICE \
  || echouer "la base sur Google Drive ne correspond pas à la copie du serveur"
rm -rf "$STAGE"
log "  -> base sur Google Drive OK (vérifiée)"

ETAPE="envoi des fichiers vers Google Drive"
for d in photos exports rapports documents_factures; do
  [ -d "$FINAL/$d" ] || continue
  nb_local="$(find "$FINAL/$d" -type f | wc -l)"
  if [ "$nb_local" -eq 0 ]; then
    log "  !! $d vide côté serveur : miroir Drive NON touché (sécurité)"
    continue
  fi
  # --max-delete : refuse d'enlever plus de 200 fichiers d'un coup (sécurité si un dossier
  # est vidé par erreur) ; de toute façon les fichiers enlevés vont dans fichiers-anciens.
  timeout "$RCLONE_TIMEOUT" rclone --config "$RCLONE_CONFIG" sync "$FINAL/$d/" "$RCLONE_DEST/fichiers/$d/" \
      --backup-dir="$RCLONE_DEST/fichiers-anciens/$BACKUP_DATE/$d" --max-delete=200 --checksum \
      --transfers=4 --retries=3 --low-level-retries=5 --stats=0 --log-file="$LOG_FILE" --log-level=NOTICE
  verifier_code $? "$d"
  timeout 10m rclone --config "$RCLONE_CONFIG" check "$FINAL/$d/" "$RCLONE_DEST/fichiers/$d/" \
      --one-way --size-only --log-file="$LOG_FILE" --log-level=NOTICE \
    || echouer "les fichiers $d sur Google Drive ne correspondent pas à la copie du serveur"
  log "  -> $d sur Google Drive OK ($nb_local fichiers, vérifiés)"
done

ETAPE="ménage Google Drive"
purger_vieux() {  # $1 = dossier parent sur le Drive
  rclone --config "$RCLONE_CONFIG" lsf "$1" --dirs-only 2>/dev/null \
    | grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}h[0-9]{2}/$' | sort | head -n -"$KEEP_DRIVE" \
    | while read -r vieux; do
        vieux="${vieux%/}"
        [ "$vieux" = "$BACKUP_DATE" ] && continue
        if rc purge "$1/$vieux" --drive-use-trash=false; then
          log "  -> Drive : supprimé (plus de $KEEP_DRIVE nuits) : $1/$vieux"
        else
          log "  !! Drive : suppression impossible de $1/$vieux (on continue)"
        fi
      done
}
purger_vieux "$RCLONE_DEST"
purger_vieux "$RCLONE_DEST/fichiers-anciens"

# --- 6. Bilan --------------------------------------------------------------------------------
ETAPE="bilan"
date --iso-8601=seconds > "$DATA_DIR/last_backup.txt"
historique "OK" "$(du -sh "$FINAL" | cut -f1) en local, Drive vérifié"
FINI="oui"
trap - TERM INT
log "=== Backup terminé : $BACKUP_DATE ==="
exit 0
