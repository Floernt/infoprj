# -*- coding: utf-8 -*-
"""Télécharge les numéros du Moniteur belge et les rend en texte.

Une journée incomplète ne doit jamais paraître complète : seul un 404 la clôt.
Tout autre échec est signalé par SourceIndisponible : après trois essais pour un
téléchargement (réseau, page d'erreur, PDF tronqué), tout de suite pour la
conversion d'un PDF bien reçu (échec, délai, texte vide ou illisible).

Le Moniteur coupe la connexion de certaines machines de GitHub : « Voies » demande alors
le même numéro au relais d'infoprj.be.
"""
from __future__ import annotations

import http.client
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path

URL = "https://www.ejustice.just.fgov.be/mopdf/{jour:%Y/%m/%d}_{edition}.pdf"
RELAIS = "https://alerte.infoprj.be/moniteur/{numero}"
# Générique à dessein : ni nom, ni adresse, ni site.
AGENT = "Mozilla/5.0 (compatible; lecture-moniteur/1.0)"
ESSAIS = 3
ENTRE_ESSAIS = 30
ENTRE_REQUETES = 2
DELAI_CONVERSION = 300
# pdftotext laisse parfois des octets invalides : tolérés jusqu'à 1 % des caractères.
PART_ILLISIBLE = 0.01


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


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """Le jeton ne doit pas suivre une redirection vers un autre site."""

    def redirect_request(self, *args):
        return None


_ouvrir_relais = urllib.request.build_opener(_SansRedirection).open


def telecharger_par_relais(url: str, jeton: str) -> bytes | None:
    """Même contrat que « telecharger ». Un 404 ne vaut « pas de numéro » que si le relais dit le tenir du Moniteur."""
    a, m, j, edition = re.fullmatch(r".*/(\d{4})/(\d\d)/(\d\d)_(\d+)\.pdf", url).groups()
    requete = urllib.request.Request(RELAIS.format(numero=f"{a}-{m}-{j}_{edition}"),
                                     headers={"User-Agent": AGENT, "Authorization": f"Bearer {jeton}"})
    try:
        with _ouvrir_relais(requete, timeout=120) as reponse:
            return reponse.read()
    except urllib.error.HTTPError as erreur:
        if erreur.code == 404 and erreur.headers.get("X-Moniteur") == "absent":
            return None
        raise
    except http.client.HTTPException as erreur:
        raise OSError(f"réponse incomplète : {erreur!r}") from erreur


class Voies:
    """« ouvrir » à deux voies : le Moniteur, puis le relais. La dernière qui a répondu est essayée la première."""

    def __init__(self, jeton: str):
        # Un jeton mal collé serait cité en clair par l'erreur de http.client.
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", jeton):
            raise ValueError("jeton du relais mal formé")
        self._voies = [("direct", telecharger), ("relais", lambda url: telecharger_par_relais(url, jeton))]
        self.par_relais = 0  # numéros reçus du relais
        self.panne_relais: str | None = None  # motif, si le relais n'a pas répondu en dernier lieu

    def __call__(self, url: str) -> bytes | None:
        erreurs = {}
        for nom, ouvrir in tuple(self._voies):
            try:
                contenu = ouvrir(url)
                if contenu is not None:
                    _verifier_pdf(contenu)
            except (OSError, ValueError) as erreur:
                erreurs[nom] = erreur
                if nom == "relais":
                    code = getattr(erreur, "code", None)
                    self.panne_relais = f"HTTP {code}" if code else type(erreur).__name__
                continue
            if nom == "relais":
                self.panne_relais = None
                self.par_relais += contenu is not None
            self._voies.sort(key=lambda voie: voie[0] != nom)
            return contenu
        raise erreurs["direct"]


def _decoder(octets: bytes) -> str:
    """UTF-8, chaque séquence invalide devenant « \ufffd » ; sauts de page et fins de ligne intacts."""
    texte = octets.decode("utf-8", errors="replace")
    if texte.count("\ufffd") > len(texte) * PART_ILLISIBLE:
        raise ValueError("texte illisible : trop d'octets invalides")
    return texte


def convertir(pdf: Path) -> str:
    """Texte du PDF, sauts de page et fins de ligne tels que pdftotext les écrit."""
    commande = ["pdftotext", "-raw", "-enc", "UTF-8", str(pdf), "-"]
    try:
        lu = subprocess.run(commande, capture_output=True, timeout=DELAI_CONVERSION)
    except subprocess.TimeoutExpired as erreur:
        raise OSError(f"pdftotext, plus de {DELAI_CONVERSION} secondes") from erreur
    if lu.returncode:
        raise OSError(f"pdftotext, code {lu.returncode} : {lu.stderr.decode(errors='replace')[:200]}")
    texte = _decoder(lu.stdout)
    if not texte.strip():
        raise ValueError("pdftotext n'a rendu aucun texte")
    return texte


def _verifier_pdf(contenu: bytes) -> None:
    if not contenu.startswith(b"%PDF") or b"%%EOF" not in contenu[-1024:]:
        raise ValueError("la réponse n'est pas un PDF complet")


def _lire_pdf(contenu: bytes) -> str:
    """Convertit le PDF par un fichier temporaire."""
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

    def demander(url: str) -> bytes | None:
        """Un PDF entier, ou None sur un 404 ; seul le téléchargement est retenté."""
        nonlocal deja_demande
        for essai in range(1, ESSAIS + 1):
            if essai > 1:
                attendre(ENTRE_ESSAIS)
            elif deja_demande:
                attendre(ENTRE_REQUETES)
            deja_demande = True
            try:
                contenu = ouvrir(url)
                if contenu is not None:
                    _verifier_pdf(contenu)
                return contenu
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
            en_cache = fichier is not None and fichier.is_file()
            try:
                if en_cache:
                    texte = _decoder(fichier.read_bytes())
                else:
                    contenu = demander(URL.format(jour=jour, edition=edition))
                    if contenu is None:
                        break
                    texte = _lire_pdf(contenu)
            except (OSError, ValueError) as erreur:
                raise SourceIndisponible(jour, f"édition {edition}, {erreur}") from erreur
            if fichier and not en_cache:
                _garder(fichier, texte)
            yield jour, edition, texte
            edition += 1
        jour += timedelta(days=1)
