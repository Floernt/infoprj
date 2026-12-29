# -*- coding: utf-8 -*-
import re
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import pytest

from scripts.reprises.avis import _lignes, cle_valide, faillites, lire_numero, normaliser, recoller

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


def bloc_nl(fichier, ref):
    texte = (CAS / fichier).read_text(encoding="utf-8").replace("\f", "\n")
    avant = texte[: texte.index(ref)]
    return avant[avant.rindex("Ondernemingsrechtbank") :] + ref + "\n"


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
    assert a.praticiens == [{"nom": "PIERRE-EMMANUEL CORNIL", "ville": "MONTIGNY-LE-TILLEUL", "courriel": "x@example.be"}]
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
    assert avis("2026/142339").praticiens == [{"nom": "GUILLAUME STOOP", "ville": None, "courriel": "x@example.be"}]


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


def test_aucun_courriel_hors_praticiens_ni_juge_delegue():
    for a in tout()[0]:
        champs = asdict(a)
        for p in champs["praticiens"]:
            p.pop("courriel", None)
        contenu = str(champs)
        assert "@" not in contenu and "FICTIF" not in contenu and "ACQUEREUR" not in contenu


def courriels(texte):
    (a,), ecarts, _ = lire(texte)
    assert ecarts == []
    return [p.get("courriel") for p in a.praticiens]


def adresses(texte, *remplacements):
    """Le bloc, ses adresses remplacées dans l'ordre : juge délégué d'abord, praticiens ensuite."""
    suite = iter(remplacements)
    return re.sub(r"x@example\.be", lambda m: next(suite), texte)


def test_courriel_du_praticien_jamais_celui_du_juge():
    assert courriels(adresses(BLOC_ROOT_KOUTER, "juge@just.example", "Me.Cornil@Cabinet.example")) == [
        "me.cornil@cabinet.example"]
    sans = re.sub(r"x@example\.be", "non communiquée", BLOC_ROOT_KOUTER)
    assert courriels(sans) == [None]
    juge_seul = BLOC_ROOT_KOUTER[::-1].replace("x@example.be"[::-1], "néant"[::-1], 1)[::-1]
    assert "x@example.be" in juge_seul and courriels(juge_seul) == [None]


@pytest.mark.parametrize("coupee", [
    "me.cornil@cabi-\nnet.example", "me.cornil@cabinet.\nexample", "me.\ncornil@cabinet.example",
    "me.cornil@cabinet.co.\nexample"])
def test_courriel_coupe_en_fin_de_ligne_ecarte(coupee):
    assert courriels(adresses(BLOC_ROOT_KOUTER, "juge@just.example", coupee)) == [None]


def test_courriel_coupe_retabli_par_un_autre_du_meme_domaine():
    trois = bloc_nl("2026-09-01_1.txt", "2026/135829")
    n = trois.count("x@example.be")
    lus = courriels(adresses(trois, *["juge@just.example"] * (n - 3), "a@van-exemple.be", "b@van-\nexemple.be",
                             "c@van-exemple.be"))
    assert lus == ["a@van-exemple.be", "b@van-exemple.be", "c@van-exemple.be"]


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


# Rédactions rencontrées sur une année entière de Moniteur (cas d'essai à part : hors des 44 avis).


def annee(jour):
    texte = (CAS / "annee" / f"{jour}_1.txt").read_text(encoding="utf-8")
    avis_, ecarts, _ = lire_numero(texte, jour, 1)
    return {a.reference: a for a in avis_}, [(e.reference, e.motif, e.bce) for e in ecarts]


def test_annonce_conversion_brabant_wallon():
    avis_, ecarts = annee("2025-12-31")
    assert ecarts == []
    a, b = avis_["(3142)"], avis_["(3143)"]
    assert (a.type, a.nom, a.forme, a.bce) == ("conversion", "IOTA PRODUCTION", "SA", "0471.482.554")
    assert (a.jugement, a.echeance, a.procedure) == ("2025-12-18", None, None)
    assert (a.rue, a.cp, a.commune) == ("clos des Pommiers 7", "1310", "La Hulpe")
    assert a.tribunal == "Tribunal de l’entreprise du Brabant wallon"
    assert a.praticiens == [{"nom": "Marc-Alain SPEIDEL", "ville": "Lasne", "courriel": "x@example.be"}]
    assert (b.nom, b.bce, b.cp, b.commune) == ("TAIO FACILITIES", "0840.819.259", "1310", "La Hulpe")


def test_numero_a_neuf_chiffres_la_cle_reste_exigee():
    texte = (CAS / "annee" / "2025-12-31_1.txt").read_text(encoding="utf-8")
    avis_, ecarts, _ = lire_numero(texte.replace("471.482.554", "471.482.555"), "2025-12-31", 1)
    assert [a.reference for a in avis_] == ["(3143)"]
    assert [(e.motif, e.bce) for e in ecarts] == [("numero_invalide", None)]


def test_annonce_prolongation_namur():
    avis_, ecarts = annee("2026-02-24")
    a = avis_["(397)"]
    assert ecarts == []
    assert (a.type, a.nom, a.forme, a.bce) == ("prorogation", "BUROGEST OFFICE PARK", "SA", "0887.609.485")
    assert (a.jugement, a.echeance, a.procedure) == ("2026-02-17", "2026-03-01", "Q/25/00045")
    assert (a.rue, a.cp, a.commune) == ("avenue des Dessous de Live 2", "5101", "LOYERS")
    assert a.praticiens == [{"nom": "Jean-Sébastien Lenaerts", "ville": "Bruxelles", "courriel": "x@example.be"}]


def test_annonce_fin_de_prj_et_ouverture_du_transfert():
    avis_, ecarts = annee("2026-05-12")
    a = avis_["(1249)"]
    assert ecarts == []
    assert (a.type, a.bce, a.jugement, a.echeance) == ("ouverture", "0554.830.003", "2026-04-30", "2026-08-30")
    assert a.nom == "CABINET D’ETUDE EN GESTION, EXPERTISE COMPTABLE ET CONSEIL FISCAL CEULEMANS & PARTNERS"
    assert (a.rue, a.cp, a.commune) == ("rue des Trois Rois 5", "4607", "Dalhem")
    # Le domicile d'un co-praticien n'est pas repris.
    assert a.praticiens == [{"nom": "Pascal LAMBERT", "ville": "Liège", "courriel": "x@example.be"},
                            {"nom": "Régine MERCIER", "ville": None}]


def test_annonce_ouverture_namur():
    avis_, ecarts = annee("2026-07-02")
    a = avis_["(1640)"]
    assert ecarts == []
    assert (a.type, a.nom, a.forme, a.bce) == (
        "ouverture", "RVC CONSEILS ET REALISATIONS INFORMATIQUES", "SA", "0421.449.162")
    assert (a.jugement, a.echeance, a.commune) == ("2026-06-16", "2026-08-16", "Fernelmont")
    assert a.praticiens == [{"nom": "Pierre THIRY", "ville": "Liège", "courriel": "x@example.be"}]


@pytest.mark.parametrize("jour,ref", [("2026-04-02", "(831)"), ("2026-04-28", "(1085)")])
def test_annonce_ouverture_sans_numero(jour, ref):
    assert annee(jour) == ({}, [(ref, "sans_numero", None)])


@pytest.mark.parametrize("jour,ref", [("2025-12-29", "(3129)"), ("2026-03-04", "(491)")])
def test_annonce_sans_nom_du_debiteur_reste_signalee(jour, ref):
    assert annee(jour) == ({}, [(ref, "intitule_inconnu", None)])


def test_cloture_anticipee():  # coupée par un saut de page
    avis_, ecarts = annee("2026-03-18")
    a = avis_["2026/111044"]
    assert ecarts == []
    assert (a.type, a.nom, a.forme, a.bce) == ("fin_cloture", "LEROI INDUSTRIES", "SA", "0429.906.275")
    assert (a.jugement, a.procedure, a.commune) == ("2026-03-10", "20250091", "HASSELT")


def test_prj_sans_cloture_du_transfert_reste_ignoree_ou_signalee():
    texte = (CAS / "annee" / "2026-03-18_1.txt").read_text(encoding="utf-8")
    avis_, ecarts, _ = lire_numero(texte.replace("Clôture anticipative", "Clôture"), "2026-03-18", 1)
    assert avis_ == [] and [e.motif for e in ecarts] == ["intitule_inconnu"]


def test_erratum_non_colle_a_la_faillite_suivante():
    # L'erratum d'une fin de transfert reste signalé sous son propre numéro, pas sous la faillite qui suit.
    texte = (CAS / "annee" / "2026-05-07_1.txt").read_text(encoding="utf-8")
    assert annee("2026-05-07") == ({}, [("(1186)", "intitule_inconnu", None)])
    assert [a.nom for a in faillites(texte, "2026-05-07", 1)] == ["VERSEAU FINTECH SOLUTIONS"]


ARTICLE = "Artikel van de wet over de ruimtelijke ordening.\n"


def test_long_texte_qui_cite_le_transfert_loin_de_la_fin_ignore():
    loi = "La réorganisation judiciaire ou de transfert sous autorité judiciaire.\n" + ARTICLE * 400
    assert lire(loi + "(305)\n") == ([], [], 0)


def test_annonce_inconnue_apres_un_long_texte_signalee():
    loi = ARTICLE * 400 + "Le tribunal a homologué le transfert sous autorité judiciaire.\n"
    avis_, ecarts, _ = lire(loi + "(305)\n")
    assert avis_ == [] and [e.motif for e in ecarts] == ["intitule_inconnu"]


def avec_en_tete(entete):
    return lire(BLOC_ROOT_KOUTER.replace("ROOT KOUTER (SA) AVENUE GEORGES LEMAITRE 26,\n6041 GOSSELIES.", entete))


@pytest.mark.parametrize("entete,nom,forme,rue", [
    # Le mot de rue appartient au nom : l'adresse qui suit la forme a le sien.
    ("4TH AVENUE SCRL RUE DE L’EPARGNE 16, 7000 MONS.", "4TH AVENUE", "SCRL", "RUE DE L’EPARGNE 16"),
    # Forme avant le nom : le mot de rue dit où commence l'adresse.
    ("SPRL HENOC MEDICAL AVENUE LOUISE 207, 1050 IXELLES.", "HENOC MEDICAL", "SPRL", "AVENUE LOUISE 207"),
    ("SPRL CEMRE AVENUE CHAMPS DE REPOS 60, 1140 EVERE.", "CEMRE", "SPRL", "AVENUE CHAMPS DE REPOS 60"),
    ("SCRI EXEMPLE CHAUSSEE DE MONS 4, 1070 ANDERLECHT.", "EXEMPLE", "SCRI", "CHAUSSEE DE MONS 4"),
    ("EXEMPLE CVOA KERKSTRAAT 4, 9000 GENT.", "EXEMPLE", "CVOA", "KERKSTRAAT 4"),
    ("EXEMPLE COMM.VA KERKSTRAAT 4, 9000 GENT.", "EXEMPLE", "COMM.VA", "KERKSTRAAT 4"),
])
def test_formes_anciennes_et_forme_avant_le_nom(entete, nom, forme, rue):
    avis_, ecarts, _ = avec_en_tete(entete)
    assert ecarts == []
    assert (avis_[0].nom, avis_[0].forme, avis_[0].rue) == (nom, forme, rue)


@pytest.mark.parametrize("entete", [
    "SPRL 4TH AVENUE RUE DE L’EPARGNE 16, 7000 MONS.",  # deux mots de rue
    "SRL NOMELI PETITE RUE L’OLIVIER 17, 1030 SCHAERBEEK.",  # « PETITE RUE » est la rue
    "SRL EXEMPLE PLACE VERTE 1, 1000 BRUXELLES.",  # rien ne dit où finit le nom
    "BV JANSSENS ANTOON VAN DER PLUYMSTRAAT 1, 2160 WOMMELGEM.",  # rue néerlandaise en plusieurs mots
    "SRL EXEMPLE CLOS DU PARC RUE HAUTE 1, 1000 BRUXELLES.",
    "SPRL RUE HAUTE 1, 1000 BRUXELLES.",  # pas de nom
    "LES ARMES DE LEON 1921 RUE DES BOUCHERS 13, 1000 BRUXELLES.",  # aucune forme
])
def test_coupure_incertaine_reste_un_ecart(entete):
    avis_, ecarts, _ = avec_en_tete(entete)
    assert avis_ == [] and [e.motif for e in ecarts] == ["forme_inconnue"]


def test_meme_forme_dite_deux_fois():
    avis_, ecarts, _ = avec_en_tete("EXEMPLE-HOLDING GCV COMMV ASSESTEENWEG 41, 1730 ASSE.")
    assert ecarts == []
    assert (avis_[0].nom, avis_[0].forme, avis_[0].rue) == ("EXEMPLE-HOLDING", "COMMV", "ASSESTEENWEG 41")


# L'ordre des langues dans l'en-tête de page change d'une année à l'autre.
def test_entete_dans_l_ordre_de_2025():
    texte = (CAS / "entetes" / "2025-12-31_1.txt").read_text(encoding="utf-8")
    lignes, imprimees = _lignes(texte)
    assert imprimees == {1: 99360, 2: 99361}
    assert not [ligne for ligne, _ in lignes if "MONITEUR BELGE" in ligne or ligne in ("99360", "99361")]
    avis_, ecarts, _ = lire_numero(texte, "2025-12-31", 1)
    assert ecarts == []
    assert [(a.nom, a.forme, a.pdf_page, a.page) for a in avis_] == [("WDB RETAIL", "BV", 1, 99360)]
    lues = {a.reference: a for a in faillites(texte, "2025-12-31", 1)}
    # L'avis à cheval sur les deux pages : l'en-tête ne s'est pas glissé dans ses champs.
    assert (lues["2025/154783"].nom, lues["2025/154783"].pdf_page, lues["2025/154783"].page) == ("BIBEST", 1, 99360)
    assert lues["2025/154783"].jugement == "2025-12-23"


def inverser_entetes(texte):
    return re.sub(
        r"(BELGISCH STAATSBLAD|MONITEUR BELGE)( [^\n]*? )(BELGISCH STAATSBLAD|MONITEUR BELGE)", r"\3\2\1", texte
    )


@pytest.mark.parametrize("chemin", sorted(CAS.rglob("*.txt")), ids=lambda c: f"{c.parent.name}/{c.stem}")
def test_meme_lecture_dans_les_deux_ordres(chemin):
    texte = chemin.read_text(encoding="utf-8")
    inverse = inverser_entetes(texte)
    assert (inverse != texte) == ("MONITEUR BELGE" in texte)
    publie, edition = chemin.stem.split("_")
    assert lire_numero(inverse, publie, int(edition)) == lire_numero(texte, publie, int(edition))
    assert faillites(inverse, publie, int(edition)) == faillites(texte, publie, int(edition))
    assert _lignes(inverse) == _lignes(texte)


# Annonces en prose : lues seulement si la proposition principale suit un gabarit connu.

COURS = "Tribunal de l’entreprise de Liège, division Namur\n"


def prose(corps, ref="(9999)"):
    return lire(COURS + corps + "\n" + ref + "\n")


def texte_annee(jour, ref):
    """La seule annonce `ref` d'un cas d'essai, sur une ligne."""
    texte = (CAS / "annee" / f"{jour}_1.txt").read_text(encoding="utf-8")
    texte = recoller(texte.replace("\f", "\n").split("\n"))
    avant = texte[: texte.index(" " + ref)]
    return avant[avant.rindex("Par jugement"):]


def refusee(resultat, motif="intitule_inconnu"):
    avis_, ecarts, _ = resultat
    assert avis_ == [] and [e.motif for e in ecarts] == [motif]


RVC = texte_annee("2026-07-02", "(1640)")
CEGEC = texte_annee("2026-05-12", "(1249)")
IOTA = texte_annee("2025-12-31", "(3142)")
NORTH = recoller(bloc_annonce("2026-11-05_2.txt", "(2585)").split("\n"))
NORTH = NORTH[NORTH.index("Par jugement"):].removesuffix(" (2585)")


def test_gabarits_relus_seuls():
    for corps, bce in [(RVC, "0421.449.162"), (CEGEC, "0554.830.003"), (IOTA, "0471.482.554"), (NORTH, "0725.446.568")]:
        avis_, ecarts, _ = prose(corps)
        assert ecarts == [] and [a.bce for a in avis_] == [bce]


def remplacer(texte, ancien, nouveau):
    assert ancien in texte
    return texte.replace(ancien, nouveau, 1)


REQUERANTE = ("à la requête de la SA IOTA PRODUCTION, dont le siège est établi à 1310 La Hulpe, clos des Pommiers 7, "
              "inscrite à la B.C.E. sous le n° 0471.482.554, ")


@pytest.mark.parametrize("corps", [
    # Une autre société avant le débiteur.
    remplacer(RVC, "conformément aux", REQUERANTE + "conformément aux"),
    # Débiteur sans numéro : ne pas prendre celui d'un autre.
    remplacer(remplacer(RVC, ", inscrite à la B.C.E. sous le n° 0421.449.162", ""), "pour se terminer le 16 août 2026.",
              "pour se terminer le 16 août 2026. La SRL THIRY AVOCATS, B.C.E. n° 0471.482.554, est désignée."),
    # Débiteur mal formé suivi d'une société bien formée.
    remplacer(IOTA, "dont le siège est sis", "établie") + " La SRL TAIO, dont le siège est sis rue Haute 1, à 1000 Bruxelles, B.C.E. n° 0840.819.259.",
    # Deux numéros distincts.
    RVC + " La SRL THIRY AVOCATS, B.C.E. n° 0471.482.554, intervient.",
    # Deux sociétés avec siège.
    RVC + " La SRL THIRY AVOCATS, dont le siège est à Liège, intervient.",
    # Adresse illisible.
    remplacer(RVC, "à 5380 Fernelmont, rue du Grand Champs 4", "à Fernelmont"),
    # Une phrase finit entre le nom et le siège.
    remplacer(RVC, ", dont le siège", " est en difficulté. Son associée, dont le siège"),
    remplacer(RVC, "RVC CONSEILS ET", "RVC CONSEILS SRL ET"),
])
def test_societe_douteuse_non_publiee(corps):
    avis_, ecarts, _ = prose(corps)
    assert avis_ == [] and len(ecarts) == 1


RAPPEL = "déclaré ouverte la procédure de transfert sous autorité judiciaire de la SA EXEMPLE"
SOCIETE_X = "de la SA EXEMPLE, dont le siège est établi à 5000 Namur, rue Haute 1, inscrite à la B.C.E. sous le n° 0421.449.162"
DEBUT = "Par jugement du 3 septembre 2026, le tribunal de l’entreprise de Liège, division Namur, "


@pytest.mark.parametrize("corps", [
    DEBUT + f"a ordonné la fin anticipée du transfert {SOCIETE_X}, le tribunal ayant, le 16 juin 2026, {RAPPEL}.",
    DEBUT + f"a déclaré la faillite {SOCIETE_X}. Il avait {RAPPEL}.",
    DEBUT + f"a dit n’y avoir lieu à ce que soit {RAPPEL} {SOCIETE_X}.",
    remplacer(CEGEC, "- Déclaré ouverte", "- Rejeté la demande tendant à ce que soit déclaré ouverte"),
    DEBUT + f"a autorisé la modification de l’objectif de la procédure de réorganisation judiciaire introduite par la SA "
    "EXEMPLE, dont le siège est sis rue Haute 1, à 5000 Namur, B.C.E. n° 0421.449.162. Le tribunal a homologué "
    "l’accord amiable et rappelé que le jugement du 2 mars 2026 a autorisé le transfert sous autorité judiciaire.",
    remplacer(RVC, "Cette décision", "Sur tierce opposition, le jugement est rétracté. Cette décision"),
    RVC + " Appel a été formé contre ce jugement.",
    remplacer(NORTH, "a prorogé", "a refusé de proroger"),
])
def test_rappel_ou_fin_non_publie(corps):
    avis_, ecarts, _ = prose(corps)
    assert avis_ == [] and [e.motif for e in ecarts] == ["intitule_inconnu"]


@pytest.mark.parametrize("ajout", [
    " Juge délégué : M. Jean EXEMPLE.",
    " Une offre de Monsieur Paul DUPONT est annexée.",
])
def test_juge_et_tiers_jamais_praticiens(ajout):
    for corps in (RVC, IOTA, CEGEC, NORTH):
        avis_, _, _ = prose(corps + ajout)
        noms = [p["nom"] for p in avis_[0].praticiens]
        assert noms and not {"Jean EXEMPLE", "Paul DUPONT"} & set(noms)


def test_sans_designation_aucun_praticien():
    corps = RVC[: RVC.index(" Cette décision")] + " Juge délégué : M. Jean EXEMPLE. Une offre de Monsieur Paul DUPONT est annexée."
    avis_, _, _ = prose(corps)
    assert avis_[0].praticiens == []


def test_echeance_non_reconnue_signalee():
    avis_, ecarts, _ = prose(remplacer(RVC, "pour se terminer le 16 août 2026", "expirant le 16 août 2026"))
    assert [a.echeance for a in avis_] == [None]
    assert [(e.motif, e.bce) for e in ecarts] == [("date_incoherente", "0421.449.162")]


def test_annonce_au_debut_d_un_long_bloc_signalee():
    refusee(prose(RVC + "\n" + ARTICLE * 400))


def test_deux_annonces_dans_un_bloc_signalees():
    refusee(prose(RVC + "\n" + COURS + IOTA))
    refusee(prose("a déclaré le transfert sous autorité judiciaire.\n" + COURS + RVC))


def test_annonce_de_gand_hors_gabarit():
    t = bloc_fin("2026-10-16_2.txt", "(2396)")
    assert len(lire(t)[0]) == 1
    refusee(lire(t.replace("met zetel te", "en haar vereffening van NV ANDERE met zetel te")))
    refusee(lire(t.replace("Datum vonnis dat de verkoop toestaat", "Faillissement. Datum vonnis dat de verkoop toestaat")))


@pytest.mark.parametrize("nom,attendu", [("Exemple GCV", "EXEMPLE"), ("Exemple COMM VA", "EXEMPLE"),
                                         ("Exemple COMM.V", "EXEMPLE"), ("GCV Exemple", "EXEMPLE")])
def test_normaliser_toutes_les_formes(nom, attendu):
    assert normaliser(nom) == attendu


@pytest.mark.parametrize("entete", [
    "SPRL SOCIETE D’ETUDES ET DE REALISATIONS DE LA RUE HAUTE 12, 1000 BRUXELLES.",
    "SRL BOULANGERIE DE LA RUE HAUTE 12, 1000 BRUXELLES.",
    "SRL FIFTH AVENUE KERKSTRAAT 3, 9000 GENT.",
    "SRL FIFTH AVENUE PLACE FLAGEY 3, 1050 IXELLES.",
    "SRL LA TABLE DU BOULEVARD KERKSTRAAT 5, 9000 GENT.",
])
def test_nom_coupe_reste_un_ecart(entete):
    avis_, ecarts, _ = avec_en_tete(entete)
    assert avis_ == [] and [e.motif for e in ecarts] == ["forme_inconnue"]


JUGE = "Jean EXEMPLE en qualité de juge délégué."


def noms(corps):
    avis_, _, _ = prose(corps)
    return [p["nom"] for p in avis_[0].praticiens]


@pytest.mark.parametrize("corps,ancre,attendu", [
    (RVC, "à 4000 Liège (x@example.be)", "Pierre THIRY"),
    (IOTA, "523 (x@example.be)", "Marc-Alain SPEIDEL"),
])
@pytest.mark.parametrize("lien", [", et M. ", " et Monsieur "])
def test_juge_de_la_meme_phrase_jamais_praticien(corps, ancre, attendu, lien):
    assert noms(remplacer(corps, ancre, ancre + lien + JUGE.rstrip("."))) == [attendu]


@pytest.mark.parametrize("ajout", [
    "Me Paul DUPONT, greffier,", "M. Paul DUPONT, gérant de la débitrice,", "M. Paul DUPONT, administrateur,",
])
def test_dirigeant_ou_greffier_de_la_meme_phrase_jamais_praticien(ajout):
    corps = remplacer(RVC, "à 4000 Liège (x@example.be)", "à 4000 Liège, et " + ajout)
    assert noms(corps) == ["Pierre THIRY"]


def test_premier_nom_douteux_aucun_praticien():
    corps = remplacer(RVC, "Me Pierre THIRY, avocat,", "M. Jean EXEMPLE en qualité de juge délégué,")
    assert noms(corps) == []


def test_plusieurs_praticiens_gardes():
    assert noms(NORTH) == ["Pierre LEGRAS", "François LIGOT"]
    assert noms(CEGEC) == ["Pascal LAMBERT", "Régine MERCIER"]


@pytest.mark.parametrize("ancien,nouveau", [
    (", dont le siège", ", représentée par Monsieur Paul DUPONT, dont le siège"),
    (", dont le siège", ", ayant pour conseil Me Paul DUPONT, dont le siège"),
    (", dont le siège", ", anciennement dénommée EXEMPLE, dont le siège"),
    (", inscrite", ", dont l’administrateur est Monsieur Paul DUPONT, inscrite"),
    (", inscrite", ", Mme Anne DUPONT, inscrite"),
    (", inscrite", ", siège d’exploitation à 4000 Liège, inscrite"),
    (", dont le siège", " de M. Paul DUPONT, dont le siège"),
])
def test_texte_avale_dans_le_nom_ou_la_rue(ancien, nouveau):
    refusee(prose(remplacer(RVC, ancien, nouveau)))


@pytest.mark.parametrize("nom", ["FONDERIES J. MARICHAL", "C.L.J. CONSTRUCT"])
def test_initiales_d_un_nom_gardees(nom):
    avis_, ecarts, _ = prose(remplacer(RVC, "RVC CONSEILS ET REALISATIONS INFORMATIQUES", nom))
    assert ecarts == [] and avis_[0].nom == nom


@pytest.mark.parametrize("ajout", [
    "Le jugement est infirmé.", "Il a été mis à néant.", "Il a mis un terme au transfert.",
])
def test_veto_infirmation_neant_terme(ajout):
    refusee(prose(RVC + " " + ajout))


def test_conversion_avec_echeance():
    avis_, ecarts, _ = prose(IOTA + " Le sursis est accordé pour se terminer le 12 mars 2027.")
    assert ecarts == [] and avis_[0].echeance == "2027-03-12"
    avis_, ecarts, _ = prose(IOTA + " Le sursis est accordé jusqu’au 12 mars 2027.")
    assert [a.echeance for a in avis_] == [None] and [e.motif for e in ecarts] == ["date_incoherente"]


@pytest.mark.parametrize("intertitre", [
    "Nederlandstalige Ondernemingsrechtbank Brussel",
    "Franstalige ondernemingsrechtbank Brussel",
    "Nederlandstalige\nOndernemingsrechtbank Brussel",
    "TRIBUNAL DE L’ENTREPRISE\nfrancophone de Bruxelles",
    "Tribunal de l’entreprise de Liège,\ndivision Namur",
])
def test_intertitre_prefixe_ou_sur_deux_lignes(intertitre):
    avant = intertitre + "\na homologué le transfert sous autorité judiciaire.\n" + ARTICLE * 100
    refusee(lire(avant + COURS + RVC + "\n(9999)\n"))


@pytest.mark.parametrize("ajout", [
    ", par Paul DUPONT, dont le siège", ", en la personne de Paul DUPONT, dont le siège",
    ", gérant Paul DUPONT, dont le siège", ", gérante Anne DUPONT, dont le siège", ", en liquidation, dont le siège"])
def test_mots_avales_dans_le_nom(ajout):
    refusee(prose(remplacer(RVC, ", dont le siège", ajout)))


def test_mots_avales_seulement_entiers():
    avis_, ecarts, _ = prose(remplacer(RVC, "RVC CONSEILS", "PARC GERANTIA"))
    assert ecarts == [] and avis_[0].nom.startswith("PARC GERANTIA")


@pytest.mark.parametrize("qualite", ["dirigeant de la société", "dirigeante", "magistrat délégué"])
def test_dirigeant_ou_magistrat_jamais_praticien(qualite):
    [a], _, _ = prose(remplacer(RVC, "Me Pierre THIRY, avocat,", f"M. Jean EXEMPLE, {qualite},"))
    assert a.praticiens == []
