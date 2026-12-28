# -*- coding: utf-8 -*-
import re
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import pytest

from scripts.reprises.avis import cle_valide, faillites, lire_numero, normaliser, recoller

CAS = Path(__file__).parent / "avis"


@lru_cache(maxsize=None)
def tout():
    avis_, ecarts = [], []
    for chemin in sorted(CAS.glob("*.txt")):
        publie, edition = chemin.stem.split("_")
        a, e, _ = lire_numero(chemin.read_text(encoding="utf-8"), publie, int(edition))
        avis_ += a
        ecarts += e
    return avis_, ecarts


@lru_cache(maxsize=None)
def toutes_faillites():
    lues = []
    for chemin in sorted(CAS.glob("*.txt")):
        publie, edition = chemin.stem.split("_")
        lues += faillites(chemin.read_text(encoding="utf-8"), publie, int(edition))
    return lues


def faillite(ref):
    return next(a for a in toutes_faillites() if a.reference == ref)


def avis(ref):
    return next(a for a in tout()[0] if a.reference == ref)


def ecart(ref):
    return next(e for e in tout()[1] if e.reference == ref)


def motif(ref):
    return ecart(ref).motif


def bloc(fichier, ref):
    """Texte du seul avis `ref` d'un cas d'essai."""
    texte = (CAS / fichier).read_text(encoding="utf-8").replace("\f", "\n")
    avant = texte[: texte.index(ref)]
    return avant[avant.rindex("Tribunal de l’entreprise du") :] + ref + "\n"


def bloc_annonce(fichier, numero):
    """Texte de la seule annonce en prose `numero` d'un cas d'essai."""
    texte = (CAS / fichier).read_text(encoding="utf-8").replace("\f", "\n")
    avant = texte[: texte.index(numero)]
    return avant[avant.rindex("\nTribunal de l’entreprise de Liège, division Liège\nPar jugement") :] + numero + "\n"


def bloc_fin(fichier, numero):
    """Texte d'une annonce en prose à partir de son intertitre néerlandais."""
    texte = (CAS / fichier).read_text(encoding="utf-8").replace("\f", "\n")
    avant = texte[: texte.index(numero)]
    return avant[avant.rindex("Gerechtelijke reorganisatie\nRéorganisation") :] + numero + "\n"


BLOC_ROOT_KOUTER = bloc("2026-10-13_1.txt", "2026/142564")
BLOC_NORINE = bloc("2026-09-22_1.txt", "2026/138668")


def lire(texte):
    return lire_numero(texte, "2026-10-13", 1)


def test_ouverture_fr():
    a = avis("2026/142564")
    assert (a.type, a.nom, a.forme, a.bce) == ("ouverture", "ROOT KOUTER", "SA", "0870.878.173")
    assert (a.jugement, a.echeance, a.procedure) == ("2026-09-25", "2026-12-25", "20260066")
    assert (a.publie, a.pdf_page, a.cp, a.commune) == ("2026-10-13", 229, "6041", "GOSSELIES")
    assert a.activite == "hotellerie"
    assert a.praticiens == [{"nom": "PIERRE-EMMANUEL CORNIL", "ville": "MONTIGNY-LE-TILLEUL"}]
    assert a.rue == "AVENUE GEORGES LEMAITRE 26"
    assert a.tribunal == "Tribunal de l’entreprise du Hainaut, division Charleroi"
    assert a.edition == 1


def test_ouverture_nl_page_imprimee():
    a = avis("2026/141355")
    assert (a.nom, a.forme, a.pdf_page, a.page) == ("DELIBARN WOMMELGEM", "NV", 184, 53206)


def test_plusieurs_praticiens_et_entete_au_milieu():  # l'en-tête « 47690 BELGISCH STAATSBLAD » coupe l'avis
    a = avis("2026/135829")
    assert a.type == "conversion" and a.echeance == "2026-11-27"
    assert [p["nom"] for p in a.praticiens] == ["FELIX RUYSSCHAERT", "MARK BERNAERTS", "STEFANIE GROSEMANS"]
    assert {p["ville"] for p in a.praticiens} == {"GENK"}


@pytest.mark.parametrize("ref,type_", [
    ("2026/137151", "conversion"), ("2026/138668", "prorogation"), ("2026/145384", "prorogation"),
    ("2026/143111", "rejet_prorogation"), ("2026/145478", "fin_faillite"),
    ("2026/147469", "fin_faillite"), ("2026/152515", "fin_dissolution")])
def test_types(ref, type_):
    assert avis(ref).type == type_


def test_dates_de_fin():
    assert avis("2026/145478").jugement == "2026-10-22"
    assert avis("2026/147469").jugement == "2026-10-30"
    assert avis("2026/152515").jugement == "2026-11-27"


def test_numero_bce_dans_le_nom():  # « SUPLEMINT SRL BCE 0757.794.781 CHEMIN… »
    a = avis("2026/154907")
    assert (a.nom, a.rue, a.commune) == ("SUPLEMINT", "CHEMIN DE BAS-RANSBECK 64", "LASNE")


def test_communes():
    assert avis("2026/135828").commune == "SINT-TRUIDEN"
    assert avis("2026/145385").commune == "TESSENDERLO-HAM"
    assert avis("2026/156249").commune == "BRUSSEL"


def test_praticien_sans_adresse():
    assert avis("2026/142339").praticiens == [{"nom": "GUILLAUME STOOP", "ville": None}]


def test_aucun_champ_essentiel_manquant():
    for a in tout()[0]:
        assert a.nom and a.forme and a.bce and a.tribunal and a.jugement and a.page, a.reference
        # Ni la dissolution judiciaire ni les annonces en prose ne donnent de référence de procédure.
        assert a.procedure or a.type == "fin_dissolution" or a.reference.startswith("("), a.reference


def test_ecarts():
    assert motif("2026/143154") == motif("2026/149337") == "personne_physique"
    assert motif("2026/135242") == motif("2026/154614") == "sans_numero"  # société luxembourgeoise
    assert motif("2026/135557") == "forme_inconnue"  # nom tronqué par le greffe


def test_personne_physique_rien_conserve():
    for ref in ("2026/143154", "2026/149337"):
        assert (ecart(ref).bce, ecart(ref).avis) == (None, None)


def test_forme_inconnue_garde_l_avis_sans_nom():
    e = ecart("2026/135557")
    assert (e.bce, e.avis.bce, e.avis.nom, e.avis.forme, e.avis.rue) == (
        "0554.830.003", "0554.830.003", None, None, None)
    assert (e.avis.cp, e.avis.commune, e.avis.type) == ("4607", "DALHEM", "prorogation")


def test_ni_courriel_ni_juge_delegue():
    for a in tout()[0]:
        contenu = str(asdict(a))
        assert "@" not in contenu and "FICTIF" not in contenu and "ACQUEREUR" not in contenu


def test_bilan_des_43_avis():  # les avis à référence, hors annonces en prose
    avis_, ecarts = tout()
    assert len([a for a in avis_ if not a.reference.startswith("(")]) == 38
    assert len([e for e in ecarts if not e.reference.startswith("(")]) == 5


def test_bilan_des_annonces_en_prose():
    avis_, ecarts = tout()
    assert sorted(a.reference for a in avis_ if a.reference.startswith("(")) == [
        "(2396)", "(2584)", "(2585)", "(2655)", "(2656)", "(2849)"]
    assert [(e.reference, e.motif) for e in ecarts if e.reference.startswith("(")] == [
        ("(2849)", "date_incoherente")]
    assert len(avis_) == 44 and len(ecarts) == 6


def test_annonce_prorogation():
    a = avis("(2585)")
    assert (a.type, a.nom, a.forme, a.bce) == ("prorogation", "NORTH BIKE", "SRL", "0725.446.568")
    assert (a.jugement, a.echeance, a.publie, a.edition) == ("2026-09-29", "2026-11-30", "2026-11-05", 2)
    assert (a.rue, a.cp, a.commune) == ("avenue des Démineurs 24", "4970", "Stavelot")
    assert a.tribunal == "Tribunal de l’entreprise de Liège, division Liège"
    assert a.praticiens == [{"nom": "Pierre LEGRAS", "ville": "Liège"}, {"nom": "François LIGOT", "ville": "Liège"}]


def test_annonce_coupee_par_l_en_tete():
    a = avis("(2584)")
    assert (a.type, a.nom, a.bce, a.jugement, a.echeance) == (
        "vente_autorisee", "NORTH BIKE", "0725.446.568", "2026-10-20", None)
    assert a.rue == "avenue des Démineurs 24" and len(a.praticiens) == 2


def test_annonce_nom_a_virgules_et_acquereur_jamais_lu():
    a = avis("(2656)")
    assert a.nom == "CABINET D’ETUDE EN GESTION, EXPERTISE-COMPTABLE ET CONSEIL FISCAL CEULEMANS & PARTNERS"
    assert (a.type, a.bce, a.cp, a.commune, a.rue) == (
        "vente_autorisee", "0554.830.003", "4607", "DALHEM", "rue des Trois Rois 5")
    assert a.praticiens == [{"nom": "Pascal LAMBERT", "ville": "VERVIERS"}]
    assert "ACQUEREUR" not in str(asdict(a))


def test_annonce_echeance_anterieure_au_jugement():
    assert (avis("(2849)").jugement, avis("(2849)").echeance) == ("2026-11-27", None)
    assert (ecart("(2849)").motif, ecart("(2849)").bce) == ("date_incoherente", "0554.830.003")


def test_annonce_sans_verbe_reconnu():
    t = bloc_annonce("2026-11-05_2.txt", "(2585)").replace("a prorogé jusqu’au", "a refusé de proroger au")
    avis_, ecarts, _ = lire(t)
    assert avis_ == [] and [(e.motif, e.bce) for e in ecarts] == [("intitule_inconnu", None)]


def test_annonce_sans_numero_ne_lit_pas_l_acquereur():
    t = bloc_annonce("2026-11-13_1.txt", "(2656)").replace("PARTNERS, BCE n° 0554.830.003,", "PARTNERS SRL,")
    t = t.replace("Monsieur Paul ACQUEREUR", "la SRL REPRENEUR, BCE n° 0870.878.173,")
    avis_, ecarts, _ = lire(t)
    assert avis_ == [] and [(e.motif, e.bce) for e in ecarts] == [("intitule_inconnu", None)]


def test_nombre_entre_parentheses_dans_un_avis_a_reference():
    t = BLOC_ROOT_KOUTER.replace("Activité commerciale", "(1000)\nActivité commerciale")
    assert [a.nom for a in lire(t)[0]] == ["ROOT KOUTER"]


@pytest.mark.parametrize("ref,bce,nom,jugement", [
    ("2026/146764", "0726.950.068", None, "2026-10-28"),
    ("2026/151021", "0778.622.265", "GOESSENS THERMIQUE", "2026-11-23"),
    ("2026/156281", "0863.314.549", "LE JARDIN DE BELLECOURT", None),
    ("2026/154340", "0725.446.568", "NORTH BIKE", "2026-12-04"),
    ("2026/142527", None, "THIBER", None),
])
def test_faillites(ref, bce, nom, jugement):
    a = faillite(ref)
    assert (a.type, a.nom) == ("fin_faillite", nom)
    assert bool(a.forme) == bool(nom) and a.jugement and a.tribunal and a.page and a.procedure
    assert a.praticiens == []
    assert bce is None or a.bce == bce
    assert jugement is None or a.jugement == jugement


def test_faillites_ignore_les_avis_de_transfert():
    assert sorted(a.reference for a in toutes_faillites()) == [
        "2026/142527", "2026/146764", "2026/147487", "2026/151021", "2026/154340", "2026/156281"]


def test_faillite_de_personne_physique_passee_sous_silence():
    t = BLOC_ROOT_KOUTER.replace("Ouverture du transfert sous autorité judiciaire de", "Ouverture de la faillite de")
    t = t.replace("Date du jugement : 25/09/2026", "Date de la faillite : 1er octobre 2026.")
    assert [a.jugement for a in faillites(t, "2026-10-13", 1)] == ["2026-10-01"]
    personne = t.replace("ROOT KOUTER (SA) AVENUE GEORGES LEMAITRE 26,", "EXEMPLE JEAN, RUE DE L'EXEMPLE 1,")
    personne = personne.replace("6041 GOSSELIES.", "6041 GOSSELIES,\nné(e) le 01/01/1970 à NAMUR.")
    assert faillites(personne, "2026-10-13", 1) == []



def test_cle_bce():
    assert cle_valide("0870.878.173") and not cle_valide("0870.878.174")


def test_recoller():
    assert recoller(["6041 GOSSE-", "LIES"]) == "6041 GOSSELIES"
    assert recoller(["MONTIGNY-LE-", "TILLEUL"]) == "MONTIGNY-LE-TILLEUL"
    assert recoller(["3800 SINT-", "TRUIDEN"]) == "3800 SINT-TRUIDEN"
    assert recoller(["CHEMIN DE BAS-", "RANSBECK"]) == "CHEMIN DE BAS-RANSBECK"
    assert recoller(["IMMO -", "IBIS"]) == "IMMO - IBIS"


def test_normaliser():
    assert normaliser("Hôtel d’Été (S.A.)") == normaliser("HOTEL D'ETE SRL") == "HOTEL D ETE"


def test_intitule_inconnu_signale():
    t = BLOC_ROOT_KOUTER.replace("Ouverture du transfert", "Clôture du transfert")
    avis_, ecarts, _ = lire_numero(t, "2026-10-13", 1)
    assert avis_ == [] and ecarts[0].motif == "intitule_inconnu"


def test_prj_ordinaire_ignoree():
    t = BLOC_NORINE.replace("réorganisation judiciaire par transfert sous\nautorité de justice", "accord collectif")
    assert t != BLOC_NORINE
    assert lire_numero(t, "2026-09-22", 1)[:2] == ([], [])


def test_numero_invalide():
    _, ecarts, vus = lire(BLOC_ROOT_KOUTER.replace("0870.878.173", "0870.878.174"))
    assert (ecarts[0].motif, vus) == ("numero_invalide", 1)


def test_numero_du_nom_contredit_le_numero_d_entreprise():
    t = BLOC_ROOT_KOUTER.replace("ROOT KOUTER (SA)", "ROOT KOUTER (SA) BCE 0870.563.716")
    avis_, ecarts, _ = lire(t)
    assert avis_ == [] and ecarts[0].motif == "numero_invalide"


def test_personne_dont_le_nom_ressemble_a_une_forme():
    t = BLOC_ROOT_KOUTER.replace("ROOT KOUTER (SA) AVENUE", "EXEMPLE JEAN, RUE SC 1,").replace(
        "6041 GOSSELIES.", "6041 GOSSELIES,\nné(e) le 01/01/1970 à NAMUR.")
    avis_, ecarts, _ = lire(t)
    assert avis_ == [] and (ecarts[0].motif, ecarts[0].bce) == ("personne_physique", None)


def test_deux_avis_fusionnes_jamais_publies():  # référence du premier avis absente
    t = BLOC_ROOT_KOUTER.replace("2026/142564", "") + BLOC_NORINE
    avis_, ecarts, _ = lire(t)
    assert avis_ == [] and ecarts[0].motif == "intitule_inconnu"


def test_blocs_vus_tous_types_confondus():
    faillite = "Ouverture de la faillite de : X SRL.\nNuméro d’entreprise : 0870.878.173\n2026/100000\n"
    assert lire(faillite) == ([], [], 1)


def test_tribunal_cite_dans_l_avis():  # date du vote : ce n'est pas un second avis
    t = BLOC_NORINE.replace("Pour extrait", "Vote en la salle d’audience du\nTribunal de l’entreprise.\nPour extrait")
    avis_, ecarts, _ = lire(t)
    assert [a.nom for a in avis_] == ["NORINE"] and ecarts == []


def test_intitule_inconnu_sans_le_numero_d_un_autre_avis():
    # Une annonce en prose sans référence précède la faillite d'une autre société.
    t = (
        "Par jugement, dans le cadre d’une procédure de transfert sous autorité judiciaire.\n"
        "Ondernemingsrechtbank Antwerpen, afdeling Antwerpen.\n"
        "Opening van het faillissement van: X BV.\n"
        "Ondernemingsnummer: 0870.878.173\n2026/100000\n"
    )
    _, ecarts, _ = lire(t)
    assert [(e.motif, e.bce) for e in ecarts] == [("intitule_inconnu", None)]


def test_avis_fusionnes_sans_transfert_ignores():
    t = BLOC_NORINE.replace("réorganisation judiciaire par transfert sous\nautorité de justice", "accord collectif")
    t = t.replace("2026/138668", "") + "Numéro d’entreprise : 0870.878.173\n2026/100000\n"
    assert lire(t)[:2] == ([], [])


def test_faillite_sans_forme_juridique_ni_nom_ni_adresse():  # « FBOE RUE BODENBROEK 18 »
    a = faillite("2026/146764")
    assert (a.nom, a.forme, a.rue, a.cp, a.commune, a.activite) == (None,) * 6


def faillite_synthetique(entete):
    return (
        f"Ouverture de la faillite de : {entete}\nNuméro d’entreprise : 0870.878.173\n"
        "Date de la faillite : 1er octobre 2026.\n2026/100000\n"
    )


@pytest.mark.parametrize("entete,nom,forme,commune", [
    ("SRL LES GAUCHERS RUE DE MERODE 29, 1060 SAINT-GILLES.", None, "SRL", "SAINT-GILLES"),
    ("OSINE COMM.V VAN KERCKHOVENSTRAAT 49, 2060 ANTWERPEN 6.", "OSINE", "COMM.V", "ANTWERPEN"),
    ("AERTS SCS CLOS DES CLAWTIS 10, 4600 VISE.", "AERTS", "SCS", "VISE"),
    ("FAVORI TRANS BV MUTSAARDPLEIN 2, 1853. GRIMBERGEN.", "FAVORI TRANS", "BV", "GRIMBERGEN"),
])
def test_faillite_formes(entete, nom, forme, commune):
    a = faillites(faillite_synthetique(entete), "2026-10-13", 1)[0]
    assert (a.nom, a.forme, a.commune) == (nom, forme, commune)


def test_faillite_d_un_associe_personne_physique():
    entete = "FICTIF JEAN (VENNOOT VAN VOF EXEMPLE), STRAAT 14, 1082 BERCHEM, geboren op 01/01/1970."
    assert faillites(faillite_synthetique(entete), "2026-10-13", 1) == []


@pytest.mark.parametrize("entete", [
    "LE SC CLUB SRL RUE HAUTE 1, 1000 BRUXELLES.",
    "ATELIER SA MAISON SRL RUE HAUTE 1, 1000 BRUXELLES.",
    "ROOT KOUTER RUE DU CV 12, 6041 GOSSELIES.",
    "BAKKERIJ KERKSTRAAT BV 3, 9000 GENT.",
    "SRL EXEMPLE SA RUE HAUTE 1, 1000 BRUXELLES.",
])
def test_en_tete_douteux(entete):
    t = BLOC_ROOT_KOUTER.replace("ROOT KOUTER (SA) AVENUE GEORGES LEMAITRE 26,\n6041 GOSSELIES.", entete)
    avis_, ecarts, _ = lire(t)
    assert avis_ == [] and ecarts[0].motif == "forme_inconnue"
    assert (ecarts[0].avis.nom, ecarts[0].avis.forme, ecarts[0].avis.rue) == (None, None, None)
    a = faillites(faillite_synthetique(entete), "2026-10-13", 1)[0]
    assert (a.nom, a.rue) == (None, None)


def test_forme_repetee_a_l_identique():
    a = faillites(faillite_synthetique("EXEMPLE SRL (SRL) RUE HAUTE 1, 1000 BRUXELLES."), "2026-10-13", 1)[0]
    assert (a.nom, a.forme) == ("EXEMPLE", "SRL")


OBJECTIF_NORINE = "Objectif de la procédure : réorganisation judiciaire par transfert sous\nautorité de justice"


@pytest.mark.parametrize("remplacement", [
    "Objectif : réorganisation judiciaire par transfert sous autorité de justice",
    "But de la procédure : réorganisation judiciaire par transfert sous autorité de justice",
    "Objectif de la procédure :\nRéorganisation par transfert sous autorité de justice",
    "Objectif de la procédure : transfert d’entreprise",
])
def test_objectif_non_reconnu_signale(remplacement):
    assert OBJECTIF_NORINE in BLOC_NORINE
    avis_, ecarts, _ = lire(BLOC_NORINE.replace(OBJECTIF_NORINE, remplacement))
    if "Objectif de la procédure :\nRéorganisation" in remplacement:
        assert [a.nom for a in avis_] == ["NORINE"]
    else:
        assert avis_ == [] and [(e.motif, e.bce) for e in ecarts] == [("intitule_inconnu", "0473.206.778")]


def test_annonce_de_gand():
    a = avis("(2396)")
    assert (a.type, a.nom, a.forme, a.bce) == ("vente_autorisee", "VELLEMAN GROUP", "NV", "0768.858.127")
    assert (a.jugement, a.echeance, a.procedure) == ("2026-10-06", None, "Q/26/00021")
    assert (a.rue, a.cp, a.commune, a.publie, a.edition) == ("Legen Heirweg 33", "9880", "GAVERE", "2026-10-16", 2)
    assert a.praticiens == [{"nom": "Matthias GESQUIERE", "ville": "GENT"}, {"nom": "Pieter HUYGHE", "ville": "GENT"}]
    assert a.tribunal == "Ondernemingsrechtbank Gent, afdeling Gent" and a.page


def test_annonce_neerlandaise_non_reconnue():
    t = bloc_fin("2026-10-16_2.txt", "(2396)").replace("Procedure gerechtelijke", "Vordering gerechtelijke")
    avis_, ecarts, _ = lire(t)
    assert avis_ == [] and [e.motif for e in ecarts] == ["intitule_inconnu"]


def test_long_texte_de_loi_ignore():
    loi = "De gerechtelijke reorganisatie onder gerechtelijk gezag.\n" + "Artikel van de wet.\n" * 200
    assert lire(loi + "(1234)\n") == ([], [], 0)


@pytest.mark.parametrize("date_", ["25/19/2026", "31/11/2026", "/"])
def test_date_de_jugement_illisible(date_):
    avis_, ecarts, _ = lire(BLOC_ROOT_KOUTER.replace("25/09/2026", date_))
    assert avis_ == [] and [(e.motif, e.avis) for e in ecarts] == [("date_incoherente", None)]


def test_date_de_jugement_absente():
    avis_, ecarts, _ = lire(BLOC_ROOT_KOUTER.replace("Date du jugement : 25/09/2026", ""))
    assert avis_ == [] and ecarts[0].motif == "date_incoherente"


def test_echeance_impossible():
    avis_, ecarts, _ = lire(BLOC_ROOT_KOUTER.replace("25/12/2026", "25/19/2026"))
    assert [(a.jugement, a.echeance) for a in avis_] == [("2026-09-25", None)]
    assert [(e.motif, e.bce) for e in ecarts] == [("date_incoherente", "0870.878.173")]
