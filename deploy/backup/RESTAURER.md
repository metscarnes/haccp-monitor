# Restaurer une sauvegarde HACCP Monitor

Toutes les commandes se tapent **sur le serveur** (`ssh debian@57.131.165.177`).

## Où sont les sauvegardes ?

| Endroit | Dossier | Combien |
|---|---|---|
| Sur le serveur | `~/haccp-backups-local/<AAAA-MM-JJ_HHhMM>/` | 14 dernières nuits |
| Google Drive — base + réglages | `haccp-backups/<AAAA-MM-JJ_HHhMM>/` | 30 dernières nuits |
| Google Drive — photos, factures… | `haccp-backups/fichiers/` (état de la dernière nuit) | toujours à jour |
| Google Drive — fichiers supprimés ou remplacés | `haccp-backups/fichiers-anciens/<date>/` | 30 nuits |
| OVH (machine entière) | espace client OVH → VPS → Sauvegarde automatique | 1 seul jour |

Chaque sauvegarde **sur le serveur** contient :
- `haccp.db` : la base de données complète ;
- `photos/`, `exports/`, `rapports/`, `documents_factures/` ;
- `config/` : le réglage de l'imprimante et les polices des étiquettes ;
- `env.backup.gpg` : les mots de passe de l'application, chiffrés ;
- `MANIFEST.txt` : le résumé du contenu.

Sur **Google Drive**, le dossier daté ne contient que 4 fichiers : `haccp.db.gz` (base compressée), `env.backup.gpg`, `config.tar.gz` (imprimante, polices, extraction xlsx) et `MANIFEST.txt`. Les photos et factures sont dans `fichiers/`. Google Drive est très lent pour créer des fichiers : on n'envoie chaque nuit que les nouveaux.

## 1. Lister les sauvegardes disponibles

```bash
ls ~/haccp-backups-local/
cat ~/haccp-backups-local/historique.tsv | tail -20
rclone lsf gdrive:haccp-backups --dirs-only | sort | tail -30
```

## 2. Remettre la base d'une date donnée

Remplace `2026-12-20_02h00` par la date voulue. La base actuelle est d'abord mise de côté (`haccp.db.avant-restauration`), on peut donc revenir en arrière.

```bash
D=2026-12-20_02h00
sudo systemctl stop haccp-backend
cp ~/haccp-monitor/haccp.db ~/haccp-monitor/haccp.db.avant-restauration
# Depuis le serveur :
cp ~/haccp-backups-local/$D/haccp.db ~/haccp-monitor/haccp.db
# … ou, si elle n'est plus sur le serveur, depuis Google Drive :
# rclone copy gdrive:haccp-backups/$D/haccp.db.gz /tmp/ && gunzip -c /tmp/haccp.db.gz > ~/haccp-monitor/haccp.db
rm -f ~/haccp-monitor/haccp.db-wal ~/haccp-monitor/haccp.db-shm
sudo systemctl start haccp-backend
```

## 3. Récupérer un seul fichier (photo, facture…)

```bash
ls ~/haccp-backups-local/2026-12-20_02h00/photos/
cp ~/haccp-backups-local/2026-12-20_02h00/photos/<fichier> ~/haccp-monitor/data/photos/
```

Depuis Google Drive :

```bash
rclone copy gdrive:haccp-backups/fichiers/photos/<fichier> ~/haccp-monitor/data/photos/
# ancienne version d'un fichier remplacé ou supprimé :
rclone lsf -R gdrive:haccp-backups/fichiers-anciens/ | grep <nom>
```

## 4. Récupérer les mots de passe (`.env`)

Il faut la **phrase secrète**, celle notée hors du serveur (gestionnaire de mots de passe ou papier). Depuis Google Drive, récupérer d'abord le fichier : `rclone copy gdrive:haccp-backups/<date>/env.backup.gpg ~/`.

```bash
gpg --decrypt ~/haccp-backups-local/2026-12-20_02h00/env.backup.gpg > ~/haccp-monitor/.env
```

## 5. Contrôler une sauvegarde

```bash
sqlite3 ~/haccp-backups-local/2026-12-20_02h00/haccp.db "PRAGMA integrity_check;"   # doit afficher : ok
cat ~/haccp-backups-local/2026-12-20_02h00/MANIFEST.txt
```

## Lancer une sauvegarde ou un contrôle à la main

```bash
sudo systemctl start haccp-backup.service          # sauvegarde complète
sudo tail -30 /var/log/haccp-backup.log            # résultat
sudo systemctl start haccp-backup-check.service    # contrôle (+ e-mail si problème)
/bin/bash ~/haccp-monitor/deploy/backup/haccp-backup-check.sh --recap   # récap par e-mail tout de suite
```
