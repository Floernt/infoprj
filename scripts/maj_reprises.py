# -*- coding: utf-8 -*-
"""Mise à jour hebdomadaire des dossiers des entreprises à reprendre.

Workflow:
    python scripts/maj_reprises.py [--donnees data/reprises] [--du AAAA-MM-JJ] [--au AAAA-MM-JJ]
        [--cache dossier] [--max-recherches 10] [--recap fichier] [--today AAAA-MM-JJ]

Ordre : avis du Moniteur, intégration, retraits et exclusions, comptes (BNB), recherche web,
contrôles, écriture en une fois, récapitulatif.

Codes de sortie : 0 mise à jour écrite (les pannes sont dans le récapitulatif) ; 1 erreur
inattendue ; 2 refus, rien n'est écrit.

La sortie et les erreurs ne portent que des nombres, des dates, des références d'avis et des
motifs, car les journaux sont publics. Les noms ne vont que dans le récapitulatif.

Variables, toutes facultatives : BNB_CLE, ANTHROPIC_API_KEY, LETTERMINT_TOKEN, RECAP_DE,
RECAP_A, REPRISES_EXCLUSIONS.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import re
import sys
import traceback
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

if __package__ in (None, ""):  # lancé par « python scripts/maj_reprises.py »
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.reprises import bnb, dossiers, moniteur, web
from scripts.reprises.avis import Avis, Ecart, cle_valide, faillites, lire_numero

URL_COURRIEL = "https://api.lettermint.co/v1/send"
ECHECS_DE_SUITE = 3
# Au-delà, l'absence de résultat ne s'explique plus par des jours sans avis.
NUMEROS_SANS_BLOC = 4
JOURS_SANS_NUMERO = 4
PERTE_TOLEREE = 0.3
CLOS = ("terminee", "vente_autorisee")
MOTIFS = {
    "personne_physique": "personne physique, non reprise",
    "sans_numero": "numéro d’entreprise absent",
    "numero_invalide": "numéro d’entreprise incorrect",
    "forme_inconnue": "nom ou forme de la société non reconnus",
    "intitule_inconnu": "intitulé ou rédaction non reconnus",
    "date_incoherente": "date illisible ou incohérente",
}
TYPES = {
    "ouverture": "ouverture du transfert", "conversion": "conversion en transfert",
    "prorogation": "prorogation du sursis", "rejet_prorogation": "prorogation refusée",
    "vente_autorisee": "vente autorisée", "fin_faillite": "faillite",
    "fin_dissolution": "dissolution judiciaire",
}


class Refus(Exception):
    """Données douteuses : rien n'est écrit. Le message ne porte ni nom ni numéro."""


@dataclass
class Lecture:
    """Ce qui a été lu au Moniteur."""

    avis: list[Avis] = field(default_factory=list)
    faillites: list[Avis] = field(default_factory=list)
    ecarts: list[tuple[Ecart, str]] = field(default_factory=list)  # écart, lien vers le numéro
    numeros: int = 0
    vus: int = 0
    jusqu_au: date | None = None  # dernier jour entièrement lu
    panne: str | None = None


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
    recherches: int = 0
    cout: float | None = None


# --- Moniteur -----------------------------------------------------------------

def _lien_ecart(texte: str, jour: date, edition: int, reference: str) -> str:
    """Lien vers le numéro, à la page où la référence de l'avis écarté se lit."""
    repere = re.compile(rf"^[ \t]*{re.escape(reference)}[ \t]*\r?$", re.MULTILINE)
    page = next((n for n, p in enumerate(texte.split("\f"), 1) if repere.search(p)), None)
    lien = dossiers.lien_avis({"publie": jour.isoformat(), "edition": edition, "pdf_page": page})
    return lien if page else lien.split("#")[0]


def lire_moniteur(du: date, au: date, cache: Path | None) -> Lecture:
    lu = Lecture(jusqu_au=au)
    try:
        for jour, edition, texte in moniteur.numeros(du, au, cache):
            avis, ecarts, vus = lire_numero(texte, jour.isoformat(), edition)
            lu.avis += avis
            lu.faillites += faillites(texte, jour.isoformat(), edition)
            lu.ecarts += [(e, _lien_ecart(texte, jour, edition, e.reference)) for e in ecarts]
            lu.numeros += 1
            lu.vus += vus
    except moniteur.SourceIndisponible as erreur:
        lu.jusqu_au = erreur.jour - timedelta(days=1)
        lu.panne = (f"Moniteur du {erreur.jour:%d/%m/%Y} illisible "
                    f"({type(erreur.__cause__ or erreur).__name__}) : à relire la prochaine fois.")
    return lu


def controler_lecture(lu: Lecture, du: date) -> None:
    """Un Moniteur qui change d'adresse ou de mise en page ne doit pas passer pour calme."""
    if lu.numeros >= NUMEROS_SANS_BLOC and not lu.vus:
        raise Refus(f"{lu.numeros} numéros lus et aucun bloc d’insolvabilité reconnu : "
                    "la mise en page du Moniteur a-t-elle changé ?")
    ouvrables = sum((du + timedelta(days=i)).weekday() < 5 for i in range((lu.jusqu_au - du).days + 1))
    if ouvrables >= JOURS_SANS_NUMERO and not lu.numeros:
        raise Refus(f"{ouvrables} jours ouvrables sans aucun numéro : "
                    "l’adresse du Moniteur a-t-elle changé ?")


# --- Intégration --------------------------------------------------------------

def _reprendre(a: Avis, connu: dict) -> Avis:
    """Complète un avis sans nom d'après la BNB, sans rien effacer de ce que l'avis donne."""
    a = replace(a, nom=connu["nom"], forme=connu["forme"] or a.forme)
    adresse = connu["adresse"]
    if adresse and a.cp in (None, adresse["cp"]):
        a = replace(a, rue=adresse["rue"], cp=adresse["cp"], commune=adresse["commune"])
    return a


def integrer(fiches: dict, lu: Lecture, exclus: set[str], cle: str | None) -> list[tuple[Ecart, str]]:
    """Verse la lecture dans les dossiers et rend les écarts qui restent à signaler."""
    avis = [a for a in lu.avis if a.bce not in exclus]
    connus = set(fiches) | {a.bce for a in avis}
    identites: dict[str, dict | None] = {}
    restants = {}
    for e, lien in lu.ecarts:
        bce = e.avis.bce if e.avis else e.bce
        if bce in exclus:
            continue
        if e.motif == "forme_inconnue" and e.avis:
            if bce in connus:
                avis.append(e.avis)
                continue
            if bce not in identites:
                identites[bce] = bnb.identite(bce, cle, bnb.appeler)
            if identites[bce]:
                avis.append(_reprendre(e.avis, identites[bce]))
                connus.add(bce)
                continue
        restants[e.reference, e.motif, lien] = (e, lien)
    dossiers.integrer(fiches, avis, [a for a in lu.faillites if a.bce not in exclus])
    return list(restants.values())


# --- Comptes et recherche web -------------------------------------------------

def _en_cours_d_abord(fiches: dict, jour: date) -> list[str]:
    return sorted(fiches, key=lambda bce: (dossiers.statut(fiches[bce], jour).etat != "en_cours", bce))


def completer_comptes(fiches: dict, avant: dict, jour: date, cle: str | None, bilan: Bilan) -> set[str]:
    """Comptes BNB ; rend les numéros dont le nom ne concorde pas."""
    discordants: set[str] = set()
    if not cle:
        bilan.pannes.append("Clé BNB absente : comptes annuels non consultés.")
        return discordants
    echecs = rates = 0
    for bce in _en_cours_d_abord(fiches, jour):
        d = fiches[bce]
        if dossiers.statut(d, jour).etat != "en_cours" and not (
                dossiers.publiable(d) and d["comptes"]["statut"] == "en_attente"):
            continue
        if not d.get("nom") and (connu := bnb.identite(bce, cle, bnb.appeler)):
            d["nom"], d["forme"] = connu["nom"], connu["forme"] or d["forme"]
            if connu["adresse"] and d["adresse"]["cp"] in (None, connu["adresse"]["cp"]):
                d["adresse"] = connu["adresse"]
        resultat = bnb.completer(d, cle, jour, bnb.appeler)
        # Sans nom, « en_attente » ne dit rien de la BNB : ce n'est pas une panne.
        rate = resultat == "en_attente" and bool(d.get("nom"))
        echecs, rates = echecs + 1 if rate else 0, rates + rate
        if resultat == "en_attente":
            bilan.a_verifier.append((d, "comptes annuels non lus, à reprendre"))
        elif resultat == "discordance":
            discordants.add(bce)
            _trancher(fiches, avant, bce, bilan)
        if echecs == ECHECS_DE_SUITE:
            break
    _signaler_panne(bilan, "Comptes BNB", rates, echecs)
    return discordants


def _signaler_panne(bilan: Bilan, source: str, rates: int, de_suite: int) -> None:
    if rates:
        arret = f" ; arrêt après {de_suite} échecs de suite" if de_suite == ECHECS_DE_SUITE else ""
        bilan.pannes.append(f"{source} : {rates} société(s) sans réponse{arret}.")


def _trancher(fiches: dict, avant: dict, bce: str, bilan: Bilan) -> None:
    """Le nom à la BNB n'est pas celui de l'avis."""
    d, ancien = fiches[bce], avant.get(bce)
    if ancien is None:
        del fiches[bce]
        bilan.a_verifier.append((d, "NON PUBLIÉ : le nom à la BNB n’est pas celui de l’avis"))
    elif d["nom"] != ancien["nom"]:
        # Le nom vient de changer avec un nouvel avis : cet avis est peut-être celui d'une autre société.
        fiches[bce] = copy.deepcopy(ancien)
        ignores = "".join(f"\n  avis non pris en compte : {dossiers.lien_avis(a)}"
                          for a in d["avis"] if a not in ancien["avis"])
        bilan.a_verifier.append(
            (fiches[bce], "fiche gardée dans sa version précédente : un nouvel avis porte un nom "
                          "différent de celui de la BNB" + ignores))
    else:
        # Même nom qu'avant : les avis du Moniteur restent à jour, les comptes ne bougent pas.
        bilan.a_verifier.append((d, "le nom à la BNB a changé ou diffère : comptes non mis à jour"))


def creer_client(cle: str):
    """Le SDK n'est chargé que si la recherche web a une clé."""
    import anthropic

    return anthropic.Anthropic(api_key=cle)


def rechercher_web(fiches: dict, jour: date, cle: str | None, maximum: int,
                   ignores: set[str], bilan: Bilan) -> None:
    if not cle:
        bilan.pannes.append("Clé Claude absente : pas de recherche sur le web.")
        return
    try:
        client = web.Compteur(creer_client(cle))
    except Exception as erreur:
        bilan.pannes.append(f"Recherche web impossible ({type(erreur).__name__}).")
        return
    candidats = [
        bce for bce in _en_cours_d_abord(fiches, jour)
        if bce not in ignores and fiches[bce].get("nom") and fiches[bce]["web"]["statut"] == "en_attente"
        and dossiers.publiable(fiches[bce]) and dossiers.statut(fiches[bce], jour).etat not in CLOS
    ]
    echecs = rates = 0
    for bce in candidats[:max(maximum, 0)]:
        d = fiches[bce]
        resultat = web.rechercher(d, client, jour)
        bilan.recherches += 1
        if resultat["statut"] == "en_attente":
            echecs, rates = echecs + 1, rates + 1
            bilan.a_verifier.append((d, "recherche sur le web non aboutie, à reprendre"))
        else:
            echecs = 0
            d["web"] = resultat
        if echecs == ECHECS_DE_SUITE:
            break
    _signaler_panne(bilan, "Recherche web", rates, echecs)
    bilan.cout = client.dollars


# --- Récapitulatif ------------------------------------------------------------

def _fr(iso: str) -> str:
    return f"{date.fromisoformat(iso):%d/%m/%Y}"


def _societe(d: dict) -> str:
    forme = f" ({d['forme']})" if d.get("forme") else ""
    return f"{d.get('nom') or 'Nom inconnu'}{forme}, {d['bce']}"


def _situation(d: dict, jour: date) -> str:
    s = dossiers.statut(d, jour)
    if s.etat == "terminee":
        return f"procédure terminée ({TYPES[s.fin]})"
    if s.etat == "vente_autorisee":
        return "vente autorisée"
    if s.etat == "echeance_inconnue":
        return "échéance du sursis à vérifier"
    if s.etat == "echeance_depassee":
        return f"échéance du sursis dépassée depuis le {_fr(s.echeance)}"
    return f"en cours, sursis jusqu’au {_fr(s.echeance)}"


def _ligne_avis(d: dict, a: dict) -> str:
    return (f"- {_societe(d)} : {TYPES[a['type']]}, jugement du {_fr(a['jugement'])}\n"
            f"  {dossiers.lien_avis(a)}")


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
            [_ligne_avis(d, a) for d, a in ajouts if a["type"] not in dossiers.FINS])
    section("Procédures terminées", [_ligne_avis(d, a) for d, a in ajouts if a["type"] in dossiers.FINS])
    section("Fiches retirées (plus de douze mois)", [f"- {_societe(d)}" for d in bilan.retires])
    section("À vérifier", [f"- {_societe(d)} : {explication}\n  {dossiers.lien_avis(d['avis'][-1])}"
                           for d, explication in bilan.a_verifier])
    section("Avis écartés, à lire au Moniteur",
            [f"- Réf. {e.reference} : {MOTIFS.get(e.motif, e.motif)}\n  {lien}" for e, lien in bilan.ecarts])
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
    manquants = [nom for nom in ("LETTERMINT_TOKEN", "RECAP_DE", "RECAP_A") if not env.get(nom, "").strip()]
    destinataires = [a.strip() for a in env.get("RECAP_A", "").split(",") if a.strip()]
    if manquants or not destinataires:
        print(f"Récapitulatif non envoyé : {', '.join(manquants) or 'RECAP_A'} manquant.")
        return False
    entetes = {
        "x-lettermint-token": env["LETTERMINT_TOKEN"].strip(), "Idempotency-Key": f"reprises-{jour}",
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


# --- Chaîne -------------------------------------------------------------------

def lire_exclusions(valeur: str) -> set[str]:
    """Numéros à ne jamais publier, au format 0000.000.000."""
    exclus = set()
    for numero in filter(None, re.split(r"[,\s]+", valeur)):
        if not cle_valide(numero):
            # La valeur n'est pas affichée.
            raise Refus("REPRISES_EXCLUSIONS contient un numéro d’entreprise invalide.")
        n = numero.replace(".", "")
        exclus.add(f"{n[:4]}.{n[4:7]}.{n[7:]}")
    return exclus


def charger(donnees: Path) -> tuple[dict, date | None]:
    """Dossiers et dernier jour lu. Un fichier illisible arrête tout : il serait recréé appauvri."""
    presents = {p.stem for p in donnees.glob("*.json") if p.name != dossiers.ETAT}
    with contextlib.redirect_stderr(io.StringIO()):  # « charger » nomme les fichiers
        fiches = dossiers.charger(donnees)
    illisibles = presents ^ {bce.replace(".", "") for bce in fiches}
    if illisibles:
        raise Refus(f"{len(illisibles)} fichier(s) de dossier illisible(s) ou mal nommé(s).")
    chemin = donnees / dossiers.ETAT
    if not chemin.exists():
        return fiches, None
    try:
        dernier = date.fromisoformat(json.loads(chemin.read_text(encoding="utf-8"))["dernier_jour_lu"])
    except (OSError, ValueError, KeyError, TypeError):
        raise Refus("etat.json est illisible.") from None
    return fiches, dernier


def _date(texte: str) -> date:
    try:
        return date.fromisoformat(texte)
    except ValueError:
        raise argparse.ArgumentTypeError("date AAAA-MM-JJ attendue") from None


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mise à jour des entreprises à reprendre.")
    parser.add_argument("--donnees", type=Path, default=Path("data/reprises"), help="Dossiers JSON.")
    parser.add_argument("--du", type=_date, help="Premier jour (défaut : après le dernier jour lu).")
    parser.add_argument("--au", type=_date, help="Dernier jour (défaut et maximum : la veille).")
    parser.add_argument("--cache", type=Path, help="Dossier des numéros déjà convertis.")
    parser.add_argument("--max-recherches", type=int, default=10, help="Recherches web au plus.")
    parser.add_argument("--recap", type=Path, help="Fichier où écrire le récapitulatif.")
    parser.add_argument("--today", type=_date, help="Date de référence (défaut : aujourd'hui).")
    return parser.parse_args(argv)


def mettre_a_jour(args: argparse.Namespace, env: dict) -> str:
    """Fait tout, écrit les données si les contrôles passent et rend le récapitulatif."""
    jour = args.today or date.today()
    exclus = lire_exclusions(env.get("REPRISES_EXCLUSIONS", ""))
    cle_bnb = env.get("BNB_CLE", "").strip() or None
    avant, dernier = charger(args.donnees)
    if args.du is None and dernier is None:
        raise Refus("Ni etat.json ni --du : indiquez le premier jour à lire avec --du AAAA-MM-JJ.")
    du = args.du or dernier + timedelta(days=1)
    # Le Moniteur du jour peut ne pas être paru : son absence passerait pour un jour sans numéro.
    au = min(args.au or jour - timedelta(days=1), jour - timedelta(days=1))

    bilan = Bilan()
    fiches = copy.deepcopy(avant)
    lu = lire_moniteur(du, au, args.cache) if du <= au else Lecture()
    if du <= au:
        controler_lecture(lu, du)
    if lu.panne:
        bilan.pannes.append(lu.panne)
    if lu.jusqu_au and lu.jusqu_au >= du:
        bilan.periode = f"lu du {du:%d/%m/%Y} au {lu.jusqu_au:%d/%m/%Y}, {lu.numeros} numéro(s)"
        dernier = max(dernier or lu.jusqu_au, lu.jusqu_au)
    elif lu.panne:
        bilan.periode = "aucun nouveau jour lu"
    dernier = dernier or min(du - timedelta(days=1), au)

    bilan.ecarts = integrer(fiches, lu, exclus, cle_bnb)
    bilan.exclus = len(exclus & set(avant))
    for bce in exclus:
        fiches.pop(bce, None)
    for bce in [b for b, d in fiches.items() if dossiers.a_retirer(d, jour)]:
        d = fiches.pop(bce)
        if bce in avant:
            bilan.retires.append(d)

    discordants = completer_comptes(fiches, avant, jour, cle_bnb, bilan)
    rechercher_web(fiches, jour, env.get("ANTHROPIC_API_KEY", "").strip() or None,
                   args.max_recherches, discordants, bilan)

    prevus = exclus | {d["bce"] for d in bilan.retires}
    attendus = set(avant) - prevus
    perdus = attendus - set(fiches)
    if len(perdus) > PERTE_TOLEREE * len(attendus):
        raise Refus(f"{len(perdus)} dossiers sur {len(attendus)} disparaîtraient : mise à jour suspecte.")

    bilan.nouveaux = sorted(set(fiches) - set(avant))
    bilan.ajouts = [(bce, a) for bce, d in sorted(fiches.items()) if bce in avant
                    for a in d["avis"] if a not in avant[bce]["avis"]]
    # Rédigé avant d'écrire : une erreur ici ne doit pas laisser des données sans compte rendu.
    texte = recapitulatif(bilan, fiches, jour)

    dossiers.enregistrer(args.donnees, fiches, {"dernier_jour_lu": dernier.isoformat(),
                                                "mis_a_jour": jour.isoformat()})
    for bce in set(avant) - set(fiches):
        (args.donnees / f"{bce.replace('.', '')}.json").unlink(missing_ok=True)

    print(f"Moniteur : {bilan.periode}.")
    print(f"Dossiers : {len(fiches)}, dont {len(bilan.nouveaux)} nouveaux ; "
          f"{len(set(avant) - set(fiches))} supprimés.")
    for e, _ in bilan.ecarts:
        print(f"Écart {e.reference} : {e.motif}")
    print(f"Pannes : {len(bilan.pannes)}. À vérifier : {len(bilan.a_verifier)}.")
    return texte


def main(argv: list[str] | None = None, env: dict | None = None) -> int:
    args = _arguments(argv)
    env = os.environ if env is None else env
    try:
        texte = mettre_a_jour(args, env)
        if args.recap:
            try:
                args.recap.write_text(texte, encoding="utf-8", newline="\n")
            except OSError as erreur:  # les données sont écrites : la mise à jour reste acquise
                print(f"Récapitulatif non enregistré ({type(erreur).__name__}).", file=sys.stderr)
        envoyer_recap(texte, env, poster, args.today)
    except Refus as refus:
        print(f"Rien n’a été écrit. {refus}", file=sys.stderr)
        return 2
    except Exception as erreur:
        # Ni message ni trace : ils peuvent contenir des données. Seul l'endroit du code est donné.
        lieu = traceback.extract_tb(erreur.__traceback__)[-1]
        print(f"Échec inattendu : {type(erreur).__name__} "
              f"({Path(lieu.filename).name}, ligne {lieu.lineno}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
