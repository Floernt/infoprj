# -*- coding: utf-8 -*-
"""Rédige le récapitulatif de la mise à jour et l'envoie par Lettermint.

Le texte porte des noms de sociétés : il ne va que dans le courriel et le fichier demandé.
Les messages affichés ne portent ni adresse, ni jeton, ni réponse.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from scripts.reprises import bnb, dossiers
from scripts.reprises.avis import Ecart

URL_COURRIEL = "https://api.lettermint.co/v1/send"
# Sans aucune de ces variables, l'envoi est désactivé ; avec une partie, il est en échec.
VARIABLES = ("LETTERMINT_TOKEN", "RECAP_DE", "RECAP_A")
MOTIFS = {
    "personne_physique": "personne physique, non reprise",
    "sans_numero": "numéro d’entreprise absent",
    "numero_invalide": "numéro d’entreprise incorrect",
    "forme_inconnue": "nom ou forme de la société non reconnus",
    "intitule_inconnu": "intitulé ou rédaction non reconnus",
    "date_incoherente": "date illisible ou incohérente",
    "retrait_inconnu": "faillite peut-être rapportée ou annulée, rédaction non reconnue",
}
TYPES = {
    "ouverture": "ouverture du transfert", "conversion": "conversion en transfert",
    "prorogation": "prorogation du sursis", "rejet_prorogation": "prorogation refusée",
    "vente_autorisee": "vente autorisée", "fin_faillite": "faillite",
    "fin_dissolution": "dissolution judiciaire", "fin_cloture": "clôture anticipée du transfert",
    dossiers.RETRAIT: "faillite rapportée",
}


def _libelle(type_: str) -> str:
    return TYPES.get(type_, "fin de procédure" if dossiers.est_fin(type_) else "avis au Moniteur belge")


@dataclass
class Bilan:
    """Ce que le récapitulatif raconte en plus des dossiers."""

    periode: str = "aucun jour à lire"
    nouveaux: list[str] = field(default_factory=list)
    ajouts: list[tuple[str, dict]] = field(default_factory=list)  # avis ajoutés aux dossiers connus
    retires: list[dict] = field(default_factory=list)
    exclus: int = 0
    ecarts: list[tuple[Ecart, str]] = field(default_factory=list)
    pannes: list[str] = field(default_factory=list)
    a_verifier: list[tuple[dict, str]] = field(default_factory=list)  # dossier, explication
    sans_bnb: set[str] = field(default_factory=set)  # avis écartés faute de réponse de la BNB
    sans_bce: set[str] = field(default_factory=set)  # avis écartés faute de réponse de la BCE
    autre_nom: set[str] = field(default_factory=set)  # avis dont le numéro mène à un autre nom à la BCE
    recherches: int = 0
    cout: float | None = None


def _fr(iso: str) -> str:
    return f"{date.fromisoformat(iso):%d/%m/%Y}"


def _societe(d: dict) -> str:
    forme = f" ({d['forme']})" if d.get("forme") else ""
    return f"{d.get('nom') or 'Nom inconnu'}{forme}, {d['bce']}"


def _situation(d: dict, jour: date) -> str:
    s = dossiers.statut(d, jour)
    if s.etat == "terminee":
        return f"procédure terminée ({_libelle(s.fin)})"
    if s.etat == "vente_autorisee":
        return "vente autorisée"
    if s.etat == "echeance_inconnue":
        return "échéance du sursis à vérifier"
    if s.etat == "echeance_depassee":
        return f"échéance du sursis dépassée depuis le {_fr(s.echeance)}"
    return f"en cours, sursis jusqu’au {_fr(s.echeance)}"


def _ligne_avis(d: dict, a: dict) -> str:
    return (f"- {_societe(d)} : {_libelle(a['type'])}, jugement du {_fr(a['jugement'])}\n"
            f"  {dossiers.lien_avis(a)}")


def _sans_reponse(e: Ecart, bilan: Bilan) -> str:
    """L'avis n'est pas relu de lui-même : le dire."""
    if e.reference in bilan.autre_nom:
        return " ; le nom à la BCE n’est pas celui de l’avis"
    muettes = [nom for nom, avis in (("BNB", bilan.sans_bnb), ("BCE", bilan.sans_bce)) if e.reference in avis]
    if not muettes:
        return ""
    return f" ; la {' et la '.join(muettes)} n’{'a' if len(muettes) == 1 else 'ont'} pas répondu, à relire avec --du"


def recapitulatif(bilan: Bilan, fiches: dict, jour: date) -> str:
    """Texte destiné au cabinet ; les avis écartés n'y sont jamais nommés."""
    lignes = [f"Entreprises à reprendre : mise à jour du {jour:%d/%m/%Y}",
              f"Moniteur belge : {bilan.periode}.",
              f"{len(fiches)} dossiers suivis, dont "
              f"{sum(dossiers.statut(d, jour).etat == 'en_cours' for d in fiches.values())} en cours."]

    def section(titre: str, contenu: list[str]) -> None:
        if contenu:
            lignes.extend(["", f"{titre} ({len(contenu)})", *contenu])

    section("Pannes", [f"- {p}" for p in bilan.pannes])
    nouveaux = []
    for bce in bilan.nouveaux:
        if d := fiches.get(bce):
            suite = "" if dossiers.publiable(d) else " (pas de fiche publiée : aucun avis de transfert)"
            nouveaux.append(f"- {_societe(d)} : {_situation(d, jour)}{suite}\n"
                            f"  {dossiers.lien_avis(d['avis'][-1])}")
    section("Nouveaux dossiers", nouveaux)
    # La version en mémoire peut être revenue en arrière : l'avis doit encore y être.
    ajouts = [(fiches[bce], a) for bce, a in bilan.ajouts if a in fiches.get(bce, {}).get("avis", [])]
    section("Prorogations et autres avis",
            [_ligne_avis(d, a) for d, a in ajouts if not dossiers.est_fin(a["type"])])
    section("Procédures terminées", [_ligne_avis(d, a) for d, a in ajouts if dossiers.est_fin(a["type"])])
    section("Fiches retirées (plus de douze mois)",
            [f"- {_societe(d)}\n  {dossiers.lien_avis(d['avis'][-1])}" for d in bilan.retires])
    section("À vérifier", [f"- {_societe(d)} : {explication}\n  {dossiers.lien_avis(d['avis'][-1])}"
                           for d, explication in bilan.a_verifier])
    section("Avis écartés, à lire au Moniteur",
            [f"- Réf. {e.reference} : {MOTIFS.get(e.motif, e.motif)}{_sans_reponse(e, bilan)}\n  {lien}"
             for e, lien in bilan.ecarts])
    if bilan.exclus:
        lignes += ["", f"Fiches supprimées à la suite d’une exclusion : {bilan.exclus}."]
    if bilan.cout is not None:
        montant = f"{bilan.cout:.2f}".replace(".", ",")
        lignes += ["", f"Recherche sur le web : {bilan.recherches} société(s), {montant} dollars."]
    return "\n".join(lignes) + "\n"


def poster(url: str, entetes: dict[str, str], corps: bytes) -> int:
    requete = urllib.request.Request(url, data=corps, method="POST")
    for nom, valeur in entetes.items():
        # « unredirected » : le jeton ne suit pas une redirection.
        requete.add_unredirected_header(nom, valeur)
    with urllib.request.urlopen(requete, timeout=60) as reponse:
        return reponse.status


def envoyer_recap(texte: str, env: dict, ouvrir: Callable = poster, jour: date | None = None) -> bool:
    """Courriel par Lettermint. Ni adresse, ni jeton, ni réponse dans les messages."""
    jour = jour or date.today()
    manquants = [nom for nom in VARIABLES if not env.get(nom, "").strip()]
    destinataires = [a.strip() for a in env.get("RECAP_A", "").split(",") if a.strip()]
    if manquants or not destinataires:
        print(f"Récapitulatif non envoyé : {', '.join(manquants) or 'RECAP_A'} manquant.")
        return False
    # Le même texte renvoyé le même jour n'arrive qu'une fois ; un texte différent passe.
    empreinte = hashlib.sha256(texte.encode("utf-8")).hexdigest()[:12]
    entetes = {
        "x-lettermint-token": env["LETTERMINT_TOKEN"].strip(),
        "Idempotency-Key": f"reprises-{jour}-{empreinte}",
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": bnb.AGENT,
    }
    corps = json.dumps({
        "from": env["RECAP_DE"].strip(), "to": destinataires,
        "subject": f"Entreprises à reprendre : mise à jour du {jour:%d/%m/%Y}", "text": texte,
    }).encode("utf-8")
    try:
        code = ouvrir(URL_COURRIEL, entetes, corps)
    except Exception as erreur:  # un envoi raté n'annule pas la mise à jour
        code = erreur.code if isinstance(erreur, urllib.error.HTTPError) else type(erreur).__name__
    if code != 202:
        print(f"Récapitulatif non envoyé ({code}).", file=sys.stderr)
        return False
    print("Récapitulatif envoyé.")
    return True
