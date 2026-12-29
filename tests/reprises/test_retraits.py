# -*- coding: utf-8 -*-
"""Faillites rapportées : lecture, statut du dossier et fiche."""
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from scripts.reprises.avis import faillites, lire_numero, retraits
from scripts.reprises.dossiers import (
    a_retirer, est_nouveau, integrer, publiable, rapportees, statut,
)
from tests.reprises.test_avis import avis

CAS = Path(__file__).parent / "avis" / "retraits"
JOUR = date(2026, 12, 28)
SEYEN = "0849.746.130"


def texte(cas):
    return (CAS / f"{cas}.txt").read_text(encoding="utf-8")


def lire(contenu, publie="2026-06-30", edition=1):
    return retraits(contenu, publie, edition)


def lu(cas):
    publie, edition = cas.split("_")
    return lire(texte(cas), publie, int(edition))


# --- Lecture --------------------------------------------------------------------

@pytest.mark.parametrize("cas, reference, bce, jugement, vise, procedure, tribunal", [
    ("2026-01-08_1", "2026/100171", "0600.969.834", "2026-01-05", "2025-11-24", "20251573",
     "Tribunal de l’entreprise francophone de Bruxelles"),
    ("2025-12-29_1", "2025/154157", "0479.998.857", "2025-12-22", "2025-11-10", "20250240",
     "Ondernemingsrechtbank Antwerpen, afdeling Mechelen"),
    ("2026-03-02_1", "2026/108283", SEYEN, "2026-02-19", "2026-01-22", "20260039",
     "Ondernemingsrechtbank Antwerpen, afdeling Hasselt"),
])
def test_retrait_lu(cas, reference, bce, jugement, vise, procedure, tribunal):
    [a], doutes = lu(cas)
    assert doutes == []
    assert (a.type, a.reference, a.bce) == ("retrait_faillite", reference, bce)
    assert (a.jugement, a.vise, a.procedure, a.echeance) == (jugement, vise, procedure, None)
    assert (a.tribunal, a.pdf_page) == (tribunal, 1)
    assert (a.nom, a.forme, a.rue, a.cp, a.praticiens) == (None, None, None, None, [])


@pytest.mark.parametrize("cas, bce, nombre", [
    ("2026-06-03_1", "0874.112.629", 1), ("2026-06-05_1", "1013.636.736", 2), ("2026-12-03_2", "0534.560.367", 1)])
def test_autre_redaction_signalee_jamais_lue(cas, bce, nombre):
    lus, doutes = lu(cas)
    assert lus == []
    assert [(e.motif, e.bce) for e in doutes] == [("retrait_inconnu", bce)] * nombre


FR = texte("2026-01-08_1")


@pytest.mark.parametrize("ancien, nouveau, signale", [
    ("0600.969.834", "0600.969.835", []),  # clé fausse
    ("Numéro d’entreprise : 0600.969.834\n", "", []),  # sans numéro
    ("déclarée le 24 novembre 2025", "déclarée le 31 novembre 2025", ["0600.969.834"]),
    ("déclarée le 24 novembre 2025", "déclarée le 24 novembre 2026", ["0600.969.834"]),  # après le retrait
    ("est rapportée", "n’est pas rapportée", ["0600.969.834"]),
    ("est rapportée", "est clôturée", []),
])
def test_au_moindre_doute_pas_de_retrait(ancien, nouveau, signale):
    assert ancien in FR
    lus, doutes = lire(FR.replace(ancien, nouveau))
    assert lus == [] and [e.bce for e in doutes] == signale


def test_deux_retraits_dans_un_bloc_jamais_attribues():
    # Référence du premier avis manquante : le numéro de l'un ne doit pas servir à l'autre.
    colle = FR.replace("2026/100171\n", "") + texte("2025-12-29_1")
    lus, doutes = lire(colle)
    assert lus == [] and {e.bce for e in doutes} == {"0600.969.834", "0479.998.857"}


def test_retrait_colle_a_une_ouverture_de_faillite():
    colle = texte("2026-01-26_1").rsplit("2026/", 1)[0] + FR
    lus, doutes = lire(colle)
    assert lus == [] and {e.bce for e in doutes} == {SEYEN, "0600.969.834"}


def test_personne_physique_rien_conserve():
    personne = FR.replace("SC IDV CONSTRUCTION RUE DE MOORSLEDE 19,\n1020 LAEKEN.",
                          "FICTIF PERSONNE, RUE DE MOORSLEDE 19,\n1020 LAEKEN,\nné(e) le 01/01/1990 à LAEKEN.")
    assert lire(personne) == ([], [])


@pytest.mark.parametrize("cas", [c.stem for c in sorted(CAS.glob("*.txt"))])
def test_les_autres_lectures_n_y_voient_rien(cas):
    publie, edition = cas.split("_")
    assert lire_numero(texte(cas), publie, int(edition))[:2] == ([], [])
    attendu = 1 if cas.startswith("2026-01-2") else 0
    assert len(faillites(texte(cas), publie, int(edition))) == attendu


# --- Statut ---------------------------------------------------------------------

def dossier(*suite):
    """Dossier ouvert au nom du numéro SEYEN, sursis jusqu'au 25/12/2026, puis ces avis."""
    ouverture = replace(avis("2026/142564"), bce=SEYEN, jugement="2025-12-15", publie="2025-12-22",
                        echeance="2027-04-15")
    dossiers = {}
    integrer(dossiers, [ouverture], list(suite))
    return dossiers[SEYEN]


def seyen():
    """Les deux faillites réelles et le retrait de la seconde."""
    [premiere] = faillites(texte("2026-01-26_1"), "2026-01-26", 1)
    [seconde] = faillites(texte("2026-01-29_1"), "2026-01-29", 1)
    return premiere, seconde, lu("2026-03-02_1")[0][0]


def test_faillite_rapportee_ne_termine_plus_le_dossier():
    _, seconde, retrait = seyen()
    assert statut(dossier(seconde), JOUR).etat == "terminee"
    d = dossier(seconde, retrait)
    s = statut(d, JOUR)
    assert (s.etat, s.echeance, s.fin) == ("en_cours", "2027-04-15", None)
    assert [a["type"] for a in d["avis"]] == ["ouverture", "fin_faillite", "retrait_faillite"]
    assert d["avis"][2]["vise"] == "2026-01-22" and "vise" not in d["avis"][0]
    assert rapportees(d) == [d["avis"][1]]


def test_retrait_lu_avant_la_faillite():
    _, seconde, retrait = seyen()
    assert statut(dossier(retrait, seconde), JOUR).etat == "en_cours"


def test_le_retrait_de_la_seconde_faillite_laisse_la_premiere():
    # Cas réel : la seconde est rapportée « gelet op de eerdere faillietverklaring ».
    d = dossier(*seyen())
    s = statut(d, JOUR)
    assert (s.etat, s.fin) == ("terminee", "fin_faillite")
    assert [a["jugement"] for a in rapportees(d)] == ["2026-01-22"]


def test_nouvelle_faillite_apres_le_retrait():
    _, seconde, retrait = seyen()
    nouvelle = replace(seconde, jugement="2026-05-04", publie="2026-05-11", procedure="20260300")
    assert statut(dossier(seconde, retrait, nouvelle), JOUR).etat == "terminee"


def test_retrait_sans_effet_sur_une_autre_fin():
    _, seconde, retrait = seyen()
    d = dossier(replace(seconde, type="fin_dissolution"), retrait)
    assert statut(d, JOUR).fin == "fin_dissolution"


def test_retrait_ne_dit_rien_de_la_societe_et_se_relit_sans_effet():
    _, seconde, retrait = seyen()
    d = dossier(seconde, retrait)
    assert d["nom"] == "ROOT KOUTER"
    assert integrer({SEYEN: d}, [], [seconde, retrait]) == set()
    vide = {}
    assert integrer(vide, [], [retrait]) == set() and vide == {}


def test_un_retrait_seul_n_est_pas_un_avis_de_transfert():
    _, seconde, retrait = seyen()
    d = dossier(seconde, retrait)
    assert publiable(d)
    d["avis"] = d["avis"][1:]
    assert not publiable(d)


def test_faillite_rapportee_avant_le_transfert():
    """La faillite et son retrait restent dans la chronologie, sans vieillir le dossier."""
    _, seconde, retrait = seyen()
    ouverture = replace(avis("2026/142564"), bce=SEYEN, jugement="2026-12-14", publie="2026-12-23",
                        echeance="2027-04-14")
    dossiers = {}
    integrer(dossiers, [ouverture], [seconde, retrait])
    d = dossiers[SEYEN]
    assert statut(d, JOUR).etat == "en_cours" and est_nouveau(d, JOUR)
    assert not a_retirer(d, date(2028, 4, 14)) and a_retirer(d, date(2028, 4, 15))
