# -*- coding: utf-8 -*-
"""Réunit les avis en un dossier par société et calcule son état.

L'état n'est jamais enregistré : il dépend du jour où on le demande.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from scripts.reprises.avis import Avis, normaliser

CREATIONS = ("ouverture", "conversion")
# Un rejet de prorogation ne fixe une échéance que s'il en porte une.
FIXENT_ECHEANCE = (*CREATIONS, "prorogation", "rejet_prorogation")


RETRAIT = "retrait_faillite"
CHAMPS_AVIS = (
    "type", "publie", "edition", "pdf_page", "page", "reference", "jugement", "echeance", "procedure",
)
ETAT = "etat.json"
# Tranches de codes postaux : première valeur de chaque tranche, dans l'ordre.
PROVINCES = (
    (1000, "Bruxelles"), (1300, "Brabant wallon"), (1500, "Brabant flamand"), (2000, "Anvers"),
    (3000, "Brabant flamand"), (3500, "Limbourg"), (4000, "Liège"), (5000, "Namur"), (6000, "Hainaut"),
    (6600, "Luxembourg"), (7000, "Hainaut"), (8000, "Flandre occidentale"), (9000, "Flandre orientale"),
)


def est_fin(type_: str) -> bool:
    """Tout type « fin_… » est une fin, même celui qu'on n'a pas encore prévu."""
    return str(type_).startswith("fin_")


@dataclass
class Statut:
    etat: str  # en_cours, echeance_depassee, echeance_inconnue, vente_autorisee, terminee
    echeance: str | None
    jours: int | None  # jusqu'à l'échéance, tant que rien n'a clos le dossier
    fin: str | None  # type de l'avis qui a terminé la procédure


def province(cp: str) -> str:
    """Province d'un code postal belge, chaîne vide s'il n'en est pas un."""
    if not (len(cp) == 4 and cp.isdigit()):
        return ""
    return next((nom for debut, nom in reversed(PROVINCES) if int(cp) >= debut), "")


def lien_avis(a: dict) -> str:
    annee, mois, jour = a["publie"].split("-")
    return (f"https://www.ejustice.just.fgov.be/mopdf/{annee}/{mois}/{jour}_{a['edition']}.pdf"
            f"#page={a['pdf_page']}")


def _nouveau_dossier(bce: str) -> dict:
    return {
        "bce": bce, "nom": None, "forme": None, "tribunal": None, "activite": None,
        "adresse": {"rue": None, "cp": None, "commune": None, "province": None},
        "praticiens": [], "avis": [],
        "comptes": {"statut": "en_attente"}, "web": {"statut": "en_attente"},
    }


def _ajouter(d: dict, a: Avis) -> bool:
    """Ajoute l'avis à la chronologie ; False s'il y est déjà.

    Une autre échéance pour le même jugement est une correction : les deux avis restent.
    """
    cle = (a.type, a.jugement, a.procedure)
    connues = [x["echeance"] for x in d["avis"] if (x["type"], x["jugement"], x["procedure"]) == cle]
    if a.echeance in connues or (connues and not a.echeance):
        return False
    d["avis"].append({champ: getattr(a, champ) for champ in CHAMPS_AVIS} | ({"vise": a.vise} if a.vise else {}))
    d["avis"].sort(key=lambda x: (x["jugement"], x["publie"], x["edition"], x["reference"]))
    return True


def _avec_courriels(praticiens: list[dict], autres: list[dict]) -> list[dict]:
    """Les praticiens, avec l'adresse électronique qu'un autre avis donne au même nom."""
    connus = {normaliser(p["nom"]): p["courriel"] for p in autres if p.get("courriel")}
    return [p if p.get("courriel") or normaliser(p["nom"]) not in connus
            else {**p, "courriel": connus[normaliser(p["nom"])]} for p in praticiens]


def _identifier(d: dict, a: Avis) -> None:
    """Reporte ce que l'avis dit de la société, sans jamais effacer ce qui est connu.

    Un avis plus ancien que ceux du dossier ne fait que combler les vides.
    """
    dernier = d["avis"][-1]
    recent = (a.jugement, a.publie) >= (dernier["jugement"], dernier["publie"])
    for champ in ("nom", "forme", "tribunal", "activite", "praticiens"):
        valeur = getattr(a, champ)
        if champ == "praticiens" and valeur:
            valeur = _avec_courriels(valeur, d[champ]) if recent else _avec_courriels(d[champ], valeur) or valeur
            d[champ] = valeur
        elif valeur and (recent or not d[champ]):
            d[champ] = valeur
    # L'adresse change d'un bloc : pas de rue d'un siège avec le code postal d'un autre.
    adresse = d["adresse"]
    complete = a.rue and (recent or (not adresse["rue"] and a.cp == adresse["cp"]))
    if a.cp and (complete or not adresse["cp"]):
        adresse.update(rue=a.rue, cp=a.cp, commune=a.commune, province=province(a.cp))


def integrer(dossiers: dict[str, dict], avis: list[Avis], faillites: list[Avis] = ()) -> set[str]:
    """Verse les avis dans les dossiers et rend les numéros nouveaux ou modifiés.

    `avis` vient de lire_numero, `faillites` des fonctions « faillites » et « retraits » : une
    faillite ordinaire ou son retrait ne crée pas de dossier et ne dit rien de la société qu'on
    retienne.
    """
    modifies = set()
    # Les fins en dernier, pour que le résultat ne dépende pas de l'ordre de lecture.
    for a in sorted(avis, key=lambda a: (est_fin(a.type), a.publie, a.edition, a.reference)):
        d = dossiers.get(a.bce) or _nouveau_dossier(a.bce)
        if _ajouter(d, a):
            _identifier(d, a)
            dossiers[a.bce] = d
            modifies.add(a.bce)
    for a in faillites:
        if a.bce in dossiers and _ajouter(dossiers[a.bce], a):
            modifies.add(a.bce)
    return modifies


def rapportees(d: dict) -> list[dict]:
    """Faillites annulées par un retrait qui cite leur date.

    Une société peut être déclarée deux fois en faillite et une seule être rapportée : une
    faillite d'une autre date, même antérieure au retrait, compte toujours.
    """
    retraits = [a for a in d["avis"] if a["type"] == RETRAIT]
    return [a for a in d["avis"] if a["type"] == "fin_faillite"
            and any(a["jugement"] == r["vise"] < r["jugement"] for r in retraits)]


def _actuels(d: dict) -> list[dict]:
    """Avis qu'aucune ouverture ou conversion postérieure n'a dépassés, sans les faillites rapportées."""
    depuis = max((a["jugement"] for a in d["avis"] if a["type"] in CREATIONS), default="")
    annulees = rapportees(d)
    return [a for a in d["avis"] if a["jugement"] >= depuis and a not in annulees]


def qui_comptent(d: dict, *types: str) -> list[dict]:
    return [a for a in _actuels(d) if a["type"] in types]


def fins(d: dict) -> list[dict]:
    return [a for a in _actuels(d) if est_fin(a["type"])]


def avis_de_transfert(d: dict) -> list[dict]:
    """Avis qui parlent du transfert lui-même : ni une fin, ni le retrait d'une faillite."""
    return [a for a in d["avis"] if not est_fin(a["type"]) and a["type"] != RETRAIT]


def _echeance(d: dict) -> str | None:
    """Échéance du dernier avis qui la fixe ; None s'il n'en donne pas de lisible."""
    fixent = [a for a in qui_comptent(d, *FIXENT_ECHEANCE)
              if a["echeance"] or a["type"] != "rejet_prorogation"]
    if not fixent:
        return None
    # Pour un même jugement, l'échéance lisible passe avant, puis la dernière publication.
    dernier = max(fixent, key=lambda a: (
        a["jugement"], a["echeance"] is not None, a["publie"], a["edition"], a["reference"]))
    return dernier["echeance"]


def statut(d: dict, jour: date) -> Statut:
    echeance = _echeance(d)
    if closes := fins(d):
        return Statut("terminee", echeance, None, closes[0]["type"])
    if qui_comptent(d, "vente_autorisee"):
        return Statut("vente_autorisee", echeance, None, None)
    if not echeance:
        return Statut("echeance_inconnue", None, None, None)
    jours = (date.fromisoformat(echeance) - jour).days
    return Statut("echeance_depassee" if jours < 0 else "en_cours", echeance, jours, None)


def est_nouveau(d: dict, jour: date) -> bool:
    premier = date.fromisoformat(min(a["publie"] for a in avis_de_transfert(d) or d["avis"]))
    return 0 <= (jour - premier).days <= 7 and statut(d, jour).etat == "en_cours"


def publiable(d: dict) -> bool:
    """Au moins un avis de transfert que le lecteur peut retrouver au Moniteur."""
    return any(a["edition"] and a["pdf_page"] for a in avis_de_transfert(d))


def a_retirer(d: dict, jour: date) -> bool:
    """Douze mois après la fin, l'autorisation de vente ou, à défaut, l'échéance."""
    if closes := fins(d):
        depuis = closes[0]["publie"]
    elif ventes := qui_comptent(d, "vente_autorisee"):
        depuis = ventes[0]["jugement"]
    else:
        depuis = statut(d, jour).echeance or max(a["publie"] for a in d["avis"])
    depuis = date.fromisoformat(depuis)
    # Un 29 février n'a pas d'anniversaire : le 28 en tient lieu.
    limite = depuis.replace(year=depuis.year + 1, day=28 if (depuis.month, depuis.day) == (2, 29) else depuis.day)
    return jour > limite


def lies(dossiers: dict) -> dict[str, list[str]]:
    """Pour chaque dossier qui en a, les autres dossiers au même siège."""
    sieges: dict[tuple[str, str], list[str]] = {}
    for bce, d in sorted(dossiers.items()):
        adresse = d["adresse"]
        if adresse["cp"] and adresse["rue"]:
            sieges.setdefault((adresse["cp"], normaliser(adresse["rue"])), []).append(bce)
    return {bce: [autre for autre in groupe if autre != bce]
            for groupe in sieges.values() if len(groupe) > 1 for bce in groupe}


def charger(rep: Path) -> dict[str, dict]:
    dossiers = {}
    for chemin in sorted(rep.glob("*.json")):
        if chemin.name == ETAT:
            continue
        try:
            d = json.loads(chemin.read_text(encoding="utf-8"))
            dossiers[d["bce"]] = d
        except (OSError, ValueError, KeyError, TypeError) as erreur:
            print(f"Dossier illisible, ignoré : {chemin.name} ({type(erreur).__name__})", file=sys.stderr)
    return dossiers


def _ecrire(chemin: Path, contenu: dict) -> None:
    """Fichier temporaire puis renommage : jamais de JSON à moitié écrit."""
    temporaire = chemin.with_suffix(".tmp")
    texte = json.dumps(contenu, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporaire.write_text(texte, encoding="utf-8", newline="\n")
    os.replace(temporaire, chemin)


def enregistrer(rep: Path, dossiers: dict[str, dict], etat: dict) -> None:
    rep.mkdir(parents=True, exist_ok=True)
    for bce, d in dossiers.items():
        _ecrire(rep / f"{bce.replace('.', '')}.json", d)
    _ecrire(rep / ETAT, etat)
