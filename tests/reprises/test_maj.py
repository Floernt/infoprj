# -*- coding: utf-8 -*-
"""Chaîne hebdomadaire : avis réels des cas d'essai, BNB, Claude et Lettermint factices."""
import hashlib
import json
import sys
import urllib.error
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import maj_reprises as maj
from scripts.reprises.moniteur import SourceIndisponible

CAS = Path(__file__).parent / "avis"
JOUR = "2026-12-29"  # veille : dernier numéro des cas d’essai
CLES = {"BNB_CLE": "cle-bnb-fictive", "ANTHROPIC_API_KEY": "cle-claude-fictive"}
COURRIEL = {"LETTERMINT_TOKEN": "jeton-fictif", "RECAP_DE": "de@example.be",
            "RECAP_A": "a@example.be, b@example.be"}
ROOT_KOUTER, TRONQUE = "0870.878.173", "0554.830.003"


def numeros_des_cas(du, au, cache=None):
    for chemin in sorted(CAS.glob("*.txt")):
        publie, edition = chemin.stem.split("_")
        jour = date.fromisoformat(publie)
        if du <= jour <= au:
            yield jour, int(edition), chemin.read_text(encoding="utf-8")


def interdit(*args, **kwargs):
    raise AssertionError("accès réseau non prévu")


@pytest.fixture(autouse=True)
def hors_ligne(monkeypatch):
    monkeypatch.setattr(maj.moniteur, "numeros", numeros_des_cas)
    monkeypatch.setattr(maj.bnb, "appeler", interdit)
    monkeypatch.setattr(maj.bnb, "identite", lambda *a: None)
    monkeypatch.setattr(maj.registre, "appeler", interdit)
    monkeypatch.setattr(maj, "poster", interdit)
    monkeypatch.setattr(maj, "creer_client", interdit)


class Bnb:
    """Faux « completer » : des comptes pour tous, sauf réponses imposées par numéro."""

    def __init__(self, monkeypatch, panne_depuis=None, **forcees):
        self.appels, self.panne_depuis, self.forcees = [], panne_depuis, forcees
        self.marque = 1
        monkeypatch.setattr(maj.bnb, "completer", self)

    def __call__(self, d, cle, jour, ouvrir):
        self.appels.append(d["bce"])
        if self.panne_depuis and len(self.appels) >= self.panne_depuis:
            return "en_attente"
        if resultat := self.forcees.get("b" + d["bce"].replace(".", "")):
            return resultat
        d["comptes"] = {"statut": "ok", "consulte": jour.isoformat(), "marque": self.marque}
        return "ok"


class Web:
    """Faux « rechercher » et faux client qui compte un coût."""

    def __init__(self, monkeypatch, statut="ok"):
        self.appels, self.statut, self.cles = [], statut, []
        monkeypatch.setattr(maj, "creer_client", lambda cle: self.cles.append(cle) or SimpleNamespace())
        monkeypatch.setattr(maj.web, "rechercher", self)

    def __call__(self, d, client, jour):
        self.appels.append(d["bce"])
        client.dollars += 0.21
        if self.statut == "en_attente":
            return {"statut": "en_attente"}
        return {"statut": self.statut, "consulte": jour.isoformat()}


def lancer(tmp_path, *options, env=None, du="2026-08-24", au=None, today=JOUR):
    argv = ["--donnees", str(tmp_path / "d"), "--today", today, "--recap", str(tmp_path / "recap.txt")]
    argv += ["--du", du] if du else []
    argv += ["--au", au] if au else []
    return maj.main([*argv, *options], {} if env is None else env)


def fiches(tmp_path):
    return {d["bce"]: d for p in (tmp_path / "d").glob("*.json") if p.name != "etat.json"
            for d in [json.loads(p.read_text(encoding="utf-8"))]}


def etat(tmp_path):
    return json.loads((tmp_path / "d" / "etat.json").read_text(encoding="utf-8"))


def octets(tmp_path):
    return {p.name: p.read_bytes() for p in (tmp_path / "d").iterdir()}


def recap(tmp_path):
    return (tmp_path / "recap.txt").read_text(encoding="utf-8")


def fichier(tmp_path, bce):
    return tmp_path / "d" / f"{bce.replace('.', '')}.json"


# --- Cas ordinaires -------------------------------------------------------------

def test_sans_aucune_cle(tmp_path, capsys):
    assert lancer(tmp_path) == 0
    d = fiches(tmp_path)
    assert len(d) == 32
    assert {(x["comptes"]["statut"], x["web"]["statut"]) for x in d.values()} == {("en_attente", "en_attente")}
    assert etat(tmp_path) == {"dernier_jour_lu": "2026-12-28", "dossiers": 32, "mis_a_jour": JOUR}
    texte = recap(tmp_path)
    assert "Clé BNB absente" in texte and "Claude" not in texte
    assert "Récapitulatif non envoyé : LETTERMINT_TOKEN, RECAP_DE, RECAP_A manquant." in capsys.readouterr().out


def test_deux_executions_identiques(tmp_path, monkeypatch):
    Bnb(monkeypatch), Web(monkeypatch)
    assert lancer(tmp_path, "--max-recherches", "50", env=CLES) == 0
    avant = octets(tmp_path)
    assert lancer(tmp_path, env=CLES, du=None) == 0
    assert octets(tmp_path) == avant
    assert lancer(tmp_path, env=CLES) == 0  # relecture de tout : sans effet
    assert octets(tmp_path) == avant


def test_reprise_apres_le_dernier_jour_lu_jusqu_a_la_veille(tmp_path, monkeypatch):
    assert lancer(tmp_path, au="2026-10-13") == 0
    demandes = []
    monkeypatch.setattr(maj.moniteur, "numeros",
                        lambda du, au, cache=None: demandes.append((du, au)) or numeros_des_cas(du, au))
    assert lancer(tmp_path, du=None, au="2027-03-01") == 0
    assert demandes == [(date(2026, 10, 14), date(2026, 12, 28))]


def test_dernier_jour_lu_ne_recule_pas(tmp_path):
    assert lancer(tmp_path) == 0
    assert lancer(tmp_path, au="2026-10-13") == 0
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-28"


def test_recapitulatif(tmp_path):
    assert lancer(tmp_path, au="2026-10-13") == 0
    texte = recap(tmp_path)
    assert "Nouveaux dossiers" in texte
    assert "ROOT KOUTER (SA), 0870.878.173 : en cours" not in texte  # échu au 28/12
    assert "ROOT KOUTER (SA), 0870.878.173 : échéance du sursis dépassée depuis le 25/12/2026" in texte
    assert "https://www.ejustice.just.fgov.be/mopdf/2026/10/13_1.pdf#page=" in texte
    assert lancer(tmp_path, du=None) == 0
    texte = recap(tmp_path)
    assert "Prorogations et autres avis" in texte and "prorogation du sursis" in texte
    assert "Procédures terminées" in texte and "faillite" in texte


def test_ecarts_sans_nom_de_personne(tmp_path, capsys):
    assert lancer(tmp_path) == 0
    texte = recap(tmp_path)
    ligne = texte.split("Réf. 2026/143154 : ")[1].splitlines()
    assert ligne[0] == "personne physique, non reprise"
    assert ligne[1].strip().startswith("https://www.ejustice.just.fgov.be/mopdf/2026/")
    assert "#page=" in ligne[1]
    assert "Écart 2026/143154 : personne_physique" in capsys.readouterr().out


# --- Pannes --------------------------------------------------------------------

def test_bnb_en_panne_au_troisieme_dossier(tmp_path, monkeypatch):
    bnb = Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}) == 0
    ordre, bnb.appels, bnb.panne_depuis, bnb.marque = list(bnb.appels), [], 3, 2
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, du=None) == 0
    d = fiches(tmp_path)
    assert bnb.appels == ordre[:5]  # deux réussites, puis trois échecs et l'arrêt
    assert [d[b]["comptes"]["marque"] for b in bnb.appels] == [2, 2, 1, 1, 1]
    assert "Comptes BNB : 3 société(s) sans réponse ; arrêt après 3 échecs de suite." in recap(tmp_path)


def test_comptes_en_cours_chaque_semaine_les_autres_une_fois(tmp_path, monkeypatch):
    bnb = Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}) == 0
    assert len(bnb.appels) == 31  # CNL n’a pas de fiche
    bnb.appels = []
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, du=None) == 0
    assert len(bnb.appels) == 15


def test_bnb_reelle_sur_404(tmp_path, monkeypatch):
    monkeypatch.setattr(maj.bnb, "appeler", lambda url, entetes: None)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}) == 0
    statuts = [x["comptes"]["statut"] for x in fiches(tmp_path).values()]
    assert (statuts.count("absent"), statuts.count("en_attente")) == (31, 1)


def test_recherche_web_limitee_en_cours_d_abord(tmp_path, monkeypatch):
    web = Web(monkeypatch)
    assert lancer(tmp_path, env={"ANTHROPIC_API_KEY": "cle-x"}) == 0
    assert web.cles == ["cle-x"] and len(web.appels) == 10
    d = fiches(tmp_path)
    assert all(maj.dossiers.statut(d[b], date(2026, 12, 29)).etat == "en_cours" for b in web.appels)
    assert "Recherche sur le web : 10 société(s), 2,10 dollars." in recap(tmp_path)


def test_recherche_web_jamais_sur_un_dossier_clos(tmp_path, monkeypatch):
    web = Web(monkeypatch)
    assert lancer(tmp_path, "--max-recherches", "99", env={"ANTHROPIC_API_KEY": "x"}) == 0
    assert len(web.appels) == 22  # 15 en cours et 7 échus ; ni terminés ni vendus
    web.appels = []
    assert lancer(tmp_path, env={"ANTHROPIC_API_KEY": "x"}, du=None) == 0
    assert web.appels == []


def test_recherche_web_arretee_apres_trois_echecs(tmp_path, monkeypatch):
    web = Web(monkeypatch, "en_attente")
    assert lancer(tmp_path, env={"ANTHROPIC_API_KEY": "x"}) == 0
    assert len(web.appels) == 4  # trois en cours, puis un seul essai parmi les autres
    assert {x["web"]["statut"] for x in fiches(tmp_path).values()} == {"en_attente"}
    assert "Recherche web : 4 société(s) sans réponse ; arrêt après 3 échecs de suite." in recap(tmp_path)


def test_sdk_absent(tmp_path, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(maj.moniteur, "numeros", numeros_des_cas)
    monkeypatch.setitem(sys.modules, "anthropic", None)
    assert lancer(tmp_path, env={"ANTHROPIC_API_KEY": "x"}) == 0
    assert len(fiches(tmp_path)) == 32
    assert "Recherche web impossible (ModuleNotFoundError)" in recap(tmp_path)


def test_moniteur_indisponible_en_route(tmp_path, monkeypatch):
    def numeros(du, au, cache=None):
        yield from numeros_des_cas(du, date(2026, 10, 13))
        raise SourceIndisponible(date(2026, 10, 14), "essai") from OSError("essai")

    monkeypatch.setattr(maj.moniteur, "numeros", numeros)
    assert lancer(tmp_path) == 0
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-10-13"
    assert ROOT_KOUTER in fiches(tmp_path)
    assert "Moniteur du 14/10/2026 illisible (OSError)" in recap(tmp_path)


def test_moniteur_indisponible_des_le_premier_jour(tmp_path, monkeypatch):
    assert lancer(tmp_path, au="2026-10-13") == 0

    def numeros(du, au, cache=None):
        raise SourceIndisponible(du, "essai")
        yield

    monkeypatch.setattr(maj.moniteur, "numeros", numeros)
    avant = fiches(tmp_path)
    assert lancer(tmp_path, du=None) == 3
    assert etat(tmp_path) == {"dernier_jour_lu": "2026-10-13", "dossiers": len(avant), "mis_a_jour": JOUR}
    assert fiches(tmp_path) == avant
    assert "aucun nouveau jour lu" in recap(tmp_path)


# --- Refus : rien n'est écrit ----------------------------------------------------

def test_numeros_sans_bloc_reconnu(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(maj.moniteur, "numeros", lambda du, au, cache=None: [
        (du + timedelta(days=i), 1, "page illisible") for i in range(4)])
    assert lancer(tmp_path) == 2
    assert not (tmp_path / "d").exists()
    assert "aucun bloc d’insolvabilité" in capsys.readouterr().err


@pytest.mark.parametrize("au, code", [("2026-10-15", 2), ("2026-10-14", 3)])
def test_quatre_jours_ouvrables_sans_numero(tmp_path, monkeypatch, au, code):
    monkeypatch.setattr(maj.moniteur, "numeros", lambda du, au, cache=None: [])
    assert lancer(tmp_path, du="2026-10-12", au=au) == code
    assert (tmp_path / "d").exists() == (code == 3)


def test_seuls_les_jours_vraiment_lus_comptent(tmp_path, monkeypatch):
    def numeros(du, au, cache=None):
        raise SourceIndisponible(date(2026, 10, 15), "essai")
        yield

    monkeypatch.setattr(maj.moniteur, "numeros", numeros)
    assert lancer(tmp_path, du="2026-10-12") == 3


def test_plus_de_30_pour_cent_de_dossiers_perdus(tmp_path, monkeypatch, capsys):
    assert lancer(tmp_path) == 0
    avant = octets(tmp_path)
    monkeypatch.setattr(maj.dossiers, "integrer",
                        lambda d, avis, faillites=(): [d.pop(b) for b in sorted(d)[:10]] and set())
    assert lancer(tmp_path, du=None, au="2026-12-28", today="2027-01-04") == 2
    assert octets(tmp_path) == avant
    assert "10 dossiers sur 32" in capsys.readouterr().err


def test_retraits_prevus_ne_comptent_pas(tmp_path):
    assert lancer(tmp_path) == 0
    assert lancer(tmp_path, du=None, today="2028-06-01", au="2026-12-28") == 0
    assert fiches(tmp_path) == {}
    assert "Fiches retirées (plus de douze mois) (32)" in recap(tmp_path)
    assert list((tmp_path / "d").glob("*.json")) == [tmp_path / "d" / "etat.json"]


@pytest.mark.parametrize("contenu", ["{pas du json", "{}", '{"bce": "0999.999.922"}'])
def test_json_illisible_ou_mal_nomme(tmp_path, capsys, contenu):
    assert lancer(tmp_path) == 0
    fichier(tmp_path, ROOT_KOUTER).write_text(contenu, encoding="utf-8")
    avant = octets(tmp_path)
    capsys.readouterr()
    assert lancer(tmp_path, du=None) == 2
    assert octets(tmp_path) == avant
    sortie = capsys.readouterr()
    assert "0870878173" not in sortie.out + sortie.err


def test_ni_etat_ni_du(tmp_path, capsys):
    assert lancer(tmp_path, du=None) == 2
    assert not (tmp_path / "d").exists()
    assert "--du" in capsys.readouterr().err


def test_etat_illisible(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "etat.json").write_text("{", encoding="utf-8")
    assert lancer(tmp_path) == 2


# --- Exclusions ------------------------------------------------------------------

@pytest.mark.parametrize("valeur", [ROOT_KOUTER, "0870878173", f"{TRONQUE},\n{ROOT_KOUTER}  "])
def test_exclusion(tmp_path, capsys, valeur):
    assert lancer(tmp_path) == 0
    capsys.readouterr()
    assert lancer(tmp_path, env={"REPRISES_EXCLUSIONS": valeur}) == 0
    assert not fichier(tmp_path, ROOT_KOUTER).exists()
    assert "0870.878.173" not in recap(tmp_path)
    sortie = capsys.readouterr()
    assert "0870" not in sortie.out + sortie.err


@pytest.mark.parametrize("valeur", ["0870.878.174", "BE0870878173", "0870 878 173", "abc"])
def test_exclusion_invalide(tmp_path, capsys, valeur):
    assert lancer(tmp_path, env={"REPRISES_EXCLUSIONS": f"{TRONQUE} {valeur}"}) == 2
    assert not (tmp_path / "d").exists()
    erreur = capsys.readouterr().err
    assert "REPRISES_EXCLUSIONS" in erreur and "878" not in erreur


# --- Noms complétés par la BNB ----------------------------------------------------

CONNU = {"nom": "SOCIETE RETROUVEE", "forme": None, "adresse": None}


def test_forme_inconnue_sans_reponse_reste_ecartee(tmp_path):
    assert lancer(tmp_path, au="2026-09-10") == 0
    assert TRONQUE not in fiches(tmp_path)
    assert "Réf. 2026/135557 : nom ou forme" in recap(tmp_path)


def test_forme_inconnue_reprise_par_la_bnb(tmp_path, monkeypatch):
    autre = {"rue": "Autre rue 1", "cp": "1000", "commune": "Bruxelles", "province": "Bruxelles"}
    monkeypatch.setattr(maj.bnb, "identite", lambda bce, cle, ouvrir: {**CONNU, "adresse": autre})
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-09-10") == 0
    d = fiches(tmp_path)[TRONQUE]
    assert (d["nom"], d["forme"]) == ("SOCIETE RETROUVEE", None)
    # Autre code postal : le siège de l'avis reste, rien n'est effacé.
    assert (d["adresse"]["cp"], d["adresse"]["commune"]) == ("4607", "DALHEM")
    assert "2026/135557" not in recap(tmp_path)


def test_adresse_de_la_bnb_au_meme_code_postal(tmp_path, monkeypatch):
    meme = {"rue": "Rue Neuve 1", "cp": "4607", "commune": "Dalhem", "province": "Liège"}
    monkeypatch.setattr(maj.bnb, "identite",
                        lambda bce, cle, ouvrir: {**CONNU, "forme": "SRL", "adresse": meme})
    Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-09-10") == 0
    d = fiches(tmp_path)[TRONQUE]
    assert (d["forme"], d["adresse"]["rue"]) == ("SRL", "Rue Neuve 1")


def test_forme_inconnue_d_un_dossier_connu_sans_bnb(tmp_path, monkeypatch):
    monkeypatch.setattr(maj.bnb, "identite", lambda bce, cle, ouvrir: CONNU)
    assert lancer(tmp_path, au="2026-09-10") == 0
    nombre = len(fiches(tmp_path)[TRONQUE]["avis"])
    monkeypatch.setattr(maj.bnb, "identite", interdit)
    fichier(tmp_path, TRONQUE).write_text(
        json.dumps({**fiches(tmp_path)[TRONQUE], "avis": [
            {**fiches(tmp_path)[TRONQUE]["avis"][0], "jugement": "2026-01-01", "echeance": "2026-05-01"}]}),
        encoding="utf-8")
    assert lancer(tmp_path, au="2026-09-10") == 0
    assert len(fiches(tmp_path)[TRONQUE]["avis"]) == nombre + 1
    assert fiches(tmp_path)[TRONQUE]["nom"] == "SOCIETE RETROUVEE"


def test_dossier_sans_nom_identifie_avant_les_comptes(tmp_path, monkeypatch):
    assert lancer(tmp_path) == 0
    d = fiches(tmp_path)[ROOT_KOUTER]
    fichier(tmp_path, ROOT_KOUTER).write_text(json.dumps({**d, "nom": None}), encoding="utf-8")
    monkeypatch.setattr(maj.bnb, "identite", lambda bce, cle, ouvrir: CONNU)
    Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, du=None) == 0
    apres = fiches(tmp_path)[ROOT_KOUTER]
    assert (apres["nom"], apres["forme"], apres["adresse"]) == ("SOCIETE RETROUVEE", "SA", d["adresse"])


# --- Noms complétés par la BCE, quand la BNB ne peut pas ---------------------------

BCE = {"BCE_UTILISATEUR": "u", "BCE_MOT_DE_PASSE": "m"}
CEULEMANS = {"nom": "Cabinet d'Etude en gestion, expertise-comptable et conseil fiscal Ceulemans & Partners",
             "forme": "SRL", "adresse": None}


def sans_registre(monkeypatch, identite):
    monkeypatch.setattr(maj.registre, "completer", lambda d, acces, jour, ouvrir: "absent")
    monkeypatch.setattr(maj.registre, "identite", identite)


def refuser(erreur):
    def identite(*args):
        raise erreur
    return identite


def test_forme_inconnue_reprise_par_la_bce_sans_cle_bnb(tmp_path, monkeypatch):
    sans_registre(monkeypatch, lambda bce, acces, ouvrir: CEULEMANS)
    assert lancer(tmp_path, env=BCE, au="2026-09-10") == 0
    d = fiches(tmp_path)[TRONQUE]
    assert (d["nom"], d["forme"], d["adresse"]["cp"]) == (CEULEMANS["nom"], "SRL", "4607")
    assert "2026/135557" not in recap(tmp_path)


def test_la_bnb_passe_avant_la_bce(tmp_path, monkeypatch):
    monkeypatch.setattr(maj.bnb, "identite", lambda bce, cle, ouvrir: CONNU)
    sans_registre(monkeypatch, interdit)
    Bnb(monkeypatch)
    assert lancer(tmp_path, env={**BCE, "BNB_CLE": "x"}, au="2026-09-10") == 0
    assert fiches(tmp_path)[TRONQUE]["nom"] == "SOCIETE RETROUVEE"


def test_un_autre_nom_a_la_bce_n_est_pas_repris(tmp_path, monkeypatch):
    sans_registre(monkeypatch, lambda bce, acces, ouvrir: CONNU)
    assert lancer(tmp_path, env=BCE, au="2026-09-10") == 0
    assert TRONQUE not in fiches(tmp_path)
    ligne = recap(tmp_path).split("Réf. 2026/135557")[1].splitlines()[0]
    assert "le nom à la BCE n’est pas celui de l’avis" in ligne and "RETROUVEE" not in recap(tmp_path)


def test_identite_bce_en_panne_signalee(tmp_path, monkeypatch):
    sans_registre(monkeypatch, refuser(OSError("secret")))
    assert lancer(tmp_path, env=BCE, au="2026-09-10") == 0
    texte = recap(tmp_path)
    assert TRONQUE not in fiches(tmp_path) and "secret" not in texte
    assert "Identification BCE : 1 société(s) sans réponse" in texte
    assert "la BCE n’a pas répondu, à relire avec --du" in texte.split("Réf. 2026/135557")[1].splitlines()[0]


def test_identite_bce_refusee_n_insiste_pas(tmp_path, monkeypatch):
    identites = maj.Identites(None, ("u", "m"))
    appels = []

    def identite(*args):
        appels.append(1)
        raise maj.registre.Blocage("identifiants refusés")

    monkeypatch.setattr(maj.registre, "identite", identite)
    assert identites.par_la_bce("1", "A") is None and identites.par_la_bce("2", "B") is None
    assert len(appels) == 1 and identites.pannes_bce == {"1", "2"}


# --- Discordance ------------------------------------------------------------------

def test_discordance_d_un_nouveau_dossier(tmp_path, monkeypatch):
    Bnb(monkeypatch, b0870878173="discordance")
    web = Web(monkeypatch)
    assert lancer(tmp_path, "--max-recherches", "99", env=CLES) == 0
    assert ROOT_KOUTER not in fiches(tmp_path) and ROOT_KOUTER not in web.appels
    assert "ROOT KOUTER (SA), 0870.878.173 : NON PUBLIÉ" in recap(tmp_path)


def test_discordance_d_un_dossier_connu_garde_les_avis_du_moniteur(tmp_path, monkeypatch):
    """La fin d'une procédure ne doit pas se perdre parce que la BNB écrit le nom autrement."""
    bnb = Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13") == 0
    avant = fiches(tmp_path)[ROOT_KOUTER]
    bnb.forcees["b0870878173"] = "discordance"
    d = dict(avant, avis=[dict(avant["avis"][0], jugement="2026-09-01", echeance="2027-06-01")])
    fichier(tmp_path, ROOT_KOUTER).write_text(json.dumps(d), encoding="utf-8")
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13", today="2026-10-14") == 0
    apres = fiches(tmp_path)[ROOT_KOUTER]
    assert len(apres["avis"]) == 2 and apres["comptes"] == avant["comptes"]
    assert "0870.878.173 : le nom à la BNB a changé ou diffère" in recap(tmp_path)


def test_discordance_avec_nom_change_rend_la_version_precedente(tmp_path, monkeypatch):
    bnb = Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13") == 0
    d = fiches(tmp_path)[ROOT_KOUTER]
    ancien = dict(d, nom="TOUT AUTRE NOM",
                  avis=[dict(d["avis"][0], jugement="2026-09-01", echeance="2027-06-01")])
    fichier(tmp_path, ROOT_KOUTER).write_text(json.dumps(ancien), encoding="utf-8")
    bnb.forcees["b0870878173"] = "discordance"
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13", today="2026-10-14") == 0
    assert fiches(tmp_path)[ROOT_KOUTER] == ancien
    texte = recap(tmp_path)
    assert "version précédente" in texte and "avis non pris en compte : https://" in texte


# --- Courriel et sortie -----------------------------------------------------------

def test_courriel(tmp_path, monkeypatch, capsys):
    envois = []
    monkeypatch.setattr(maj, "poster", lambda *a: envois.append(a) or 202)
    assert lancer(tmp_path, env=COURRIEL) == 0
    [(url, entetes, corps)] = envois
    assert url == "https://api.lettermint.co/v1/send"
    assert entetes["x-lettermint-token"] == "jeton-fictif"
    empreinte = hashlib.sha256(recap(tmp_path).encode("utf-8")).hexdigest()[:12]
    assert entetes["Idempotency-Key"] == f"reprises-2026-12-29-{empreinte}"
    corps = json.loads(corps)
    assert corps["to"] == ["a@example.be", "b@example.be"] and corps["from"] == "de@example.be"
    assert corps["text"] == recap(tmp_path) and corps["subject"]
    sortie = capsys.readouterr()
    assert "example.be" not in sortie.out + sortie.err and "jeton" not in sortie.out + sortie.err


@pytest.mark.parametrize("reponse", [
    200, OSError("corps secret a@example.be"),
    urllib.error.HTTPError("u", 422, "corps secret", None, None)])
def test_envoi_rate_n_annule_rien(tmp_path, monkeypatch, capsys, reponse):
    def poster(*a):
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    monkeypatch.setattr(maj, "poster", poster)
    assert lancer(tmp_path, env=COURRIEL) == 3
    assert len(fiches(tmp_path)) == 32
    sortie = capsys.readouterr()
    assert "non envoyé" in sortie.err and "secret" not in sortie.err


def noms(tmp_path):
    return {n for d in fiches(tmp_path).values()
            for n in [d["nom"], *(p["nom"] for p in d["praticiens"])] if n}


def test_aucun_nom_dans_la_sortie(tmp_path, monkeypatch, capsys):
    bnb = Bnb(monkeypatch, b0870878173="discordance")
    Web(monkeypatch, "en_attente")
    assert lancer(tmp_path, env=CLES) == 0
    bnb.panne_depuis = 1
    assert lancer(tmp_path, env=CLES) == 0
    sortie = capsys.readouterr()
    assert noms(tmp_path)
    for nom in noms(tmp_path) | {"ROOT KOUTER"}:
        assert nom not in sortie.out + sortie.err


@pytest.mark.parametrize("cible", ["lire_numero", "recapitulatif"])
def test_erreur_inattendue_sans_donnees(tmp_path, monkeypatch, capsys, cible):
    def casse(*a, **k):
        raise KeyError("ROOT KOUTER")

    monkeypatch.setattr(maj, cible, casse)
    assert lancer(tmp_path) == 1
    assert not (tmp_path / "d").exists()
    sortie = capsys.readouterr()
    assert "KeyError" in sortie.err and "test_maj.py" in sortie.err
    assert "ROOT" not in sortie.out + sortie.err and "Traceback" not in sortie.err


def test_lancement_direct():
    import subprocess

    script = Path(maj.__file__)
    lance = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, cwd=script.parent)
    assert lance.returncode == 0


# --- Codes de sortie ------------------------------------------------------------

@pytest.mark.parametrize("au", ["2026-10-14", "2026-10-16"])
def test_aucun_numero_un_jour_ouvrable(tmp_path, monkeypatch, capsys, au):
    """Des 404 ne valent pas lecture : la période reste à relire et la tâche passe au rouge."""
    assert lancer(tmp_path, au="2026-10-13") == 0
    monkeypatch.setattr(maj.moniteur, "numeros", lambda du, au, cache=None: [])
    capsys.readouterr()
    assert lancer(tmp_path, du=None, au=au) == 3
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-10-13"
    assert "Aucun numéro du Moniteur lu" in capsys.readouterr().out


def test_fin_de_semaine_sans_numero(tmp_path, monkeypatch):
    assert lancer(tmp_path, au="2026-10-16") == 0
    assert lancer(tmp_path, du=None, au="2026-10-18") == 0
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-10-18"


@pytest.mark.parametrize("env", [{"RECAP_A": "a@example.be"}, {"LETTERMINT_TOKEN": "j", "RECAP_DE": "d"}])
def test_courriel_configure_en_partie(tmp_path, env):
    assert lancer(tmp_path, env=env) == 3
    assert len(fiches(tmp_path)) == 32


def test_pannes_dans_le_journal(tmp_path, capsys):
    assert lancer(tmp_path) == 0
    sortie = capsys.readouterr().out
    assert "Panne : Clé BNB absente" in sortie and "Claude" not in sortie


def test_cle_d_idempotence_suit_le_texte(tmp_path, monkeypatch):
    cles = []
    monkeypatch.setattr(maj, "poster", lambda url, entetes, corps: cles.append(entetes["Idempotency-Key"]) or 202)
    assert lancer(tmp_path, env=COURRIEL) == 0
    assert lancer(tmp_path, env=COURRIEL, du=None) == 0
    assert cles[0] != cles[1]


@pytest.mark.parametrize("quand, attendu", [("avant", "Rien n’a été écrit"), ("pendant", "avait commencé")])
def test_erreur_dit_si_l_ecriture_avait_commence(tmp_path, monkeypatch, capsys, quand, attendu):
    def casse(*a, **k):
        raise OSError("ROOT KOUTER")

    monkeypatch.setattr(maj.dossiers, "enregistrer" if quand == "pendant" else "integrer", casse)
    assert lancer(tmp_path) == 1
    erreur = capsys.readouterr().err
    assert attendu in erreur and "ROOT" not in erreur


def test_du_trop_tardif_ramene_au_lendemain(tmp_path, monkeypatch, capsys):
    assert lancer(tmp_path, au="2026-10-13") == 0
    demandes = []
    monkeypatch.setattr(maj.moniteur, "numeros",
                        lambda du, au, cache=None: demandes.append(du) or numeros_des_cas(du, au))
    assert lancer(tmp_path, du="2026-11-20") == 0
    assert demandes == [date(2026, 10, 14)]
    assert "--du ramené au 14/10/2026" in capsys.readouterr().out


def test_exclusion_levee_puis_du_ancien(tmp_path):
    assert lancer(tmp_path, env={"REPRISES_EXCLUSIONS": ROOT_KOUTER}) == 0
    assert lancer(tmp_path, du=None) == 0
    assert ROOT_KOUTER not in fiches(tmp_path)
    assert lancer(tmp_path, du="2026-10-01") == 0
    assert ROOT_KOUTER in fiches(tmp_path)


def test_fiche_retiree_avec_son_lien(tmp_path):
    assert lancer(tmp_path) == 0
    assert lancer(tmp_path, du=None, au="2026-12-28", today="2028-06-01") == 0
    bloc = recap(tmp_path).split("Fiches retirées")[1]
    assert bloc.splitlines()[2].strip().startswith("https://www.ejustice.just.fgov.be/mopdf/")


# --- Rotation -------------------------------------------------------------------

def semaines(tmp_path, env, nombre, *options):
    for n in range(nombre):
        jour = date(2026, 12, 29) + timedelta(weeks=n)
        assert lancer(tmp_path, *options, env=env, du=None, au="2026-12-28", today=jour.isoformat()) == 0


def premiers_en_cours(tmp_path, nombre=3):
    return sorted(b for b, d in fiches(tmp_path).items()
                  if maj.dossiers.statut(d, date(2026, 12, 29)).etat == "en_cours")[:nombre]


def durablement_en_tete(tmp_path):
    """Les trois premiers dossiers en cours ; tous les « en cours » le restent des mois."""
    en_cours = premiers_en_cours(tmp_path, 99)
    for bce in en_cours:
        d = fiches(tmp_path)[bce]
        d["avis"] = [dict(a, echeance="2027-12-31") for a in d["avis"]]
        fichier(tmp_path, bce).write_text(json.dumps(d), encoding="utf-8")
    return en_cours[:3]


def test_trois_comptes_toujours_illisibles_ne_bloquent_pas_les_autres(tmp_path, monkeypatch):
    assert lancer(tmp_path) == 0
    malades = durablement_en_tete(tmp_path)
    bnb = Bnb(monkeypatch, **{"b" + b.replace(".", ""): "en_attente" for b in malades})
    semaines(tmp_path, {"BNB_CLE": "x"}, 32)
    restent = {b for b, d in fiches(tmp_path).items()
               if d["comptes"]["statut"] == "en_attente" and maj.dossiers.publiable(d)}
    assert restent == set(malades) and bnb.appels


def test_trois_recherches_toujours_en_echec_ne_bloquent_pas_les_autres(tmp_path, monkeypatch):
    assert lancer(tmp_path) == 0
    malades = durablement_en_tete(tmp_path)
    web = Web(monkeypatch)
    monkeypatch.setattr(maj.web, "rechercher", lambda d, client, jour: (
        {"statut": "en_attente"} if d["bce"] in malades else web(d, client, jour)))
    semaines(tmp_path, {"ANTHROPIC_API_KEY": "x"}, 24, "--max-recherches", "5")
    assert set(web.appels) >= {
        b for b, d in fiches(tmp_path).items() if b not in malades and maj.dossiers.publiable(d)
        and maj.dossiers.statut(d, date(2026, 12, 29)).etat == "en_cours"}


def test_ordre_en_cours_d_abord_et_stable_dans_la_semaine(tmp_path, monkeypatch):
    bnb = Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}) == 0
    premier, bnb.appels = bnb.appels, []
    assert lancer(tmp_path / "bis", env={"BNB_CLE": "x"}) == 0
    assert bnb.appels == premier
    d = fiches(tmp_path)
    etats = [maj.dossiers.statut(d[b], date(2026, 12, 29)).etat == "en_cours" for b in premier]
    assert etats == sorted(etats, reverse=True)


# --- Discordance après un nom réécrit --------------------------------------------

def vieillir(tmp_path, bce, **champs):
    """Récrit la fiche avec un seul avis ancien : celui du Moniteur redevient nouveau."""
    d = fiches(tmp_path)[bce]
    d = dict(d, avis=[dict(d["avis"][0], jugement="2026-09-01", echeance="2027-06-01")], **champs)
    fichier(tmp_path, bce).write_text(json.dumps(d), encoding="utf-8")
    return d


def test_meme_nom_ecrit_autrement(tmp_path, monkeypatch):
    bnb = Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13") == 0
    vieillir(tmp_path, ROOT_KOUTER, nom="Root  Kouter")
    fichier_ = fiches(tmp_path)[ROOT_KOUTER]
    bnb.forcees["b0870878173"] = "discordance"
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13", today="2026-10-14") == 0
    assert len(fiches(tmp_path)[ROOT_KOUTER]["avis"]) == len(fichier_["avis"]) + 1
    assert "version précédente" not in recap(tmp_path)


def test_version_precedente_garde_la_faillite_du_lot(tmp_path, monkeypatch):
    assert lancer(tmp_path, au="2026-10-13") == 0
    vieillir(tmp_path, ROOT_KOUTER, nom="TOUT AUTRE NOM")
    modele = next(a for jour, edition, texte in numeros_des_cas(date(2026, 8, 24), date(2026, 12, 28))
                  for a in maj.faillites(texte, jour.isoformat(), edition))
    faillite = replace(modele, bce=ROOT_KOUTER, jugement="2026-10-01", publie="2026-10-13")
    monkeypatch.setattr(maj, "faillites", lambda texte, publie, edition: [faillite])
    Bnb(monkeypatch, b0870878173="discordance")
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13", today="2026-10-14") == 0
    d = fiches(tmp_path)[ROOT_KOUTER]
    assert d["nom"] == "TOUT AUTRE NOM"
    assert [a["type"] for a in d["avis"]] == ["ouverture", "fin_faillite"]
    assert "Procédures terminées" in recap(tmp_path)


# --- Identification à la BNB ------------------------------------------------------

def test_identite_en_panne_signalee(tmp_path, monkeypatch, capsys):
    monkeypatch.undo()
    monkeypatch.setattr(maj.moniteur, "numeros", numeros_des_cas)
    monkeypatch.setattr(maj.bnb, "appeler", lambda url, entetes: (_ for _ in ()).throw(OSError("secret")))
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-09-10") == 0
    texte = recap(tmp_path)
    assert "Identification BNB : 1 société(s) sans réponse" in texte
    assert "la BNB n’a pas répondu" in texte.split("Réf. 2026/135557")[1].splitlines()[0]
    assert "Panne : Identification BNB" in capsys.readouterr().out


@pytest.mark.parametrize("reponse", [None, b"[]"])
def test_societe_inconnue_a_la_bnb_n_est_pas_une_panne(tmp_path, monkeypatch, reponse):
    monkeypatch.undo()
    monkeypatch.setattr(maj.moniteur, "numeros", numeros_des_cas)
    monkeypatch.setattr(maj.bnb, "appeler", lambda url, entetes: reponse)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-09-10") == 0
    assert "Identification BNB" not in recap(tmp_path)


def test_identite_arretee_apres_trois_echecs(tmp_path, monkeypatch):
    assert lancer(tmp_path) == 0
    for bce, d in list(fiches(tmp_path).items()):
        fichier(tmp_path, bce).write_text(json.dumps({**d, "nom": None}), encoding="utf-8")
    appels = []

    def identite(bce, cle, ouvrir):
        appels.append(bce)
        try:
            ouvrir("u/references", {})
        except OSError:
            return None

    monkeypatch.setattr(maj.bnb, "identite", identite)
    monkeypatch.setattr(maj.bnb, "appeler", lambda url, entetes: (_ for _ in ()).throw(OSError()))
    Bnb(monkeypatch)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, du=None) == 0
    assert len(appels) == 3
    assert "arrêt après 3 échecs de suite" in recap(tmp_path)


def test_un_dossier_sans_nom_ne_remet_pas_le_compteur_a_zero(tmp_path, monkeypatch):
    assert lancer(tmp_path) == 0
    appels = []

    def completer(d, cle, jour, ouvrir):
        appels.append(d["bce"])
        return "en_attente"

    monkeypatch.setattr(maj.bnb, "completer", completer)
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, du=None) == 0
    deuxieme, appels[:] = appels[1], []
    d = fiches(tmp_path)[deuxieme]
    fichier(tmp_path, deuxieme).write_text(json.dumps({**d, "nom": None}), encoding="utf-8")
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, du=None) == 0
    assert len(appels) == 5  # échec, sans nom (ne compte ni n’efface), échec, échec, puis l’essai suivant


# --- Faillites rapportées --------------------------------------------------------

RETRAITS = CAS / "retraits"


def numeros_avec(cas, bce_lu, remplacements=()):
    """Les cas ordinaires, puis des avis de retrait dont le numéro devient celui d'un dossier."""
    def numeros(du, au, cache=None):
        yield from numeros_des_cas(du, au)
        if du <= date(2026, 12, 28) <= au:
            for nom in cas:
                texte = (RETRAITS / f"{nom}.txt").read_text(encoding="utf-8").replace(bce_lu, ROOT_KOUTER)
                for ancien, nouveau in remplacements:
                    texte = texte.replace(ancien, nouveau)
                yield date(2026, 12, 28), 2, texte
    return numeros


DATES = (("20 januari 2026", "10 november 2026"), ("22 januari 2026", "12 november 2026"),
         ("19 februari 2026", "10 december 2026"))


def test_faillite_rapportee_annule_la_fin(tmp_path, monkeypatch):
    monkeypatch.setattr(maj.moniteur, "numeros",
                        numeros_avec(["2026-01-29_1", "2026-03-02_1"], "0849.746.130", DATES))
    assert lancer(tmp_path, au="2026-10-13") == 0
    assert lancer(tmp_path, du=None) == 0
    d = fiches(tmp_path)[ROOT_KOUTER]
    assert [a["type"] for a in d["avis"]] == ["ouverture", "fin_faillite", "retrait_faillite"]
    assert maj.dossiers.statut(d, date(2026, 12, 20)).etat == "en_cours"
    texte = recap(tmp_path)
    assert "0870.878.173 : faillite rapportée, jugement du 10/12/2026" in texte.split("Prorogations et autres avis")[1]
    assert "une autre reste" not in texte
    avant = octets(tmp_path)
    assert lancer(tmp_path, du="2026-10-14") == 0
    assert octets(tmp_path) == avant


def test_autre_faillite_qui_demeure_signalee(tmp_path, monkeypatch):
    monkeypatch.setattr(maj.moniteur, "numeros", numeros_avec(
        ["2026-01-26_1", "2026-01-29_1", "2026-03-02_1"], "0849.746.130", DATES))
    assert lancer(tmp_path) == 0
    d = fiches(tmp_path)[ROOT_KOUTER]
    assert maj.dossiers.statut(d, date(2026, 12, 20)).fin == "fin_faillite"
    assert ("0870.878.173 : une faillite est rapportée, une autre reste au dossier"
            in recap(tmp_path).split("À vérifier")[1])


def test_retrait_en_prose_signale_pour_un_dossier_suivi(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(maj.moniteur, "numeros", numeros_avec(["2026-06-03_1", "2026-12-03_2"], "0874.112.629"))
    assert lancer(tmp_path) == 0
    texte = recap(tmp_path)
    # L'autre société, sans dossier, est ignorée comme une faillite ordinaire.
    assert "Réf. (1409) : faillite peut-être rapportée ou annulée" in texte and "(2828)" not in texte
    sortie = capsys.readouterr().out
    assert "Écart (1409) : retrait_inconnu" in sortie and "0870" not in sortie
    assert lancer(tmp_path, env={"REPRISES_EXCLUSIONS": ROOT_KOUTER}) == 0
    assert "(1409)" not in recap(tmp_path)


def test_version_precedente_garde_le_retrait(tmp_path, monkeypatch):
    assert lancer(tmp_path, au="2026-10-13") == 0
    vieillir(tmp_path, ROOT_KOUTER, nom="TOUT AUTRE NOM")
    [retrait], _ = maj.retraits((RETRAITS / "2026-03-02_1.txt").read_text(encoding="utf-8"), "2026-03-02", 1)
    monkeypatch.setattr(maj, "retraits", lambda texte, publie, edition: ([replace(
        retrait, bce=ROOT_KOUTER, jugement="2026-10-01", publie="2026-10-13", vise="2026-09-10")], []))
    Bnb(monkeypatch, b0870878173="discordance")
    assert lancer(tmp_path, env={"BNB_CLE": "x"}, au="2026-10-13", today="2026-10-14") == 0
    assert [a["type"] for a in fiches(tmp_path)[ROOT_KOUTER]["avis"]] == ["ouverture", "retrait_faillite"]


# --- Jours sans numéro ------------------------------------------------------------

BLOC = "Ondernemingsnummer: 0600.969.834\n2026/100001\n"


def calendrier(monkeypatch, sans=(), illisibles=(), texte=BLOC):
    """Un numéro par jour de semaine, sauf 404 (`sans`) ou panne ; rend les périodes demandées."""
    demandes = []
    sans, illisibles = ({date.fromisoformat(j) for j in x} for x in (sans, illisibles))

    def numeros(du, au, cache=None):
        demandes.append((du.isoformat(), au.isoformat()))
        for i in range((au - du).days + 1):
            jour = du + timedelta(days=i)
            if jour in illisibles:
                raise SourceIndisponible(jour, "essai") from UnicodeDecodeError("utf-8", b"x", 0, 1, "essai")
            if jour.weekday() < 5 and jour not in sans:
                yield jour, 1, texte

    monkeypatch.setattr(maj.moniteur, "numeros", numeros)
    return demandes


def test_404_en_fin_de_periode_relus_la_semaine_suivante(tmp_path, monkeypatch):
    calendrier(monkeypatch, sans=["2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"])
    assert lancer(tmp_path, du="2026-12-14", today="2026-12-28") == 0
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-21"
    texte = recap(tmp_path)
    assert "lu du 14/12/2026 au 21/12/2026" in texte
    assert "Aucun numéro du 22/12/2026 au 27/12/2026 : ces jours seront relus la prochaine fois." in texte
    demandes = calendrier(monkeypatch, sans=["2026-12-25", "2027-01-01"])
    assert lancer(tmp_path, du=None, today="2027-01-04") == 0
    assert demandes == [("2026-12-22", "2027-01-03")]
    # Noël, isolé en milieu de période, compte comme lu ; le Nouvel An, en fin de période, sera relu.
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-31"
    assert "7 numéro(s), sans numéro : 25/12/2026" in recap(tmp_path)
    demandes = calendrier(monkeypatch, sans=["2027-01-01"])
    assert lancer(tmp_path, du=None, today="2027-01-11") == 0
    assert demandes == [("2027-01-01", "2027-01-10")]
    assert etat(tmp_path)["dernier_jour_lu"] == "2027-01-10"


def test_404_puis_panne(tmp_path, monkeypatch):
    calendrier(monkeypatch, sans=["2026-12-16"], illisibles=["2026-12-17"])
    assert lancer(tmp_path, du="2026-12-14", today="2026-12-28") == 0
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-15"


def test_404_en_fin_de_relecture_ne_recule_pas(tmp_path, monkeypatch):
    calendrier(monkeypatch)
    assert lancer(tmp_path, du="2026-12-14", today="2026-12-28") == 0
    calendrier(monkeypatch, sans=["2026-12-17", "2026-12-18"])
    assert lancer(tmp_path, du="2026-12-14", au="2026-12-18", today="2026-12-28") == 0
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-27"


# --- Jour sauté à la demande --------------------------------------------------------

def test_jour_illisible_saute_a_la_demande(tmp_path, monkeypatch, capsys):
    demandes = calendrier(monkeypatch, illisibles=["2026-12-16"])
    assert lancer(tmp_path, du="2026-12-14", today="2026-12-28") == 0
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-15"
    assert lancer(tmp_path, du=None, today="2026-12-28") == 3  # arrêtée au même jour
    demandes.clear()
    assert lancer(tmp_path, "--passer", "2026-12-16", "--passer", "2026-06-01", du=None, today="2026-12-28") == 0
    assert demandes == [("2026-12-17", "2026-12-27")]
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-27"
    texte = recap(tmp_path)
    assert "Moniteur du 16/12/2026 non lu : jour sauté à la demande (--passer), ses avis sont à lire à la main." in texte
    sortie = capsys.readouterr().out
    assert "16/12/2026 non lu" in sortie and "--passer 01/06/2026 ignoré : hors de la période à lire." in sortie


def test_jours_sautes_au_milieu_et_en_fin(tmp_path, monkeypatch):
    demandes = calendrier(monkeypatch, sans=["2026-12-25"], illisibles=["2026-12-16", "2026-12-24"])
    assert lancer(tmp_path, "--passer=2026-12-16", "--passer=2026-12-24", du="2026-12-14", today="2026-12-28") == 0
    assert demandes == [("2026-12-14", "2026-12-15"), ("2026-12-17", "2026-12-23"), ("2026-12-25", "2026-12-27")]
    # Le jour sauté est acquis : il ne sera pas redemandé ; le 404 qui le suit le sera.
    assert etat(tmp_path)["dernier_jour_lu"] == "2026-12-24"


def test_seul_jour_de_la_periode_saute(tmp_path, monkeypatch):
    demandes = calendrier(monkeypatch)
    assert lancer(tmp_path, "--passer=2026-12-28", du="2026-12-28", today="2026-12-29") == 0
    assert demandes == [] and etat(tmp_path)["dernier_jour_lu"] == "2026-12-28"


# --- Page imprimée ------------------------------------------------------------------

def test_entete_change_signale_code_3(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(maj.moniteur, "numeros", lambda du, au, cache=None: (
        (j, e, t.replace("MONITEUR BELGE", "MONITEUR")) for j, e, t in numeros_des_cas(du, au)))
    assert lancer(tmp_path, au="2026-10-13") == 3
    assert "Aucun avis lu ne porte de page imprimée" in recap(tmp_path)
    assert "Panne : Aucun avis lu ne porte de page imprimée" in capsys.readouterr().out
    assert maj.dossiers.publiable(fiches(tmp_path)[ROOT_KOUTER])


# --- Garde-fou sur les données reçues -------------------------------------------------

def test_dossiers_disparus_de_la_branche(tmp_path, capsys):
    assert lancer(tmp_path) == 0
    assert etat(tmp_path)["dossiers"] == 32
    presents = sorted(p for p in (tmp_path / "d").glob("*.json") if p.name != "etat.json")
    for p in presents[:9]:
        p.unlink()
    assert lancer(tmp_path, du=None) == 0  # 9 sur 32 : toléré
    for p in presents[9:17]:
        p.unlink()
    avant = octets(tmp_path)
    capsys.readouterr()
    assert lancer(tmp_path, du=None) == 2
    assert octets(tmp_path) == avant
    assert "8 dossiers sur 23" in capsys.readouterr().err


def test_exclusions_et_retraits_ne_sont_pas_des_pertes(tmp_path):
    assert lancer(tmp_path) == 0
    exclus = " ".join(sorted(fiches(tmp_path))[:12])
    assert lancer(tmp_path, du=None, env={"REPRISES_EXCLUSIONS": exclus}) == 0
    assert len(fiches(tmp_path)) == etat(tmp_path)["dossiers"] == 20


def test_etat_sans_nombre_de_dossiers_pas_de_controle(tmp_path):
    assert lancer(tmp_path) == 0
    (tmp_path / "d" / "etat.json").write_text('{"dernier_jour_lu": "2026-12-28"}', encoding="utf-8")
    for p in sorted((tmp_path / "d").glob("0*.json"))[:25]:
        p.unlink()
    assert lancer(tmp_path, du=None) == 0


def test_client_claude_borne(monkeypatch):
    recus = {}
    monkeypatch.undo()
    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=lambda **o: recus.update(o)))
    maj.creer_client("cle-x")
    assert recus == {"api_key": "cle-x", "timeout": 600, "max_retries": 1}


# --- Banque-Carrefour -----------------------------------------------------------

BCE = {"BCE_UTILISATEUR": "utilisateur-fictif", "BCE_MOT_DE_PASSE": "secret-fictif"}


def registre_factice(monkeypatch, reponse):
    appels = []

    def completer(d, acces, jour, ouvrir):
        appels.append(d["bce"])
        resultat = reponse(d) if callable(reponse) else reponse
        if resultat == "ok":
            d["registre"] = {"statut": "ok", "consulte": jour.isoformat(), "situation": jour.isoformat()}
        return resultat

    monkeypatch.setattr(maj.registre, "completer", completer)
    return appels


def test_registre_lu_pour_les_fiches_publiables(tmp_path, monkeypatch):
    appels = registre_factice(monkeypatch, "ok")
    assert lancer(tmp_path, env=BCE) == 0
    d = fiches(tmp_path)
    assert set(appels) == {b for b, x in d.items() if maj.dossiers.publiable(x)}
    assert all(d[b]["registre"]["statut"] == "ok" for b in appels)
    # Ensuite, seuls les dossiers en cours sont relus.
    appels.clear()
    assert lancer(tmp_path, env=BCE, du=None) == 0
    assert set(appels) == {b for b, x in d.items() if maj.dossiers.publiable(x)
                           and maj.dossiers.statut(x, date.fromisoformat(JOUR)).etat == "en_cours"}


@pytest.mark.parametrize("env", [{}, {"BCE_UTILISATEUR": "x"}, {"BCE_MOT_DE_PASSE": "x"}])
def test_registre_sans_identifiants(tmp_path, monkeypatch, env):
    appels = registre_factice(monkeypatch, "ok")
    assert lancer(tmp_path, env=env) == 0
    assert not appels and "Identifiants BCE absents" in recap(tmp_path)


def test_registre_refus_general_arrete_tout(tmp_path, monkeypatch, capsys):
    def refuser(d):
        raise maj.registre.Blocage("identifiants refusés")

    appels = registre_factice(monkeypatch, refuser)
    assert lancer(tmp_path, env=BCE) == 0
    assert len(appels) == 1 and "BCE : identifiants refusés" in recap(tmp_path)
    assert "secret-fictif" not in "".join(capsys.readouterr()) + recap(tmp_path)


def test_registre_en_panne_garde_les_donnees(tmp_path, monkeypatch):
    registre_factice(monkeypatch, "ok")
    assert lancer(tmp_path, env=BCE) == 0
    avant = {b: x.get("registre") for b, x in fiches(tmp_path).items()}
    appels = registre_factice(monkeypatch, "en_attente")
    assert lancer(tmp_path, env=BCE, du=None) == 0
    assert len(appels) == maj.ECHECS_DE_SUITE and "BCE : 3 société(s) sans réponse" in recap(tmp_path)
    assert {b: x.get("registre") for b, x in fiches(tmp_path).items()} == avant


def test_registre_discordant_signale_sans_retirer_la_fiche(tmp_path, monkeypatch):
    registre_factice(monkeypatch, lambda d: "discordance" if d["bce"] == ROOT_KOUTER else "ok")
    assert lancer(tmp_path, env=BCE) == 0
    assert "registre" not in fiches(tmp_path)[ROOT_KOUTER]
    assert "rien n’en est repris" in recap(tmp_path)


# --- Relais du Moniteur -------------------------------------------------------

def lire_par(monkeypatch, voie):
    """« numeros » demande un seul numéro à « ouvrir », puis rend les cas d'essai."""
    def numeros(du, au, cache=None, ouvrir=None):
        try:
            ouvrir("https://www.ejustice.just.fgov.be/mopdf/2026/08/24_1.pdf")
        except OSError as erreur:
            raise maj.moniteur.SourceIndisponible(du, "coupé") from erreur
        yield from numeros_des_cas(du, au)

    def coupe(url):
        raise ConnectionResetError

    monkeypatch.setattr(maj.moniteur, "numeros", numeros)
    monkeypatch.setattr(maj.moniteur, "telecharger", coupe)
    monkeypatch.setattr(maj.moniteur, "telecharger_par_relais", voie)


def test_relais_utilise_quand_le_moniteur_coupe(tmp_path, monkeypatch, capsys):
    lire_par(monkeypatch, lambda url, jeton: b"%PDF-1.4\n%%EOF")
    assert lancer(tmp_path, env={"MONITEUR_JETON": "j" * 40 + "\n"}) == 0
    sortie = capsys.readouterr().out
    assert "dont 1 par le relais" in sortie and "Relais du Moniteur" not in sortie


def test_relais_en_panne_signale_sans_jeton(tmp_path, monkeypatch, capsys):
    def refuse(url, jeton):
        raise OSError(jeton)

    lire_par(monkeypatch, refuse)
    assert lancer(tmp_path, env={"MONITEUR_JETON": "j" * 40}) == 3
    sortie = capsys.readouterr()
    assert "(ConnectionResetError)" in sortie.out and "Relais du Moniteur sans réponse (OSError)." in sortie.out
    assert "jjjj" not in sortie.out + sortie.err


def test_relais_jeton_mal_forme(tmp_path, capsys):
    assert lancer(tmp_path, env={"MONITEUR_JETON": "mal colle"}) == 0
    sortie = capsys.readouterr()
    assert "MONITEUR_JETON est mal formé" in sortie.out and "mal colle" not in sortie.out + sortie.err
