# -*- coding: utf-8 -*-
"""Lit les comptes annuels publiés à la Centrale des bilans de la BNB (webservice « authentic »).

Un chiffre faux sur une société nommée est le pire résultat : ce qui est absent ou douteux
vaut None, et toute réponse inattendue laisse le dossier en attente. Des dépôts, seules les
rubriques sont lues : ni administrateurs ni actionnaires. Les messages ne portent qu'un code
HTTP et un type d'erreur : ni clé, ni réponse.
"""
from __future__ import annotations

import http.client
import json
import re
import sys
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from datetime import date, timedelta
from difflib import SequenceMatcher

from scripts.reprises.avis import normaliser
from scripts.reprises.dossiers import province

BASE = "https://ws.cbso.nbb.be/authentic"
# Générique à dessein : ni nom, ni adresse, ni site.
AGENT = "Mozilla/5.0 (compatible; lecture-moniteur/1.0)"
JSON_REFERENCES = "application/json"
JSON_COMPTES = "application/x.jsonxbrl"
RESSEMBLANCE = 0.8
EXERCICES = 3
# Exercices les plus récents dont on tente la lecture : les anciens n'existent qu'en PDF.
TENTATIVES = 4
# Schémas des sociétés et associations (complet, abrégé, micro). Ni consolidés, ni banques
# et assureurs (autres rubriques), ni « autres documents » (-o), qui n'ont pas de comptes.
MODELES = re.compile(r"m(0[124578]|8[127])-[af](-p)?")
# Dépôts qui ne sont pas les comptes annuels statutaires (consolidés, « autres documents »,
# bilan social seul, entreprise immigrante) : ils ne comptent pour aucun exercice.
NON_STATUTAIRES = re.compile(r"m(12\d|13[56]|9\d)-.*|.*-o(-p)?")
# En deçà, une fin d'exercice déduite contredit une fin connue.
PROCHE = timedelta(days=31)
# La première rubrique présente l'emporte.
RUBRIQUES = {
    "bilan": ("20/58",), "fonds_propres": ("10/15",), "ca": ("70",), "marge_brute": ("9900",),
    "resultat": ("9904",), "etp": ("9087", "1003"),
}
CODES = {code for codes in RUBRIQUES.values() for code in codes}
MONTANT = re.compile(r"-?\d+(\.\d+)?")
# Codes de forme juridique de la BNB : (néerlandais, français).
FORMES_BNB = {
    "008": ("CVBA", "SCRL"), "011": ("VOF", "SNC"), "012": ("CommV", "SComm"), "013": ("CVA", "SCA"),
    "014": ("NV", "SA"), "015": ("BVBA", "SPRL"), "017": ("VZW", "ASBL"), "610": ("BV", "SRL"),
    "612": ("CommV", "SComm"), "706": ("CV", "SC"),
}
# Secteurs, dans l'ordre d'affichage, et leurs divisions NACE.
DIVISIONS = (
    ("Agriculture", ((1, 3),)),
    ("Industrie et énergie", ((5, 39),)),
    ("Construction", ((41, 43),)),
    ("Commerce", ((45, 47),)),
    ("Transport et logistique", ((49, 53),)),
    ("Hôtels, cafés, restaurants", ((55, 56),)),
    ("Informatique et communication", ((58, 63),)),
    ("Immobilier", ((68, 68),)),
    ("Services aux entreprises", ((64, 66), (69, 82))),
    ("Santé, enseignement, action sociale", ((85, 88),)),
    ("Culture, loisirs, autres services", ((84, 84), (90, 99))),
)
SECTEURS = tuple(nom for nom, _ in DIVISIONS)


def secteur(nace: str | None) -> str:
    """Secteur d'un code NACE d'après sa division ; chaîne vide si le code est inconnu ou absent."""
    if not (nace and len(nace) >= 2 and nace[:2].isdigit()):
        return ""
    division = int(nace[:2])
    return next((nom for nom, tranches in DIVISIONS
                 if any(debut <= division <= fin for debut, fin in tranches)), "")


def appeler(url: str, entetes: dict[str, str]) -> bytes | None:
    """Contenu de l'adresse ; None sur un 404 ; OSError pour tout autre échec."""
    requete = urllib.request.Request(url)
    for nom, valeur in entetes.items():
        # « unredirected » : la clé ne suit pas une redirection vers un autre serveur.
        requete.add_unredirected_header(nom, valeur)
    try:
        with urllib.request.urlopen(requete, timeout=120) as reponse:
            return reponse.read()
    except urllib.error.HTTPError as erreur:
        if erreur.code == 404:
            return None
        raise
    except http.client.HTTPException as erreur:  # réponse coupée en route
        raise OSError(f"réponse incomplète ({type(erreur).__name__})") from None


def _demander(chemin: str, accept: str, cle: str, ouvrir: Callable):
    contenu = ouvrir(BASE + chemin, {
        "NBB-CBSO-Subscription-Key": cle, "X-Request-Id": str(uuid.uuid4()),
        "Accept": accept, "User-Agent": AGENT,
    })
    return None if contenu is None else json.loads(contenu)


def _signaler(erreur: Exception) -> None:
    """Type de l'erreur et code HTTP, rien d'autre : les journaux sont publics."""
    code = f" {erreur.code}" if isinstance(erreur, urllib.error.HTTPError) else ""
    print(f"Comptes BNB non lus ({type(erreur).__name__}{code})", file=sys.stderr)


def _exiger(condition: object) -> None:
    if not condition:
        raise ValueError("réponse inattendue")


def _sans_prefixe(code: str | None) -> str | None:
    """« 014 » comme « lgf:m014 » : les listes de codes de la BNB ont les deux écritures."""
    return re.sub(r"^[a-z]{3}:m", "", code) if isinstance(code, str) else None


def _rang(depot: dict) -> tuple[str, str]:
    """Ordre des dépôts : un correctif vient après l'initial."""
    return depot["DepositDate"], depot["ReferenceNumber"]


def _references(bce: str, cle: str, ouvrir: Callable) -> list[dict]:
    """Dépôts d'une société, du plus ancien au plus récent ; liste vide si la BNB n'en a pas."""
    numero = re.sub(r"\D", "", bce)
    depots = _demander(f"/legalEntity/{numero}/references", JSON_REFERENCES, cle, ouvrir)
    if depots is None:
        return []
    _exiger(isinstance(depots, list))
    for d in depots:
        _exiger(re.fullmatch(r"[A-Za-z0-9-]+", d["ReferenceNumber"]))
        _exiger(d.get("EnterpriseNumber") is None or re.sub(r"\D", "", d["EnterpriseNumber"]) == numero)
        _exiger(isinstance(d["EnterpriseName"], str))
        dates = d["ExerciseDates"]
        d["debut"] = date.fromisoformat(dates.get("startDate") or dates["StartDate"])
        d["fin"] = date.fromisoformat(dates.get("endDate") or dates["EndDate"]).isoformat()
        date.fromisoformat(d["DepositDate"][:10])
    return sorted(depots, key=_rang)


def _exploitable(depot: dict) -> bool:
    """Comptes validés, en euros, d'un schéma dont on connaît les rubriques."""
    modele = depot.get("ModelType")
    return (depot.get("FullFillLegalValidation") is not False
            and _sans_prefixe(depot.get("Currency")) == "EUR"
            and isinstance(modele, str) and MODELES.fullmatch(modele) is not None)


def _rubriques(reference: str, cle: str, ouvrir: Callable) -> dict[str, dict] | None:
    """Valeurs par période (« N », « NM1 ») puis par code ; None si le dépôt n'existe qu'en PDF."""
    try:
        comptes = _demander(f"/deposit/{reference}/accountingData", JSON_COMPTES, cle, ouvrir)
    except urllib.error.HTTPError as erreur:
        if erreur.code == 406:
            return None
        raise
    if comptes is None:
        return None
    _exiger(comptes["ReferenceNumber"] == reference and isinstance(comptes["Rubrics"], list))
    valeurs = {"N": {}, "NM1": {}}
    for rubrique in comptes["Rubrics"]:
        periode = valeurs.get(rubrique.get("Period"))
        if periode is None:
            continue
        code, texte = rubrique["Code"], rubrique["Value"]
        if code not in CODES:
            continue
        _exiger(MONTANT.fullmatch(texte))
        nombre = float(texte)
        nombre = int(nombre) if nombre.is_integer() else nombre
        # Deux valeurs différentes pour une même rubrique : on ne choisit pas.
        periode[code] = nombre if periode.get(code, nombre) == nombre else None
    return valeurs


def _mois(depot: dict) -> int:
    """Durée de l'exercice en mois, arrondie."""
    jours = (date.fromisoformat(depot["fin"]) - depot["debut"]).days + 1
    return round(jours / (365.25 / 12))


def _exercice(fin: str, mois: int | None, valeurs: dict) -> dict | None:
    exercice = {champ: next((valeurs[c] for c in codes if c in valeurs), None)
                for champ, codes in RUBRIQUES.items()}
    if all(v is None for v in exercice.values()):
        return None
    return {"fin": fin, "mois": mois, **exercice}


def _fin_precedente(depot: dict, choisis: dict[str, dict]) -> str | None:
    """Date de fin de la colonne N-1, déduite du début de l'exercice ; None si elle est douteuse."""
    avant = depot["debut"] - timedelta(days=1)
    if (connu := choisis.get(avant.isoformat())) is not None:
        # La colonne N-1 ne vaut que si cet exercice n'a pas été redéposé depuis.
        return avant.isoformat() if _rang(connu) <= _rang(depot) else None
    voisin = any(abs(date.fromisoformat(fin) - avant) <= PROCHE for fin in choisis)
    if voisin or avant.year == date.fromisoformat(depot["fin"]).year:
        return None
    return avant.isoformat()


def _exercices(depots: list[dict], cle: str, ouvrir: Callable) -> list[dict]:
    """Jusqu'à trois exercices, du plus récent au plus ancien."""
    # Trié par date de dépôt : le dernier dépôt statutaire de chaque exercice reste.
    choisis = {d["fin"]: d for d in depots
               if not NON_STATUTAIRES.fullmatch(str(d.get("ModelType")))}
    exercices: dict[str, dict] = {}
    for fin in sorted(choisis, reverse=True)[:TENTATIVES]:
        if len(exercices) >= EXERCICES:
            break
        depot = choisis[fin]
        if fin in exercices or not _exploitable(depot):
            continue
        valeurs = _rubriques(depot["ReferenceNumber"], cle, ouvrir)
        if valeurs is None:
            continue
        if exercice := _exercice(fin, _mois(depot), valeurs["N"]):
            exercices[fin] = exercice
        if avant := _fin_precedente(depot, choisis):
            mois = _mois(choisis[avant]) if avant in choisis else None
            exercice = _exercice(avant, mois, valeurs["NM1"])
            # Sans total du bilan : la première année d'une société n'a pas de précédente.
            if exercice and exercice["bilan"]:
                exercices[avant] = exercice
    return [exercices[fin] for fin in sorted(exercices, reverse=True)[:EXERCICES]]


def _adresse(depot: dict) -> dict | None:
    """Adresse belge complète et en clair du dépôt ; None au moindre doute."""
    adresse = depot.get("Address") or {}
    rue, numero, boite, cp, commune = (
        adresse.get(c) for c in ("Street", "Number", "Box", "PostalCode", "City"))
    cp = _sans_prefixe(cp)
    if not (rue and cp and commune) or ":" in commune or not province(cp):
        return None
    if _sans_prefixe(adresse.get("CountryCode")) not in (None, "BE"):
        return None
    rue = " ".join(filter(None, (rue, numero, boite and f"bte {boite}")))
    return {"rue": rue, "cp": cp, "commune": commune, "province": province(cp)}


def _concordent(avis: str, bnb: str) -> bool:
    a, b = normaliser(avis), normaliser(bnb)
    if not (a and b):
        return False
    # Contenance par mots entiers : « BAT » n'est pas « COMBAT ».
    return f" {a} " in f" {b} " or f" {b} " in f" {a} " or SequenceMatcher(None, a, b).ratio() >= RESSEMBLANCE


def identite(bce: str, cle: str | None, ouvrir: Callable = appeler) -> dict | None:
    """Nom, forme et adresse d'après le dernier dépôt ; None si la BNB ne peut pas les dire.

    « forme » et « adresse » valent None quand elles sont inconnues ou douteuses.
    """
    if not cle:
        return None
    try:
        depots = _references(bce, cle, ouvrir)
        if not depots or not depots[-1]["EnterpriseName"].strip():
            return None
        dernier = depots[-1]
        formes = FORMES_BNB.get(_sans_prefixe(dernier.get("LegalForm")))
        return {
            "nom": dernier["EnterpriseName"].strip(),
            "forme": formes[dernier.get("Language") == "FR"] if formes else None,
            "adresse": _adresse(dernier),
        }
    except Exception as erreur:  # rien ne doit arrêter la tâche hebdomadaire
        _signaler(erreur)
        return None


def completer(d: dict, cle: str | None, jour: date, ouvrir: Callable = appeler) -> str:
    """Remplit d["comptes"] et remplace l'adresse par celle de la BNB, au même code postal.

    « ouvrir » a le contrat de « appeler ». Rend :
    - « ok » : des comptes ont été lus ;
    - « absent » : la BNB n'a aucun compte lisible ;
    - « en_attente » : pas de clé, pas de nom à comparer, panne ou réponse inattendue ;
    - « discordance » : le nom à la BNB n'est pas celui de l'avis.
    Le dossier n'est pas touché sur « discordance » ni « en_attente ». Des comptes déjà connus
    ne sont jamais effacés : sur « absent », ils restent « ok » avec leur date de lecture.
    """
    d.setdefault("comptes", {"statut": "en_attente"})
    if not cle:
        return "en_attente"
    try:
        depots = _references(d["bce"], cle, ouvrir)
        exercices, adresse, nace = [], None, None
        if depots:
            if not d.get("nom"):
                return "en_attente"
            if not _concordent(d["nom"], depots[-1]["EnterpriseName"]):
                return "discordance"
            exercices = _exercices(depots, cle, ouvrir)
            adresse = _adresse(depots[-1])
            codes = [_sans_prefixe(x.get("ActivityCode")) for x in depots]
            nace = next((c for c in reversed(codes) if c and re.fullmatch(r"\d{2,5}", c)), None)
    except Exception as erreur:  # rien ne doit arrêter la tâche hebdomadaire
        _signaler(erreur)
        return "en_attente"
    if not exercices and d["comptes"].get("exercices"):
        return "absent"
    comptes = {"statut": "ok" if exercices else "absent", "consulte": jour.isoformat()}
    if nace := nace or d["comptes"].get("nace"):
        comptes["nace"] = nace
    if exercices:
        comptes["exercices"] = exercices
    d["comptes"] = comptes
    # Un autre code postal que celui de l'avis : le siège a changé depuis le dernier dépôt.
    if adresse and (d.get("adresse") or {}).get("cp") in (None, adresse["cp"]):
        d["adresse"] = adresse
    return comptes["statut"]
