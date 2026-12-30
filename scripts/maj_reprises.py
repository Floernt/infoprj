# -*- coding: utf-8 -*-
"""Mise à jour hebdomadaire des dossiers des entreprises à reprendre.

Workflow:
    python scripts/maj_reprises.py [--donnees data/reprises] [--du AAAA-MM-JJ] [--au AAAA-MM-JJ]
        [--passer AAAA-MM-JJ] [--cache dossier] [--max-recherches 10] [--recap fichier]
        [--today AAAA-MM-JJ]

Ordre : avis du Moniteur, intégration, retraits et exclusions, comptes (BNB), registre (BCE),
recherche web, contrôles, écriture en une fois, récapitulatif.

Codes de sortie :
    0  tout est fait (les pannes passagères sont au journal et au récapitulatif) ;
    1  erreur inattendue ; le message dit si l'écriture des données avait commencé ;
    2  refus, rien n'est écrit ;
    3  données écrites, mais à regarder : aucun jour du Moniteur n'a pu être lu, aucun avis lu ne
       porte de page imprimée (en-tête changé ?), ou le courriel configuré (même en partie) n'est
       pas parti.

« --du » permet de relire une période passée ; postérieur au lendemain du dernier jour lu, il
y est ramené. Lever une exclusion ne suffit pas à faire revenir la fiche : relancer avec
« --du » à la date de son premier avis.

Un numéro illisible arrête la lecture au même jour chaque semaine : « --passer » (répétable)
saute ce jour, tenu alors pour lu. Ses avis sont à lire à la main.

La sortie et les erreurs ne portent que des nombres, des dates, des références d'avis et des
motifs, car les journaux sont publics. Les noms ne vont que dans le récapitulatif.

Variables, toutes facultatives : BNB_CLE, BCE_UTILISATEUR, BCE_MOT_DE_PASSE, ANTHROPIC_API_KEY,
LETTERMINT_TOKEN, RECAP_DE, RECAP_A, REPRISES_EXCLUSIONS.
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
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import islice
from pathlib import Path

if __package__ in (None, ""):  # lancé par « python scripts/maj_reprises.py »
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.reprises import bce as registre, bnb, dossiers, moniteur, web
from scripts.reprises.avis import Avis, Ecart, cle_valide, faillites, lire_numero, normaliser, retraits
from scripts.reprises.recap import VARIABLES, Bilan, envoyer_recap, poster, recapitulatif

ECHECS_DE_SUITE = 3
# Au-delà, l'absence de résultat ne s'explique plus par des jours sans avis.
NUMEROS_SANS_BLOC = 4
JOURS_SANS_NUMERO = 4
PERTE_TOLEREE = 0.3
# Une recherche web dure des minutes ; deux essais bornent une panne de Claude à moins d'une heure et demie.
DELAI_CLAUDE = 600
REESSAIS_CLAUDE = 1
CLOS = ("terminee", "vente_autorisee")
class Refus(Exception):
    """Données douteuses : rien n'est écrit. Le message ne porte ni nom ni numéro."""


@dataclass
class Lecture:
    """Ce qui a été lu au Moniteur."""

    avis: list[Avis] = field(default_factory=list)
    faillites: list[Avis] = field(default_factory=list)  # et leurs retraits
    ecarts: list[tuple[Ecart, str]] = field(default_factory=list)  # écart, lien vers le numéro
    numeros: int = 0
    vus: int = 0
    jours: set[date] = field(default_factory=set)  # jours qui ont donné au moins un numéro
    jusqu_au: date | None = None  # dernier jour acquis
    sans_numero: list[date] = field(default_factory=list)  # 404 en milieu de période : fériés
    a_relire: tuple[date, date] | None = None  # 404 en fin de période
    panne: str | None = None


# --- Moniteur -----------------------------------------------------------------

def _lien_ecart(texte: str, jour: date, edition: int, reference: str) -> str:
    """Lien vers le numéro, à la page où la référence de l'avis écarté se lit."""
    repere = re.compile(rf"^[ \t]*{re.escape(reference)}[ \t]*\r?$", re.MULTILINE)
    page = next((n for n, p in enumerate(texte.split("\f"), 1) if repere.search(p)), None)
    lien = dossiers.lien_avis({"publie": jour.isoformat(), "edition": edition, "pdf_page": page})
    return lien if page else lien.split("#")[0]


def _troncons(du: date, au: date, passer: set[date]):
    """La période sans les jours à sauter."""
    for saute in sorted(j for j in passer if du <= j <= au):
        if du < saute:
            yield du, saute - timedelta(days=1)
        du = saute + timedelta(days=1)
    if du <= au:
        yield du, au


def _sans_lecture(lu: Lecture, du: date, passer: set[date]) -> None:
    """Un 404 en fin de période ne prouve rien : ces jours restent à lire.

    Suivi d'un numéro, c'est un jour férié. Rien n'est décidé ici si aucun numéro n'a été lu.
    """
    if not lu.jours:
        return
    dernier = max(lu.jours)
    vides = [j for j in _jours_ouvrables(du, lu.jusqu_au, passer) if j not in lu.jours]
    lu.sans_numero = [j for j in vides if j < dernier]
    if fin := [j for j in vides if j > dernier]:
        lu.a_relire = (fin[0], lu.jusqu_au)
        lu.jusqu_au = max([dernier, *(j for j in passer if dernier < j < fin[0])])


def _voies_du_moniteur(env: dict, bilan: Bilan) -> moniteur.Voies | None:
    """Accès direct et relais ; None (accès direct seul) sans jeton utilisable."""
    if not (jeton := env.get("MONITEUR_JETON", "").strip()):
        return None
    try:
        return moniteur.Voies(jeton)
    except ValueError:
        bilan.pannes.append("Relais du Moniteur non utilisé : le secret MONITEUR_JETON est mal formé.")
        return None


def lire_moniteur(du: date, au: date, cache: Path | None, passer: set[date],
                  voies: moniteur.Voies | None = None) -> Lecture:
    lu = Lecture(jusqu_au=au)
    options = {"ouvrir": voies} if voies else {}
    try:
        numeros = (n for troncon in _troncons(du, au, passer) for n in moniteur.numeros(*troncon, cache, **options))
        for jour, edition, texte in numeros:
            avis, ecarts, vus = lire_numero(texte, jour.isoformat(), edition)
            lu.avis += avis
            rapportees, doutes = retraits(texte, jour.isoformat(), edition)
            lu.faillites += faillites(texte, jour.isoformat(), edition) + rapportees
            lu.ecarts += [(e, _lien_ecart(texte, jour, edition, e.reference)) for e in ecarts + doutes]
            lu.numeros += 1
            lu.jours.add(jour)
            lu.vus += vus
    except moniteur.SourceIndisponible as erreur:
        lu.jusqu_au = erreur.jour - timedelta(days=1)
        lu.panne = (f"Moniteur du {erreur.jour:%d/%m/%Y} illisible "
                    f"({type(erreur.__cause__ or erreur).__name__}) : à relire la prochaine fois.")
    _sans_lecture(lu, du, passer)
    return lu


def _jours_ouvrables(du: date, au: date, passer: set[date]) -> list[date]:
    jours = (du + timedelta(days=i) for i in range((au - du).days + 1))
    return [j for j in jours if j.weekday() < 5 and j not in passer]


def controler_lecture(lu: Lecture, du: date, passer: set[date]) -> None:
    """Un Moniteur qui change d'adresse ou de mise en page ne doit pas passer pour calme."""
    if lu.numeros >= NUMEROS_SANS_BLOC and not lu.vus:
        raise Refus(f"{lu.numeros} numéros lus et aucun bloc d’insolvabilité reconnu : "
                    "la mise en page du Moniteur a-t-elle changé ?")
    ouvrables = len(_jours_ouvrables(du, lu.jusqu_au, passer))
    if ouvrables >= JOURS_SANS_NUMERO and not lu.numeros:
        raise Refus(f"{ouvrables} jours ouvrables sans aucun numéro : "
                    "l’adresse du Moniteur a-t-elle changé ?")


# --- Intégration --------------------------------------------------------------

def _reprendre(a: Avis, connu: dict) -> Avis:
    """Complète un avis sans nom d'après la BNB ou la BCE, sans rien effacer de ce que l'avis donne."""
    a = replace(a, nom=connu["nom"], forme=connu["forme"] or a.forme)
    adresse = connu["adresse"]
    if adresse and a.cp in (None, adresse["cp"]):
        a = replace(a, rue=adresse["rue"], cp=adresse["cp"], commune=adresse["commune"])
    return a


class Identites:
    """« bnb.identite » avec ses pannes : comptées, et plus d'appel après trois de suite.

    « par_la_bce » prend le relais quand la BNB ne donne rien, faute de clé, de dépôt ou de réponse.

    « identite » rend None pour une panne comme pour une société inconnue : seuls un 404 et
    une liste de dépôts vide prouvent la seconde. Au moindre doute, c'est une panne.
    """

    def __init__(self, cle: str | None, acces: tuple[str, str] | None = None):
        self.cle, self.connues, self.pannes = cle, {}, set()
        self.echecs = 0
        self.acces, self.pannes_bce, self.discordances, self.echecs_bce = acces, set(), set(), 0

    def __call__(self, bce: str) -> dict | None:
        if bce in self.connues:
            return self.connues.get(bce)
        if self.echecs >= ECHECS_DE_SUITE:
            self.pannes.add(bce)
            return None
        recus, erreurs = [], []

        def ouvrir(url: str, entetes: dict) -> bytes | None:
            try:
                recus.append(bnb.appeler(url, entetes))
            except Exception:
                erreurs.append(True)
                raise
            return recus[-1]

        connu = self.connues[bce] = bnb.identite(bce, self.cle, ouvrir)
        inconnue = bool(recus) and (recus[-1] is None or recus[-1].strip() == b"[]")
        if connu is None and (erreurs or (recus and not inconnue)):
            self.pannes.add(bce)
            self.echecs += 1
        else:
            self.echecs = 0
        return connu

    def par_la_bce(self, bce: str, entete: str | None) -> dict | None:
        """Identité à la Banque-Carrefour, seulement si l'avis porte bien ce nom."""
        if not self.acces:
            return None
        if self.echecs_bce >= ECHECS_DE_SUITE:
            self.pannes_bce.add(bce)
            return None
        try:
            connu = registre.identite(bce, self.acces, registre.appeler)
        except registre.Blocage:  # vaut pour toutes ; le motif est dit par « completer_registre »
            self.pannes_bce.add(bce)
            self.echecs_bce = ECHECS_DE_SUITE
            return None
        except Exception:  # rien ne doit arrêter la tâche hebdomadaire
            self.pannes_bce.add(bce)
            self.echecs_bce += 1
            return None
        self.echecs_bce = 0
        if connu and not registre.annonce_le_nom(entete, connu["nom"]):
            self.discordances.add(bce)
            return None
        return connu


def integrer(fiches: dict, lu: Lecture, exclus: set[str], identite: Identites,
             bilan: Bilan) -> list[tuple[Ecart, str]]:
    """Verse la lecture dans les dossiers et rend les écarts qui restent à signaler."""
    avis = [a for a in lu.avis if a.bce not in exclus]
    connus = set(fiches) | {a.bce for a in avis}
    restants, douteux = {}, []
    for e, lien in lu.ecarts:
        bce = e.avis.bce if e.avis else e.bce
        if bce in exclus:
            continue
        if e.motif == "retrait_inconnu":
            douteux.append((e, lien))
            continue
        if e.motif == "forme_inconnue" and e.avis:
            if bce in connus:
                avis.append(e.avis)
                continue
            if connu := identite(bce) or identite.par_la_bce(bce, e.entete):
                avis.append(_reprendre(e.avis, connu))
                connus.add(bce)
                continue
            if bce in identite.pannes:
                bilan.sans_bnb.add(e.reference)
            if bce in identite.pannes_bce:
                bilan.sans_bce.add(e.reference)
            if bce in identite.discordances:
                bilan.autre_nom.add(e.reference)
        restants[e.reference, e.motif, lien] = (e, lien)
    dossiers.integrer(fiches, avis, [a for a in lu.faillites if a.bce not in exclus])
    # Comme une faillite ordinaire, un retrait n'intéresse que les dossiers suivis.
    restants |= {(e.reference, e.motif, lien): (e, lien) for e, lien in douteux if e.bce in fiches}
    for bce in sorted({a.bce for a in lu.faillites if a.type == dossiers.RETRAIT} & set(fiches)):
        d = fiches[bce]
        dernier = max(a["jugement"] for a in d["avis"] if a["type"] == dossiers.RETRAIT)
        if any(a["jugement"] < dernier for a in dossiers.qui_comptent(d, "fin_faillite")):
            bilan.a_verifier.append((d, "une faillite est rapportée, une autre reste au dossier"))
    return list(restants.values())


# --- Comptes et recherche web -------------------------------------------------

def _ordre(numeros: list[str], fiches: dict, jour: date) -> list[list[str]]:
    """Deux groupes, les dossiers en cours d'abord ; dans chacun, le point de départ avance d'un rang chaque semaine.

    Des dossiers durablement en échec ne restent ainsi pas en tête, où ils feraient arrêter
    l'étape avant tous les autres.
    """
    semaine = (jour.toordinal() - 1) // 7  # change le lundi
    groupes: tuple[list[str], list[str]] = ([], [])
    for bce in sorted(numeros):
        groupes[dossiers.statut(fiches[bce], jour).etat != "en_cours"].append(bce)
    return [g[semaine % len(g):] + g[:semaine % len(g)] for g in groupes if g]


class Suite:
    """Échecs d'une étape, et ce qu'elle doit encore tenter."""

    def __init__(self):
        self.de_suite = self.rates = 0
        self.arretee = False

    def echec(self) -> None:
        self.de_suite, self.rates = self.de_suite + 1, self.rates + 1
        self.arretee |= self.de_suite >= ECHECS_DE_SUITE

    def reussite(self) -> None:
        self.de_suite = 0

    def parcourir(self, groupes: list[list[str]]):
        """Trois échecs de suite closent un groupe ; le suivant n'a alors droit qu'à un essai.

        Sans cet essai, des dossiers en cours tous en échec priveraient les autres à jamais.
        """
        for groupe in groupes:
            for bce in groupe:
                if self.de_suite >= ECHECS_DE_SUITE:
                    break
                yield bce
            self.de_suite = min(self.de_suite, ECHECS_DE_SUITE - 1)


def completer_comptes(fiches: dict, avant: dict, jour: date, cle: str | None, identite: Identites,
                      faillites_lues: list[Avis], bilan: Bilan) -> set[str]:
    """Comptes BNB ; rend les numéros dont le nom ne concorde pas."""
    discordants: set[str] = set()
    if not cle:
        bilan.pannes.append("Clé BNB absente : comptes annuels non consultés.")
        return discordants
    a_lire = [bce for bce, d in fiches.items() if dossiers.statut(d, jour).etat == "en_cours"
              or (dossiers.publiable(d) and d["comptes"]["statut"] == "en_attente")]
    suite = Suite()
    for bce in suite.parcourir(_ordre(a_lire, fiches, jour)):
        d = fiches[bce]
        if not d.get("nom") and (connu := identite(bce)):
            d["nom"], d["forme"] = connu["nom"], connu["forme"] or d["forme"]
            if connu["adresse"] and d["adresse"]["cp"] in (None, connu["adresse"]["cp"]):
                d["adresse"] = connu["adresse"]
        resultat = bnb.completer(d, cle, jour, bnb.appeler)
        # Sans nom, « en_attente » ne dit rien de la BNB : le compteur ne bouge pas.
        if resultat != "en_attente":
            suite.reussite()
        else:
            bilan.a_verifier.append((d, "comptes annuels non lus, à reprendre"))
            if d.get("nom"):
                suite.echec()
        if resultat == "discordance":
            discordants.add(bce)
            _trancher(fiches, avant, bce, faillites_lues, bilan)
    _signaler_panne(bilan, "Comptes BNB", suite.rates, suite.arretee)
    return discordants


def _acces_bce(env: dict) -> tuple[str, str] | None:
    acces = tuple(env.get(nom, "").strip() for nom in ("BCE_UTILISATEUR", "BCE_MOT_DE_PASSE"))
    return acces if all(acces) else None


def completer_registre(fiches: dict, jour: date, env: dict, bilan: Bilan) -> None:
    """Activités, noms commerciaux et établissements d'après la BCE."""
    acces = _acces_bce(env)
    if not acces:
        bilan.pannes.append("Identifiants BCE absents : activités et établissements non consultés.")
        return
    a_lire = [bce for bce, d in fiches.items() if dossiers.publiable(d)
              and (dossiers.statut(d, jour).etat == "en_cours" or not d.get("registre"))]
    suite = Suite()
    for bce in suite.parcourir(_ordre(a_lire, fiches, jour)):
        d = fiches[bce]
        try:
            resultat = registre.completer(d, acces, jour, registre.appeler)
        except registre.Blocage as refus:
            bilan.pannes.append(f"BCE : {refus}. Les données précédentes restent.")
            break
        if resultat != "en_attente":
            suite.reussite()
        elif d.get("nom"):
            suite.echec()
        if resultat == "discordance":
            bilan.a_verifier.append((d, "le nom à la BCE n’est pas celui de l’avis : rien n’en est repris"))
    _signaler_panne(bilan, "BCE", suite.rates, suite.arretee)


def _signaler_panne(bilan: Bilan, source: str, rates: int, arretee: bool) -> None:
    if rates:
        arret = f" ; arrêt après {ECHECS_DE_SUITE} échecs de suite" if arretee else ""
        bilan.pannes.append(f"{source} : {rates} société(s) sans réponse{arret}.")


def _trancher(fiches: dict, avant: dict, bce: str, faillites_lues: list[Avis], bilan: Bilan) -> None:
    """Le nom à la BNB n'est pas celui de l'avis."""
    d, ancien = fiches[bce], avant.get(bce)
    if ancien is None:
        del fiches[bce]
        bilan.a_verifier.append((d, "NON PUBLIÉ : le nom à la BNB n’est pas celui de l’avis"))
    elif normaliser(d["nom"] or "") != normaliser(ancien["nom"] or ""):
        # Le nom vient de changer avec un nouvel avis : cet avis est peut-être celui d'une autre société.
        fiches[bce] = copy.deepcopy(ancien)
        # Une faillite ne porte pas le nom en cause, et ne sera pas relue.
        dossiers.integrer(fiches, [], [a for a in faillites_lues if a.bce == bce])
        ignores = "".join(f"\n  avis non pris en compte : {dossiers.lien_avis(a)}"
                          for a in d["avis"] if a not in fiches[bce]["avis"])
        bilan.a_verifier.append(
            (fiches[bce], "fiche gardée dans sa version précédente : un nouvel avis porte un nom "
                          "différent de celui de la BNB" + ignores))
    else:
        # Même nom qu'avant : les avis du Moniteur restent à jour, les comptes ne bougent pas.
        bilan.a_verifier.append((d, "le nom à la BNB a changé ou diffère : comptes non mis à jour"))


def creer_client(cle: str):
    """Le SDK n'est chargé que si la recherche web a une clé."""
    import anthropic

    return anthropic.Anthropic(api_key=cle, timeout=DELAI_CLAUDE, max_retries=REESSAIS_CLAUDE)


def rechercher_web(fiches: dict, jour: date, cle: str | None, maximum: int,
                   ignores: set[str], bilan: Bilan) -> None:
    if not cle:  # cas normal : la tâche cloud du samedi s'en charge (recherches_reprises.py)
        return
    try:
        client = web.Compteur(creer_client(cle))
    except Exception as erreur:
        bilan.pannes.append(f"Recherche web impossible ({type(erreur).__name__}).")
        return
    candidats = [
        bce for bce in fiches
        if bce not in ignores and fiches[bce].get("nom") and fiches[bce]["web"]["statut"] == "en_attente"
        and dossiers.publiable(fiches[bce]) and dossiers.statut(fiches[bce], jour).etat not in CLOS
    ]
    suite = Suite()
    for bce in islice(suite.parcourir(_ordre(candidats, fiches, jour)), max(maximum, 0)):
        d = fiches[bce]
        resultat = web.rechercher(d, client, jour)
        bilan.recherches += 1
        if resultat["statut"] == "en_attente":
            suite.echec()
            bilan.a_verifier.append((d, "recherche sur le web non aboutie, à reprendre"))
        else:
            suite.reussite()
            d["web"] = resultat
    _signaler_panne(bilan, "Recherche web", suite.rates, suite.arretee)
    bilan.cout = client.dollars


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


def charger(donnees: Path) -> tuple[dict, date | None, int | None]:
    """Dossiers, dernier jour lu et nombre de dossiers alors enregistrés. Un fichier illisible arrête tout : il serait recréé appauvri."""
    presents = {p.stem for p in donnees.glob("*.json") if p.name != dossiers.ETAT}
    with contextlib.redirect_stderr(io.StringIO()):  # « charger » nomme les fichiers
        fiches = dossiers.charger(donnees)
    illisibles = presents ^ {bce.replace(".", "") for bce in fiches}
    if illisibles:
        raise Refus(f"{len(illisibles)} fichier(s) de dossier illisible(s) ou mal nommé(s).")
    chemin = donnees / dossiers.ETAT
    if not chemin.exists():
        return fiches, None, None
    try:
        etat = json.loads(chemin.read_text(encoding="utf-8"))
        dernier, nombre = date.fromisoformat(etat["dernier_jour_lu"]), etat.get("dossiers")
        if nombre is not None and type(nombre) is not int:
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise Refus("etat.json est illisible.") from None
    return fiches, dernier, nombre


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
    parser.add_argument("--passer", type=_date, action="append", default=[], metavar="AAAA-MM-JJ",
                        help="Jour au numéro illisible, à sauter ; répétable. Écrit au récapitulatif.")
    parser.add_argument("--cache", type=Path, help="Dossier des numéros déjà convertis.")
    parser.add_argument("--max-recherches", type=int, default=10,
                        help="Recherches web au plus. En dessous de 4, trois échecs suffisent à épuiser le "
                             "nombre : des dossiers peuvent attendre très longtemps.")
    parser.add_argument("--recap", type=Path, help="Fichier où écrire le récapitulatif.")
    parser.add_argument("--today", type=_date, help="Date de référence (défaut : aujourd'hui).")
    return parser.parse_args(argv)


def mettre_a_jour(args: argparse.Namespace, env: dict) -> tuple[str, bool]:
    """Fait tout et écrit les données si les contrôles passent.

    Rend le récapitulatif et False si la lecture du Moniteur demande une intervention.
    """
    jour = args.today or date.today()
    exclus = lire_exclusions(env.get("REPRISES_EXCLUSIONS", ""))
    cle_bnb = env.get("BNB_CLE", "").strip() or None
    avant, dernier, enregistres = charger(args.donnees)
    if args.du is None and dernier is None:
        raise Refus("Ni etat.json ni --du : indiquez le premier jour à lire avec --du AAAA-MM-JJ.")
    du = args.du or dernier + timedelta(days=1)
    if dernier and du > dernier + timedelta(days=1):
        du = dernier + timedelta(days=1)
        print(f"--du ramené au {du:%d/%m/%Y}, lendemain du dernier jour lu : aucun jour n’est sauté.")
    # Le Moniteur du jour peut ne pas être paru : son absence passerait pour un jour sans numéro.
    au = min(args.au or jour - timedelta(days=1), jour - timedelta(days=1))

    bilan = Bilan()
    passer = {j for j in args.passer if du <= j <= au and j.weekday() < 5}
    for j in sorted(set(args.passer) - passer):
        print(f"--passer {j:%d/%m/%Y} ignoré : hors de la période à lire.")
    fiches = copy.deepcopy(avant)
    voies = _voies_du_moniteur(env, bilan)
    lu = lire_moniteur(du, au, args.cache, passer, voies) if du <= au else Lecture()
    if du <= au:
        controler_lecture(lu, du, passer)
    for j in sorted(j for j in passer if j <= lu.jusqu_au):
        bilan.pannes.append(f"Moniteur du {j:%d/%m/%Y} non lu : jour sauté à la demande (--passer), "
                            "ses avis sont à lire à la main.")
    if lu.panne:
        bilan.pannes.append(lu.panne)
    if voies and voies.panne_relais:
        bilan.pannes.append(f"Relais du Moniteur sans réponse ({voies.panne_relais}).")
    if lu.a_relire:
        debut, fin = lu.a_relire
        bilan.pannes.append(f"Aucun numéro du {debut:%d/%m/%Y} au {fin:%d/%m/%Y} : "
                            "ces jours seront relus la prochaine fois.")
    # Le lien n'en dépend pas, mais un en-tête non reconnu peut se glisser dans un avis.
    lus = lu.avis + lu.faillites
    sans_page = bool(lus) and not any(a.page for a in lus)
    if sans_page:
        bilan.pannes.append("Aucun avis lu ne porte de page imprimée : l’en-tête du Moniteur a-t-il changé ? "
                            "Relire les nouvelles fiches.")
    ouvrables = _jours_ouvrables(du, au, passer)
    # Des 404 partout, ou une panne dès le premier jour : rien ne prouve que la période est lue.
    muet = bool(ouvrables) and not lu.numeros
    if muet:
        bilan.pannes.append(f"Aucun numéro du Moniteur lu du {du:%d/%m/%Y} au {au:%d/%m/%Y} : "
                            "la période reste à lire.")
    lecture_bloquee = muet or bool(lu.panne and lu.jusqu_au < du)
    if not lecture_bloquee and lu.jusqu_au and lu.jusqu_au >= du:
        bilan.periode = f"lu du {du:%d/%m/%Y} au {lu.jusqu_au:%d/%m/%Y}, {lu.numeros} numéro(s)"
        if voies and voies.par_relais:
            bilan.periode += f", dont {voies.par_relais} par le relais"
        if lu.sans_numero:
            bilan.periode += ", sans numéro : " + ", ".join(f"{j:%d/%m/%Y}" for j in lu.sans_numero)
        dernier = max(dernier or lu.jusqu_au, lu.jusqu_au)
    elif du <= au:
        bilan.periode = "aucun nouveau jour lu"
    dernier = dernier or min(du - timedelta(days=1), au)

    identite = Identites(cle_bnb, _acces_bce(env))
    bilan.ecarts = integrer(fiches, lu, exclus, identite, bilan)
    bilan.exclus = len(exclus & set(avant))
    for bce in exclus:
        fiches.pop(bce, None)
    for bce in [b for b, d in fiches.items() if dossiers.a_retirer(d, jour)]:
        d = fiches.pop(bce)
        if bce in avant:
            bilan.retires.append(d)

    discordants = completer_comptes(fiches, avant, jour, cle_bnb, identite, lu.faillites, bilan)
    _signaler_panne(bilan, "Identification BNB", len(identite.pannes), identite.echecs >= ECHECS_DE_SUITE)
    _signaler_panne(bilan, "Identification BCE", len(identite.pannes_bce), identite.echecs_bce >= ECHECS_DE_SUITE)
    completer_registre(fiches, jour, env, bilan)
    rechercher_web(fiches, jour, env.get("ANTHROPIC_API_KEY", "").strip() or None,
                   args.max_recherches, discordants, bilan)

    # Comparé au nombre enregistré : des fichiers absents de la branche ne se voient pas autrement.
    if enregistres is not None:
        attendus = enregistres - len((exclus | {d["bce"] for d in bilan.retires}) & set(avant))
        perdus = attendus - len(set(avant) & set(fiches))
        if perdus > PERTE_TOLEREE * attendus:
            raise Refus(f"{perdus} dossiers sur {attendus} ont disparu : données suspectes. Si c’est voulu, "
                        "retirer « dossiers » d’etat.json.")

    bilan.nouveaux = sorted(set(fiches) - set(avant))
    bilan.ajouts = [(bce, a) for bce, d in sorted(fiches.items()) if bce in avant
                    for a in d["avis"] if a not in avant[bce]["avis"]]
    # Rédigé avant d'écrire : une erreur ici ne doit pas laisser des données sans compte rendu.
    texte = recapitulatif(bilan, fiches, jour)

    args.ecriture = True
    dossiers.enregistrer(args.donnees, fiches, {
        "dernier_jour_lu": dernier.isoformat(), "mis_a_jour": jour.isoformat(), "dossiers": len(fiches)})
    for bce in set(avant) - set(fiches):
        (args.donnees / f"{bce.replace('.', '')}.json").unlink(missing_ok=True)

    print(f"Moniteur : {bilan.periode}.")
    print(f"Dossiers : {len(fiches)}, dont {len(bilan.nouveaux)} nouveaux ; "
          f"{len(set(avant) - set(fiches))} supprimés.")
    for e, _ in bilan.ecarts:
        print(f"Écart {e.reference} : {e.motif}")
    for panne in bilan.pannes:  # sans nom de société : le journal est public
        print(f"Panne : {panne}")
    print(f"À vérifier : {len(bilan.a_verifier)}.")
    return texte, not (lecture_bloquee or sans_page)


def main(argv: list[str] | None = None, env: dict | None = None) -> int:
    args = _arguments(argv)
    env = os.environ if env is None else env
    args.ecriture = False
    try:
        texte, lu = mettre_a_jour(args, env)
        if args.recap:
            try:
                args.recap.write_text(texte, encoding="utf-8", newline="\n")
            except OSError as erreur:  # les données sont écrites : la mise à jour reste acquise
                print(f"Récapitulatif non enregistré ({type(erreur).__name__}).", file=sys.stderr)
        parti = envoyer_recap(texte, env, poster, args.today)
    except Refus as refus:
        print(f"Rien n’a été écrit. {refus}", file=sys.stderr)
        return 2
    except Exception as erreur:
        # Ni message ni trace : ils peuvent contenir des données. Seul l'endroit du code est donné.
        lieu = traceback.extract_tb(erreur.__traceback__)[-1]
        etat = ("L’écriture des données avait commencé : elles peuvent être partielles, ne rien publier."
                if args.ecriture else "Rien n’a été écrit.")
        print(f"Échec inattendu : {type(erreur).__name__} "
              f"({Path(lieu.filename).name}, ligne {lieu.lineno}). {etat}", file=sys.stderr)
        return 1
    configure = any(env.get(nom, "").strip() for nom in VARIABLES)
    return 0 if lu and (parti or not configure) else 3


if __name__ == "__main__":
    raise SystemExit(main())
