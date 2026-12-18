#!/usr/bin/env python3
"""Envoie un e-mail avec la configuration SMTP de l'application (.env).

Usage : python3 notify.py <chemin .env> "<objet>"   (corps du message sur l'entrée standard)

Destinataires, dans cet ordre : BACKUP_ALERT_EMAIL, sinon ADMIN_EMAIL, sinon SMTP_USER
(plusieurs adresses possibles, séparées par des virgules).
Bibliothèque standard uniquement : fonctionne avec le python3 du système, sans le venv.
"""
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path


def lire_env(chemin: str) -> dict:
    valeurs = {}
    for ligne in Path(chemin).read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        if ligne.startswith("export "):
            ligne = ligne[len("export "):]
        cle, val = ligne.split("=", 1)
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        valeurs[cle.strip()] = val
    return valeurs


def main() -> int:
    if len(sys.argv) != 3:
        print("usage : notify.py <.env> <objet>  (corps sur stdin)", file=sys.stderr)
        return 2
    env = lire_env(sys.argv[1])
    objet = sys.argv[2]
    # systemd lance sans locale : on lit en octets et on décode UTF-8 nous-mêmes.
    corps = sys.stdin.buffer.read().decode("utf-8", "replace")

    hote = env.get("SMTP_HOST") or "smtp.gmail.com"
    port = int(env.get("SMTP_PORT") or "587")
    user = env.get("SMTP_USER") or ""
    mdp = env.get("SMTP_PASSWORD") or ""
    expediteur = env.get("SMTP_FROM") or user
    dest_brut = env.get("BACKUP_ALERT_EMAIL") or env.get("ADMIN_EMAIL") or user
    destinataires = [a.strip() for a in dest_brut.split(",") if a.strip()]

    if not user or not mdp or not destinataires:
        print("notify.py : SMTP_USER / SMTP_PASSWORD / destinataire manquant dans .env", file=sys.stderr)
        return 1

    msg = EmailMessage()
    msg["Subject"] = objet
    msg["From"] = expediteur
    msg["To"] = ", ".join(destinataires)
    msg.set_content(corps)

    if port == 465:
        with smtplib.SMTP_SSL(hote, port, timeout=30) as srv:
            srv.login(user, mdp)
            srv.send_message(msg)
    else:
        with smtplib.SMTP(hote, port, timeout=30) as srv:
            srv.ehlo()
            srv.starttls()
            srv.ehlo()
            srv.login(user, mdp)
            srv.send_message(msg)
    print(f"notify.py : e-mail envoyé à {len(destinataires)} destinataire(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
