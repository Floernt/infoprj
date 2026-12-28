# -*- coding: utf-8 -*-
"""Chaîne hebdomadaire : avis réels des cas d'essai, BNB, Claude et Lettermint factices."""
import json
import sys
import urllib.error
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
    assert etat(tmp_path) == {"dernier_jour_lu": "2026-12-28", "mis_a_jour": JOUR}
    texte = recap(tmp_path)
    assert "Clé BNB absente" in texte and "Clé Claude absente" in texte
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
    assert len(web.appels) == 3
    assert {x["web"]["statut"] for x in fiches(tmp_path).values()} == {"en_attente"}
    assert "Recherche web : 3 société(s) sans réponse ; arrêt après 3 échecs de suite." in recap(tmp_path)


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
    assert lancer(tmp_path, du=None) == 0
    assert etat(tmp_path) == {"dernier_jour_lu": "2026-10-13", "mis_a_jour": JOUR}
    assert fiches(tmp_path) == avant
    assert "aucun nouveau jour lu" in recap(tmp_path)


# --- Refus : rien n'est écrit ----------------------------------------------------

def test_numeros_sans_bloc_reconnu(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(maj.moniteur, "numeros", lambda du, au, cache=None: [
        (du + timedelta(days=i), 1, "page illisible") for i in range(4)])
    assert lancer(tmp_path) == 2
    assert not (tmp_path / "d").exists()
    assert "aucun bloc d’insolvabilité" in capsys.readouterr().err


@pytest.mark.parametrize("au, code", [("2026-10-15", 2), ("2026-10-14", 0)])
def test_quatre_jours_ouvrables_sans_numero(tmp_path, monkeypatch, au, code):
    monkeypatch.setattr(maj.moniteur, "numeros", lambda du, au, cache=None: [])
    assert lancer(tmp_path, du="2026-10-12", au=au) == code
    assert (tmp_path / "d").exists() == (code == 0)


def test_seuls_les_jours_vraiment_lus_comptent(tmp_path, monkeypatch):
    def numeros(du, au, cache=None):
        raise SourceIndisponible(date(2026, 10, 15), "essai")
        yield

    monkeypatch.setattr(maj.moniteur, "numeros", numeros)
    assert lancer(tmp_path, du="2026-10-12") == 0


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
    assert entetes["Idempotency-Key"] == "reprises-2026-12-29"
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
    assert lancer(tmp_path, env=COURRIEL) == 0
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
