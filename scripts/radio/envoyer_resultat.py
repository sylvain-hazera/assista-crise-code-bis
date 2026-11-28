#!/usr/bin/env python3
"""Envoie le résultat d'un calcul par mail, pièces jointes comprises.

Réutilise le compte d'envoi et le destinataire de /home/sylvain/scripts/send-cert-mail.py (le
mail des certificats) : ni adresse ni identifiant dans le dépôt.
    envoyer_resultat.py "Sujet" corps.txt [pièce jointe…]
"""
import importlib.util
import mimetypes
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage

AIDE = os.environ.get("AIDE_MAIL", "/home/sylvain/scripts/send-cert-mail.py")


def main():
    sujet, corps, *pieces = sys.argv[1:]
    spec = importlib.util.spec_from_file_location("aide_mail", AIDE)
    aide = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(aide)
    creds = aide.charger_creds()
    msg = EmailMessage()
    msg["Subject"] = sujet
    msg["From"] = creds["EMAIL_HOST_USER"]
    msg["To"] = aide.TO_ADDRESS
    with open(corps, encoding="utf-8") as h:
        msg.set_content(h.read())
    for p in pieces:
        if not os.path.exists(p):
            continue
        type_, _ = mimetypes.guess_type(p)
        principal, secondaire = (type_ or "application/octet-stream").split("/", 1)
        with open(p, "rb") as h:
            msg.add_attachment(h.read(), maintype=principal, subtype=secondaire, filename=os.path.basename(p))
    with smtplib.SMTP_SSL(creds["EMAIL_HOST"], int(creds["EMAIL_PORT"]), context=ssl.create_default_context()) as s:
        s.login(creds["EMAIL_HOST_USER"], creds["EMAIL_HOST_PASSWORD"])
        s.send_message(msg)


if __name__ == "__main__":
    main()
