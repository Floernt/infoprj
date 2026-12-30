# -*- coding: utf-8 -*-
"""Lit la Banque-Carrefour des Entreprises (service web « Public Search » du SPF Économie).

Seuls les champs de « _lire » sont gardés : activités, noms commerciaux, date de création,
établissements et site web ; « identite » lit aussi le nom, la forme et le siège. Les dirigeants, courriels et téléphones que la réponse contient
ne sont jamais lus ; une personne physique n'est pas reprise. Toute réponse inattendue laisse
le dossier tel quel. Les messages ne portent ni identifiant, ni réponse, ni nom.

Conditions d'utilisation : citer la source et la date de mise à jour (« situation »).
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from xml.sax.saxutils import escape

from scripts.reprises.avis import normaliser
from scripts.reprises.bnb import AGENT, RESSEMBLANCE, _concordent
from scripts.reprises.dossiers import province

ADRESSE = "https://kbopub.economie.fgov.be/kbopubws180000/services/wsKBOPub"
ACTION = "http://fgov.economie.be/kbopub/"
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
MES = "http://economie.fgov.be/kbopub/webservices/v1/messages"
DAT = "http://economie.fgov.be/kbopub/webservices/v1/datamodel"
OASIS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
M, D = f"{{{MES}}}", f"{{{DAT}}}"

LU = {"00001", "10001"}
RIEN = {"00003", "10003"}
# Numéro inexistant, annulé ou pas encore actif.
INCONNU = {"00010", "00014", "00016"}
# Début d'un refus qui vaut pour toutes les sociétés, et ce qu'en dit le récapitulatif.
REFUS = (
    ("security token", "identifiants refusés"),
    ("terms of service", "conditions d’utilisation à accepter sur le site de la BCE"),
    ("quota exceeded", "nombre maximal de requêtes du jour atteint"),
    ("balance is empty", "nombre maximal de requêtes du jour atteint"),
)
# La plus récente l'emporte. Celle de 2003 n'a plus les mêmes divisions : elle n'est pas lue.
VERSIONS = ("2025", "2008")
# Ordre des sources d'une activité : TVA, puis ONSS, puis les autres.
GROUPES = {"001": 0, "006": 1}
NOM, ABREVIATION, NOM_COMMERCIAL = "001", "002", "003"
SITE_WEB = "003"
SIEGE = "REGO"
# Libellé français de la forme juridique : (néerlandais, français). Une autre forme reste inconnue.
FORMES_BCE = {
    "société à responsabilité limitée": ("BV", "SRL"), "société anonyme": ("NV", "SA"),
    "société coopérative": ("CV", "SC"), "société en commandite": ("CommV", "SComm"),
    "société en nom collectif": ("VOF", "SNC"), "association sans but lucratif": ("VZW", "ASBL"),
    "société privée à responsabilité limitée": ("BVBA", "SPRL"),
    "société coopérative à responsabilité limitée": ("CVBA", "SCRL"),
}
SITE = re.compile(r"(?:https?://)?((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,})(/[^\s\"'<>\\@]*)?", re.IGNORECASE)


class Blocage(Exception):
    """Refus qui vaut pour toute la liste ; le message est l'un de ceux de REFUS."""


def _exiger(condition: object) -> None:
    if not condition:
        raise ValueError("réponse inattendue")


# --- Demande ------------------------------------------------------------------

def _enveloppe(corps: str, reference: str, acces: tuple[str, str], maintenant: datetime, sel: bytes) -> bytes:
    """Message SOAP ; le mot de passe n'y figure que sous forme d'empreinte à usage unique."""
    utilisateur, mot_de_passe = acces

    def iso(moment: datetime) -> str:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"

    cree = iso(maintenant)
    empreinte = base64.b64encode(hashlib.sha1(sel + cree.encode() + mot_de_passe.encode()).digest()).decode()
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="{SOAP}" xmlns:mes="{MES}" xmlns:dat="{DAT}">'
        f'<s:Header><wsse:Security s:mustUnderstand="1" xmlns:wsse="{OASIS}wssecurity-secext-1.0.xsd" '
        f'xmlns:wsu="{OASIS}wssecurity-utility-1.0.xsd">'
        f"<wsu:Timestamp><wsu:Created>{cree}</wsu:Created>"
        f"<wsu:Expires>{iso(maintenant + timedelta(minutes=5))}</wsu:Expires></wsu:Timestamp>"
        f"<wsse:UsernameToken><wsse:Username>{escape(utilisateur)}</wsse:Username>"
        f'<wsse:Password Type="{OASIS}username-token-profile-1.0#PasswordDigest">{empreinte}</wsse:Password>'
        f'<wsse:Nonce EncodingType="{OASIS}soap-message-security-1.0#Base64Binary">'
        f"{base64.b64encode(sel).decode()}</wsse:Nonce><wsu:Created>{cree}</wsu:Created></wsse:UsernameToken>"
        f"</wsse:Security><mes:RequestContext><mes:Id>{reference}</mes:Id><mes:Language>fr</mes:Language>"
        f"</mes:RequestContext></s:Header><s:Body>{corps}</s:Body></s:Envelope>").encode()


def appeler(action: str, message: bytes) -> bytes:
    """Réponse du service ; OSError s'il ne répond pas."""
    requete = urllib.request.Request(ADRESSE, data=message, method="POST", headers={
        "Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{action}"', "User-Agent": AGENT})
    try:
        with urllib.request.urlopen(requete, timeout=120) as reponse:
            return reponse.read()
    except urllib.error.HTTPError as erreur:
        if erreur.code == 500:  # une erreur SOAP arrive avec ce code : son texte dit laquelle
            return erreur.read()
        raise
    except http.client.HTTPException as erreur:
        raise OSError(f"réponse incomplète ({type(erreur).__name__})") from None


def _demander(operation: str, numero: str, suite: str, acces: tuple[str, str], ouvrir: Callable
              ) -> tuple[ET.Element | None, str | None]:
    """Corps de la réponse et date des données ; corps None si le numéro n'est pas exploitable."""
    reference = str(uuid.uuid4())
    corps = (f"<mes:{operation}Request><dat:EnterpriseNumber>{numero}</dat:EnterpriseNumber>{suite}"
             f"</mes:{operation}Request>")
    contenu = ouvrir(ACTION + operation, _enveloppe(corps, reference, acces, datetime.now(timezone.utc), os.urandom(16)))
    _exiger(b"<!DOCTYPE" not in contenu and b"<!ENTITY" not in contenu)
    racine = ET.fromstring(contenu)
    if (faute := racine.find(f"{{{SOAP}}}Body/{{{SOAP}}}Fault")) is not None:
        texte = " ".join((faute.findtext("faultstring") or "").lower().split())
        for repere, motif in REFUS:
            if repere in texte:
                raise Blocage(motif)
        raise ValueError("erreur SOAP")
    contexte = racine.find(f"{{{SOAP}}}Header/{M}ReplyContext")
    _exiger(contexte is not None and contexte.findtext(f"{M}RequestId") == reference)
    code = contexte.findtext(f"{M}ReplyStatus/{M}Code")
    if code in INCONNU:
        return None, None
    _exiger(code in LU | RIEN)
    situation = contexte.findtext(f"{M}SnapshotDate")
    _exiger(situation)  # absente la nuit, pendant que les données sont remplacées
    reponse = racine.find(f"{{{SOAP}}}Body/{M}{operation}Reply")
    _exiger(reponse is not None)
    return reponse, _jour(situation)


# --- Lecture ------------------------------------------------------------------

def _jour(texte: str | None) -> str | None:
    """« 2002-03-05+01:00 » comme « 2002-03-05 »."""
    return date.fromisoformat(texte.strip()[:10]).isoformat() if texte and texte.strip() else None


def _texte(element: ET.Element | None, chemin: str = "") -> str:
    valeur = element.findtext(chemin) if element is not None and chemin else element.text if element is not None else ""
    return " ".join((valeur or "").split())


def _libelle(element: ET.Element | None, nom: str = "Description") -> str:
    """Description en français ; à défaut, la première."""
    if element is None:
        return ""
    textes = [(_texte(x, f"{D}Language"), _texte(x, f"{D}Value")) for x in element.findall(D + nom)]
    return next((t for langue, t in textes if langue == "fr" and t), next((t for _, t in textes if t), ""))


def _en_vigueur(element: ET.Element, periode: str, fin: str | None) -> bool:
    """Une société arrêtée garde ce qui a pris fin avec elle, pas ce qui avait cessé avant."""
    terme = _jour(element.findtext(f"{D}{periode}/{D}End"))
    return terme is None or (fin is not None and terme >= fin)


def _denominations(societe: ET.Element, code: str, fin: str | None) -> list[str]:
    noms = [_texte(x, f"{D}Value") for d in societe.findall(f"{D}Denomination")
            if _texte(d, f"{D}Code") == code and _en_vigueur(d, "ValidityPeriod", fin)
            for x in d.findall(f"{D}Description")]
    return list(dict.fromkeys(filter(None, noms)))


def _activites(societe: ET.Element, fin: str | None) -> tuple[str | None, list[dict]]:
    """Version de la nomenclature et activités, les principales d'abord."""
    lues = []
    for a in societe.findall(f"{D}Activity"):
        code, version, libelle = _texte(a, f"{D}Code"), _texte(a, f"{D}Version"), _libelle(a)
        if version in VERSIONS and re.fullmatch(r"\d{4,7}", code) and libelle and _en_vigueur(a, "Period", fin):
            groupe = _texte(a, f"{D}ActivityGroupAdministration/{D}ActivityGroup")
            principale = _texte(a, f"{D}ActivityClassification/{D}Code") == "MAIN"
            lues.append((version, not principale, GROUPES.get(groupe, len(GROUPES)),
                         {"code": code, "libelle": libelle, "principale": principale}))
    version = next((v for v in VERSIONS if any(v == x[0] for x in lues)), None)
    retenues = {}
    for *_, activite in sorted((x for x in lues if x[0] == version), key=lambda x: x[1:3]):
        retenues.setdefault(activite["code"], activite)
    return version, list(retenues.values())


def _sites(societe: ET.Element) -> list[str]:
    """Sites web déclarés ; une adresse électronique ou un texte libre ne passe pas."""
    sites = []
    for c in societe.findall(f"{D}ContactInformation"):
        if _texte(c, f"{D}ContactType") != SITE_WEB:
            continue
        valeur = _texte(c, f"{D}Value")
        if m := SITE.fullmatch(valeur):
            sites.append(valeur if "://" in valeur else f"http://{m[1].lower()}{m[2] or ''}")
    return list(dict.fromkeys(sites))


def _adresse(adresse: ET.Element | None) -> dict | None:
    """Rue, code postal et commune ; None pour une adresse radiée, protégée ou incomplète."""
    if (adresse is None or adresse.find(f"{D}StrikingOff") is not None
            or _texte(adresse, f"{D}TypeOfAddress/{D}Code") == "NOAD"):
        return None
    rue, commune = _libelle(adresse.find(f"{D}Street")), _libelle(adresse.find(f"{D}Municipality"))
    if not (rue and commune):
        return None
    boite = _texte(adresse, f"{D}Box")
    return {"rue": " ".join(filter(None, (rue, _texte(adresse, f"{D}HouseNumber"), boite and f"bte {boite}"))),
            "cp": _texte(adresse, f"{D}Zipcode"), "commune": commune}


def _etablissements(reponse: ET.Element | None, numero: str) -> list[dict]:
    lus = []
    for e in reponse.findall(f"{D}Establishment") if reponse is not None else []:
        proprietaire = _texte(e, f"{D}EnterpriseNumber")
        _exiger(not proprietaire or proprietaire.zfill(10) == numero)
        if adresse := _adresse(e.find(f"{D}Address")):
            lus.append({"nom": _libelle(e, "PrimaryDenomination") or None, **adresse})
    return sorted(lus, key=lambda x: (x["cp"], x["rue"], x["nom"] or ""))


def _lire(societe: ET.Element, etablissements: list[dict]) -> dict:
    """Ce qui est gardé, et rien d'autre."""
    fin = _jour(societe.findtext(f"{D}Period/{D}End"))
    officiels = {normaliser(n) for code in (NOM, ABREVIATION) for n in _denominations(societe, code, fin)}
    for e in etablissements:
        if e["nom"] and normaliser(e["nom"]) in officiels:  # le nom de la société n'apprend rien de plus
            e["nom"] = None
    noms = {}
    for nom in _denominations(societe, NOM_COMMERCIAL, fin) + [e["nom"] for e in etablissements if e["nom"]]:
        if (cle := normaliser(nom)) and cle not in officiels:
            noms.setdefault(cle, nom)
    version, activites = _activites(societe, fin)
    return {"creation": _jour(societe.findtext(f"{D}Period/{D}Begin")), "version": version, "activites": activites,
            "noms": list(noms.values()), "sites": _sites(societe),
            "etablissements": etablissements}


def _meme_nom(avis: str, societe: ET.Element) -> bool:
    fin = _jour(societe.findtext(f"{D}Period/{D}End"))
    # Une abréviation est courte : elle doit être identique, pas seulement contenue dans le nom.
    return (any(_concordent(avis, n) for n in _denominations(societe, NOM, fin))
            or normaliser(avis) in {normaliser(n) for n in _denominations(societe, ABREVIATION, fin)} - {""})


def _societe(numero: str, acces: tuple[str, str], ouvrir: Callable) -> tuple[ET.Element | None, str | None]:
    """Personne morale et date des données ; None si le numéro est inconnu ou celui d'une personne physique."""
    reponse, situation = _demander("ReadEnterprise", numero, "", acces, ouvrir)
    societe = reponse.find(f"{D}Enterprise") if reponse is not None else None
    if societe is not None:
        _exiger(_texte(societe, f"{D}Number").zfill(10) == numero)
        if _texte(societe, f"{D}TypeOfEnterprise") != "ELP":
            societe = None
    return societe, situation


def annonce_le_nom(entete: str | None, nom: str) -> bool:
    """L'avis commence par ce nom, à une faute ou une coupure près.

    Un numéro mal recopié par le greffe désignerait une autre société : le nom doit le confirmer.
    """
    ecrit, nom = normaliser(entete or ""), normaliser(nom)
    if not (ecrit and nom):
        return False
    return (f"{ecrit} ".startswith(f"{nom} ")
            or SequenceMatcher(None, ecrit[:len(nom)], nom).ratio() >= RESSEMBLANCE)


def identite(bce: str, acces: tuple[str, str], ouvrir: Callable = appeler) -> dict | None:
    """Nom, forme et siège d'une société, comme « bnb.identite » ; None si la BCE ne la connaît pas.

    « forme » et « adresse » valent None quand elles sont inconnues ou douteuses. Une panne lève
    une exception, un refus général « Blocage ».
    """
    societe, _ = _societe(re.sub(r"\D", "", bce), acces, ouvrir)
    if societe is None:
        return None
    fin = _jour(societe.findtext(f"{D}Period/{D}End"))
    noms = _denominations(societe, NOM, fin)
    if not noms:
        return None
    langue = next(_texte(x, f"{D}Language") for x in societe.iter(f"{D}Description")
                  if _texte(x, f"{D}Value") == noms[0])
    # Après la réforme de 2019, l'ancienne forme reste enregistrée à côté de la forme actuelle.
    legale = societe.find(f"{D}JuridicalForm")
    actuelle = legale.find(f"{D}JuridicalFormCAC") if legale is not None else None
    formes = FORMES_BCE.get(_libelle(actuelle if actuelle is not None else legale).lower())
    siege = next((a for x in societe.findall(f"{D}Address")
                  if _texte(x, f"{D}TypeOfAddress/{D}Code") == SIEGE and (a := _adresse(x))), None)
    return {
        "nom": noms[0], "forme": formes[langue == "fr"] if formes and langue in ("fr", "nl") else None,
        "adresse": {**siege, "province": province(siege["cp"])} if siege and province(siege["cp"]) else None,
    }


def completer(d: dict, acces: tuple[str, str], jour: date, ouvrir: Callable = appeler) -> str:
    """Remplit d["registre"]. Rend :

    - « ok » : données lues ;
    - « absent » : numéro inconnu à la BCE, ou personne physique ;
    - « en_attente » : pas de nom à comparer, panne ou réponse inattendue ;
    - « discordance » : le nom à la BCE n'est pas celui de l'avis.
    Hors « ok », des données déjà lues restent, avec leur date. Lève « Blocage » si le service
    refuse toute demande.
    """
    if not d.get("nom"):
        return "en_attente"
    numero = re.sub(r"\D", "", d["bce"])
    try:
        societe, situation = _societe(numero, acces, ouvrir)
        if societe is None:
            if (d.get("registre") or {}).get("statut") != "ok":
                d["registre"] = {"statut": "absent", "consulte": jour.isoformat()}
            return "absent"
        if not _meme_nom(d["nom"], societe):
            return "discordance"
        sieges, _ = _demander("ReadEstablishmentByEnterpriseNumber", numero,
                              "<mes:TypeOfResult>short</mes:TypeOfResult>", acces, ouvrir)
        lu = _lire(societe, _etablissements(sieges, numero))
    except Blocage:
        raise
    except Exception as erreur:  # rien ne doit arrêter la tâche hebdomadaire
        code = f" {erreur.code}" if isinstance(erreur, urllib.error.HTTPError) else ""
        print(f"Fiche BCE non lue ({type(erreur).__name__}{code})", file=sys.stderr)
        return "en_attente"
    d["registre"] = {"statut": "ok", "consulte": jour.isoformat(), "situation": situation, **lu}
    return "ok"
