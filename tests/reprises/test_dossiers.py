# -*- coding: utf-8 -*-
import json
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from datetime import date

import pytest

from scripts.reprises.dossiers import (
    a_retirer, charger, enregistrer, est_nouveau, integrer, lien_avis, est_fin, lies, province, publiable, statut,
)
from scripts.reprises.recap import _libelle, _situation
from tests.reprises.test_avis import avis, faillite, tout, toutes_faillites

JOUR = date(2026, 12, 28)
LIEGEOIS, ROOT_KOUTER = "0760.685.282", "0870.878.173"
IOTA, FLEURUS, CNL = "0471.482.554", "0440.592.608", "0680.595.649"


def dossiers_des_44_avis():
    d = {}
    integrer(d, tout()[0], toutes_faillites())
    return d


@pytest.fixture
def d():
    return dossiers_des_44_avis()


def test_stock_reel(d):
    assert len(d) == 32
    assert Counter(statut(x, JOUR).etat for x in d.values()) == {
        "en_cours": 15, "echeance_depassee": 7, "terminee": 9, "vente_autorisee": 1}


@pytest.mark.parametrize("bce", [
    "0726.950.068", "0778.622.265", "0863.314.549", "0725.446.568", "0768.858.127"])
def test_faillite_ordinaire_termine_le_dossier(d, bce):
    s = statut(d[bce], JOUR)
    assert (s.etat, s.fin, s.jours) == ("terminee", "fin_faillite", None)


def test_faillite_sans_dossier_ignoree():
    x = {}
    assert integrer(x, [], [faillite("2026/142527")]) == set() and x == {}


def test_faillite_du_meme_lot_quel_que_soit_l_ordre():
    ouverture = avis("2026/142564")
    fin = replace(faillite("2026/146764"), bce=ROOT_KOUTER)
    x = {}
    assert integrer(x, [ouverture], [fin]) == {ROOT_KOUTER}
    assert statut(x[ROOT_KOUTER], JOUR).etat == "terminee"


def test_faillite_ordinaire_n_ecrase_ni_identite_ni_praticiens():
    x = {}
    integrer(x, [avis("2026/142564")])
    avant = deepcopy(x[ROOT_KOUTER])
    sans_nom = replace(faillite("2026/146764"), bce=ROOT_KOUTER)
    autre = replace(
        sans_nom, jugement="2026-11-02", procedure="1", nom="AUTRE", forme="BV", rue="RUE AUTRE 1", cp="1000",
        praticiens=[{"nom": "CURATEUR", "ville": None}])
    assert integrer(x, [], [sans_nom, autre]) == {ROOT_KOUTER}
    apres = x[ROOT_KOUTER]
    assert {k: v for k, v in apres.items() if k != "avis"} == {k: v for k, v in avant.items() if k != "avis"}


def test_avis_suivant_sans_champ_garde_le_connu():
    x = {}
    integrer(x, [avis("2026/142564")])
    pauvre = replace(
        avis("2026/142564"), type="prorogation", jugement="2026-12-01", publie="2026-12-08",
        nom=None, forme=None, tribunal=None, activite=None, rue=None, cp=None, commune=None, praticiens=[])
    integrer(x, [pauvre])
    r = x[ROOT_KOUTER]
    assert (r["nom"], r["forme"], r["activite"]) == ("ROOT KOUTER", "SA", "hotellerie")
    assert r["adresse"]["rue"] == "AVENUE GEORGES LEMAITRE 26" and r["adresse"]["cp"] == "6041"
    assert r["praticiens"] and r["tribunal"]


def test_format_du_dossier(d):
    r = d["0404.057.854"]
    assert (r["bce"], r["nom"], r["forme"]) == ("0404.057.854", "DELIBARN WOMMELGEM", "NV")
    assert r["adresse"] == {
        "rue": "ANTOON VAN DER PLUYMSTRAAT 1", "cp": "2160", "commune": "WOMMELGEM", "province": "Anvers"}
    assert r["avis"] == [{
        "type": "ouverture", "publie": "2026-10-06", "edition": 1, "pdf_page": 184, "page": 53206,
        "reference": "2026/141355", "jugement": "2026-09-23", "echeance": "2027-01-23", "procedure": "20260061"}]
    assert r["comptes"] == r["web"] == {"statut": "en_attente"}


def test_vente_autorisee(d):
    assert statut(d["0554.830.003"], JOUR).etat == "vente_autorisee"


def test_vente_anterieure_a_la_derniere_ouverture_ne_compte_pas():
    x = {}
    vente = avis("(2396)")
    reouverture = replace(
        avis("2026/142564"), bce=vente.bce, jugement="2026-11-01", echeance="2027-02-01", publie="2026-11-08")
    integrer(x, [vente, reouverture])
    assert statut(x[vente.bce], JOUR).etat == "en_cours"


def test_nouvelle_ouverture_apres_une_fin():
    x = {}
    ouverture = avis("2026/142564")
    fin = replace(faillite("2026/146764"), bce=ROOT_KOUTER)
    integrer(x, [ouverture], [fin])
    integrer(x, [replace(ouverture, jugement="2026-12-20", echeance="2027-04-20", publie="2026-12-24")])
    s = statut(x[ROOT_KOUTER], JOUR)
    assert (s.etat, s.echeance, s.fin) == ("en_cours", "2027-04-20", None)


def test_prorogation_remplace_l_echeance(d):
    assert statut(d[LIEGEOIS], JOUR).echeance == "2027-03-18"


def test_avis_publie_deux_fois_compte_une_fois(d):
    assert [a["type"] for a in d[LIEGEOIS]["avis"]] == ["ouverture", "prorogation"]


def test_rejouer_ne_change_rien(d):
    d[ROOT_KOUTER]["comptes"] = {"statut": "ok", "consulte": "2027-01-04", "nace": "55100", "exercices": []}
    d[ROOT_KOUTER]["web"] = {"statut": "absent", "consulte": "2027-01-04"}
    avant = deepcopy(d)
    assert integrer(d, tout()[0], toutes_faillites()) == set()
    assert d == avant


def test_un_nouvel_avis_garde_l_enrichissement():
    x = {}
    integrer(x, [avis("2026/135257")])
    x[LIEGEOIS]["comptes"] = {"statut": "ok"}
    assert integrer(x, [avis("2026/154556")]) == {LIEGEOIS}
    assert x[LIEGEOIS]["comptes"] == {"statut": "ok"}


def test_avis_tardif_n_est_pas_une_nouveaute(d):
    assert statut(d[IOTA], date(2026, 9, 17)).etat == "echeance_depassee"
    assert not est_nouveau(d[IOTA], date(2026, 9, 18))


def test_nouveaute_sept_jours(d):
    assert est_nouveau(d[ROOT_KOUTER], date(2026, 10, 20))
    assert not est_nouveau(d[ROOT_KOUTER], date(2026, 10, 21))


def test_avis_anterieur_lu_apres_ne_recule_pas_l_echeance():
    x = {}
    integrer(x, [avis("2026/154556")])
    integrer(x, [avis("2026/135257")])
    assert statut(x[LIEGEOIS], JOUR).echeance == "2027-03-18"
    assert [a["type"] for a in x[LIEGEOIS]["avis"]] == ["ouverture", "prorogation"]


def test_avis_anterieur_ne_remplace_pas_l_identite():
    x = {}
    integrer(x, [avis("2026/154556")])
    integrer(x, [replace(avis("2026/135257"), nom="ANCIEN NOM")])
    assert x[LIEGEOIS]["nom"] == avis("2026/154556").nom


def test_jour_de_l_echeance_encore_en_cours(d):
    s = statut(d[ROOT_KOUTER], date(2026, 12, 25))
    assert (s.etat, s.jours) == ("en_cours", 0)
    assert statut(d[ROOT_KOUTER], date(2026, 12, 26)).etat == "echeance_depassee"


def test_fin_seule_non_publiable(d):
    assert not publiable(d[CNL]) and publiable(d[ROOT_KOUTER])


def test_publiable_des_que_le_lien_mene_a_l_avis():
    """Le lien n'utilise que la page du PDF : une page imprimée illisible ne masque rien."""
    x = {}
    integrer(x, [replace(avis("2026/142564"), page=None)])
    assert publiable(x[ROOT_KOUTER])
    x = {}
    integrer(x, [replace(avis("2026/142564"), pdf_page=None)])
    assert not publiable(x[ROOT_KOUTER])


def test_meme_siege(d):
    assert set(lies(d)["0466.105.487"]) >= {"0472.095.634", "0870.878.173"}
    assert "0466.105.487" not in lies(d)["0466.105.487"] and "0404.057.854" not in lies(d)


def test_retrait_douze_mois(d):
    assert a_retirer(d[FLEURUS], date(2027, 12, 19)) and not a_retirer(d[FLEURUS], date(2027, 12, 17))


def test_retrait_apres_vente_et_apres_echeance(d):
    vente = d["0554.830.003"]  # vente autorisée le 3/11/2026
    assert a_retirer(vente, date(2027, 11, 4)) and not a_retirer(vente, date(2027, 11, 3))
    assert a_retirer(d[ROOT_KOUTER], date(2027, 12, 26)) and not a_retirer(d[ROOT_KOUTER], date(2027, 12, 25))


def test_province():
    codes = ("1000", "1380", "2160", "3500", "4821", "5550", "6041", "7640", "9051", "1500", "3440", "6700", "8400")
    assert [province(c) for c in codes] == [
        "Bruxelles", "Brabant wallon", "Anvers", "Limbourg", "Liège", "Namur", "Hainaut", "Hainaut",
        "Flandre orientale", "Brabant flamand", "Brabant flamand", "Luxembourg", "Flandre occidentale"]


def test_lien_avis(d):
    assert lien_avis(d["0404.057.854"]["avis"][0]) == (
        "https://www.ejustice.just.fgov.be/mopdf/2026/10/06_1.pdf#page=184")


def test_enregistrer_puis_charger(d, tmp_path):
    rep = tmp_path / "reprises"
    enregistrer(rep, d, {"dernier_jour_lu": "2026-12-28", "mis_a_jour": "2026-12-28"})
    assert charger(rep) == d
    assert len(list(rep.iterdir())) == 33 and (rep / "0404057854.json").exists()
    assert json.loads((rep / "etat.json").read_text(encoding="utf-8"))["dernier_jour_lu"] == "2026-12-28"
    premier = {f.name: f.read_bytes() for f in rep.iterdir()}
    enregistrer(rep, charger(rep), {"mis_a_jour": "2026-12-28", "dernier_jour_lu": "2026-12-28"})
    assert {f.name: f.read_bytes() for f in rep.iterdir()} == premier


@pytest.mark.parametrize("contenu", [b"{", b"\xff\xfe", b"[]", b"{}"])
def test_json_illisible_signale_et_ignore(tmp_path, capsys, contenu):
    x = {}
    integrer(x, [avis("2026/142564")])
    enregistrer(tmp_path, x, {})
    (tmp_path / "0000000000.json").write_bytes(contenu)
    assert charger(tmp_path) == x
    assert "0000000000.json" in capsys.readouterr().err


def test_charger_dossier_absent(tmp_path):
    assert charger(tmp_path / "rien") == {}


def ouverture(jugement, echeance, publie, **autres):
    return replace(avis("2026/142564"), jugement=jugement, echeance=echeance, publie=publie, **autres)


def test_ceulemans_sans_la_vente_a_une_echeance_inconnue():
    x = {}
    integrer(x, [a for a in tout()[0] if a.bce == "0554.830.003" and a.type != "vente_autorisee"])
    s = statut(x["0554.830.003"], JOUR)
    assert (s.etat, s.echeance, s.jours) == ("echeance_inconnue", None, None)


def test_nouvelle_ouverture_sans_echeance_ne_reprend_pas_l_ancienne():
    x = {}
    integrer(x, [ouverture("2025-09-01", "2026-01-01", "2025-09-08", procedure="1")])
    integrer(x, [ouverture("2026-12-20", None, "2026-12-24")])
    s = statut(x[ROOT_KOUTER], JOUR)
    assert (s.etat, s.echeance, s.jours) == ("echeance_inconnue", None, None)
    assert not est_nouveau(x[ROOT_KOUTER], JOUR)


def test_rejet_seul_sans_echeance():
    x = {}
    integrer(x, [ouverture("2026-12-20", None, "2026-12-24", type="rejet_prorogation")])
    d = x[ROOT_KOUTER]
    assert statut(d, JOUR).etat == "echeance_inconnue" and not est_nouveau(d, JOUR)
    assert a_retirer(d, date(2027, 12, 25)) and not a_retirer(d, date(2027, 12, 24))


@pytest.mark.parametrize("echeance,attendue", [(None, "2027-01-15"), ("2027-02-15", "2027-02-15")])
def test_rejet_de_prorogation(echeance, attendue):
    x = {}
    integrer(x, [
        ouverture("2026-09-01", "2027-01-15", "2026-09-08"),
        ouverture("2026-12-20", echeance, "2026-12-24", type="rejet_prorogation")])
    assert statut(x[ROOT_KOUTER], JOUR).echeance == attendue


CORRECTIONS = {
    "autre_echeance": (
        ouverture("2026-09-01", "2026-12-01", "2026-09-08"),
        ouverture("2026-09-01", "2027-02-01", "2026-09-15"), "2027-02-01", 2),
    "echeance_completee": (
        ouverture("2026-09-01", None, "2026-09-08"),
        ouverture("2026-09-01", "2027-02-01", "2026-09-15"), "2027-02-01", 2),
    "le_meme_jour": (
        ouverture("2026-09-01", "2027-03-01", "2026-09-08", reference="2026/100001"),
        ouverture("2026-09-01", "2027-02-01", "2026-09-08", reference="2026/100002"), "2027-02-01", 2),
    "republication_illisible": (
        ouverture("2026-09-01", "2027-02-01", "2026-09-08"),
        ouverture("2026-09-01", None, "2026-09-15"), "2027-02-01", 1),
}


@pytest.mark.parametrize("premier,second,echeance,nombre", CORRECTIONS.values(), ids=CORRECTIONS)
@pytest.mark.parametrize("lots", ["un_lot", "numero_par_numero", "a_rebours"])
def test_republication(premier, second, echeance, nombre, lots):
    par_lots = {
        "un_lot": [[second, premier]], "numero_par_numero": [[premier], [second]],
        "a_rebours": [[second], [premier]]}[lots]
    x = {}
    for lot in par_lots:
        integrer(x, lot)
    d = x[ROOT_KOUTER]
    assert statut(d, JOUR).echeance == echeance
    # Sans échéance, un avis n'est gardé que s'il est lu avant celui qui la donne.
    if lots == "a_rebours" and None in (premier.echeance, second.echeance):
        nombre = 1 if premier.echeance is None else 2
    assert len(d["avis"]) == nombre
    avant = deepcopy(d)
    for lot in [*par_lots, [premier, second]]:
        assert integrer(x, lot) == set()
    assert d == avant


def test_cloture_anticipee_termine_le_dossier():
    ouverture = replace(avis("2026/142564"), jugement="2026-09-25")
    cloture = replace(ouverture, type="fin_cloture", reference="2026/999999", jugement="2026-11-01",
                      publie="2026-11-10", echeance=None)
    dossiers = {}
    integrer(dossiers, [cloture, ouverture])
    d = dossiers[ouverture.bce]
    s = statut(d, date(2026, 12, 28))
    assert (s.etat, s.fin) == ("terminee", "fin_cloture")


def test_echeance_anterieure_au_jugement_dossier_sans_echeance():
    # « 30 janvier 2026 » dans un jugement du 27/11/2026 : l'année n'est jamais devinée.
    a = avis("(2849)")
    ancien = replace(a, reference="(2655)", jugement="2026-08-21", echeance="2026-11-30", publie="2026-11-13")
    dossiers = {}
    integrer(dossiers, [ancien, a])
    s = statut(dossiers[a.bce], date(2026, 12, 28))
    assert (s.etat, s.echeance) == ("echeance_inconnue", None)


def test_toute_fin_inventee_termine_le_dossier():
    x = {}
    vente = avis("(2396)")
    fin = replace(vente, type="fin_inventee", jugement="2026-12-01", publie="2026-12-08", echeance=None)
    integrer(x, [fin, vente])
    s = statut(x[vente.bce], JOUR)
    assert (s.etat, s.fin) == ("terminee", "fin_inventee")
    assert est_fin("fin_inventee")
    seul = {}
    integrer(seul, [fin])
    assert not publiable(seul[fin.bce])
    assert "fin de procédure" in _situation(seul[fin.bce], JOUR)
    assert (_libelle("fin_inventee"), _libelle("type_inventee")) == ("fin de procédure", "avis au Moniteur belge")


def test_courriel_du_praticien_garde_d_un_avis_a_l_autre():
    premier = avis("2026/142564")
    (p,) = premier.praticiens
    muet = {"nom": p["nom"].title(), "ville": p["ville"]}
    suite = replace(premier, type="prorogation", jugement="2026-12-20", publie="2026-12-24", echeance="2027-03-25",
                    praticiens=[muet])
    for ordre in ([premier], [suite]), ([suite], [premier]):
        x = {}
        for lot in ordre:
            integrer(x, lot)
        assert x[ROOT_KOUTER]["praticiens"] == [{**muet, "courriel": p["courriel"]}]
    # Un autre praticien n'hérite pas de l'adresse.
    x = {}
    integrer(x, [premier, replace(suite, praticiens=[{"nom": "AUTRE", "ville": None}])])
    assert x[ROOT_KOUTER]["praticiens"] == [{"nom": "AUTRE", "ville": None}]
