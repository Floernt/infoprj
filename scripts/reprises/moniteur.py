# -*- coding: utf-8 -*-
"""Télécharge les numéros du Moniteur belge et les rend en texte.

Une journée incomplète ne doit jamais paraître complète : seul un 404 la clôt.
Tout autre échec (réseau, page d'erreur, PDF tronqué, conversion vide) est
retenté, puis signalé par SourceIndisponible.
"""
from __future__ import annotations

import http.client
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path

URL = "https://www.ejustice.just.fgov.be/mopdf/{jour:%Y/%m/%d}_{edition}.pdf"
# Générique à dessein : ni nom, ni adresse, ni site.
AGENT = "Mozilla/5.0 (compatible; lecture-moniteur/1.0)"
ESSAIS = 3
ENTRE_ESSAIS = 30
ENTRE_REQUETES = 2


class SourceIndisponible(Exception):
    """Le Moniteur n'a pas pu être lu pour « jour » : ce jour reste à relire."""

    def __init__(self, jour: date, motif: str):
        super().__init__(f"Moniteur du {jour:%d/%m/%Y} illisible : {motif}")
        self.jour = jour


def telecharger(url: str) -> bytes | None:
    """Contenu de l'adresse ; None sur un 404 ; OSError pour tout autre échec."""
    requete = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(requete, timeout=120) as reponse:
            return reponse.read()
    except urllib.error.HTTPError as erreur:
        if erreur.code == 404:
            return None
        raise
    except http.client.HTTPException as erreur:  # réponse coupée en route
        raise OSError(f"réponse incomplète : {erreur!r}") from erreur


def convertir(pdf: Path) -> str:
    """Texte du PDF, sauts de page et fins de ligne tels que pdftotext les écrit."""
    lu = subprocess.run(["pdftotext", "-raw", "-enc", "UTF-8", str(pdf), "-"], capture_output=True)
    if lu.returncode:
        raise OSError(f"pdftotext, code {lu.returncode} : {lu.stderr.decode(errors='replace')[:200]}")
    texte = lu.stdout.decode("utf-8")
    if not texte.strip():
        raise ValueError("pdftotext n'a rendu aucun texte")
    return texte


def _lire_pdf(contenu: bytes) -> str:
    """Vérifie que la réponse est un PDF entier, puis le convertit par un fichier temporaire."""
    if not contenu.startswith(b"%PDF") or b"%%EOF" not in contenu[-1024:]:
        raise ValueError("la réponse n'est pas un PDF complet")
    with tempfile.TemporaryDirectory() as dossier:
        chemin = Path(dossier) / "numero.pdf"
        chemin.write_bytes(contenu)
        return convertir(chemin)


def _garder(fichier: Path, texte: str) -> None:
    """Écrit à côté puis renomme : le cache ne contient jamais de fichier partiel."""
    fichier.parent.mkdir(parents=True, exist_ok=True)
    provisoire = fichier.with_suffix(".tmp")
    provisoire.write_bytes(texte.encode("utf-8"))
    os.replace(provisoire, fichier)


def numeros(
    du: date, au: date, cache: Path | None = None,
    ouvrir: Callable[[str], bytes | None] = telecharger,
    attendre: Callable[[float], None] = time.sleep,
) -> Iterator[tuple[date, int, str]]:
    """(jour, édition, texte) des numéros parus du « du » au « au » inclus, en semaine.

    « ouvrir » a le contrat de « telecharger ». Un numéro présent dans le cache
    n'est pas redemandé ; l'édition suivante l'est toujours, car le cache ne dit
    pas si la journée est complète. Les 404 ne sont pas mémorisés.
    """
    deja_demande = False

    def demander(url: str) -> str | None:
        nonlocal deja_demande
        for essai in range(1, ESSAIS + 1):
            if essai > 1:
                attendre(ENTRE_ESSAIS)
            elif deja_demande:
                attendre(ENTRE_REQUETES)
            deja_demande = True
            try:
                contenu = ouvrir(url)
                return None if contenu is None else _lire_pdf(contenu)
            except (OSError, ValueError):
                if essai == ESSAIS:
                    raise

    jour = du
    while jour <= au:
        edition = 1
        while jour.weekday() < 5:
            fichier = None
            if cache:
                fichier = cache / f"{jour}{'' if edition == 1 else f'_{edition}'}.txt"
            if fichier and fichier.is_file():
                texte = fichier.read_bytes().decode("utf-8")
            else:
                try:
                    texte = demander(URL.format(jour=jour, edition=edition))
                except (OSError, ValueError) as erreur:
                    raise SourceIndisponible(jour, f"édition {edition}, {erreur}") from erreur
                if texte is None:
                    break
                if fichier:
                    _garder(fichier, texte)
            yield jour, edition, texte
            edition += 1
        jour += timedelta(days=1)
