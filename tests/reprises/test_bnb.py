# -*- coding: utf-8 -*-
"""Comptes annuels de la BNB : réponses construites, sans aucun accès réseau."""
import copy
import http.client
import io
import json
import urllib.error
import urllib.request
import uuid
from datetime import date
from pathlib import Path

import pytest
import yaml

from scripts.reprises import bnb

REP = Path(__file__).parent / "bnb"
RACINE = Path(__file__).parents[2]
JOUR = date(2027, 1, 4)
CLE = "cle-d-essai-fictive"
N3, N2, N1 = "2026-00000003", "2025-00000002", "2024-00000001"


def lire(nom):
    return json.loads((REP / f"{nom}.json").read_text(encoding="utf-8"))


class Faux:
    """Remplace « appeler » : mêmes contrats, réponses en mémoire."""

    def __init__(self, **modifs):
        self.reponses = {"references": lire("references"), N3: lire(N3), N1: lire(N1), **modifs}
        self.appels = []

    def __call__(self, url, entetes):
        self.appels.append((url, entetes))
        cle = "references" if url.endswith("/references") else url.split("/")[-2]
        reponse = self.reponses.get(cle)
        if isinstance(reponse, BaseException):
            raise reponse
        if reponse is None or isinstance(reponse, bytes):
            return reponse
        return json.dumps(reponse).encode("utf-8")

    def lus(self):
        return [url.split("/")[-2] for url, _ in self.appels if url.endswith("/accountingData")]


def dossier(**champs):
    return {
        "bce": "0999.999.922", "nom": "Atelier Fictif", "forme": "NV",
        "adresse": {"rue": "Fictief-straat 9", "cp": "2000", "commune": "ANTWER-PEN", "province": "Anvers"},
        "comptes": {"statut": "en_attente"}, **champs,
    }


def connus():
    return {"statut": "ok", "consulte": "2026-12-07", "nace": "47110",
            "exercices": [{"fin": "2024-12-31", "bilan": 5, "fonds_propres": 4, "ca": None,
                           "marge_brute": 3, "resultat": 2, "etp": 1}]}


def depots(**par_reference):
    """Les références d'essai, certains champs remplacés."""
    liste = lire("references")
    for d in liste:
        d.update(par_reference.get("r" + d["ReferenceNumber"][-1], {}))
    return liste


def erreur_http(code):
    return urllib.error.HTTPError("https://exemple.invalid", code, "corps-secret", {}, io.BytesIO(b"corps-secret"))


def test_trois_exercices_de_deux_depots():
    faux, d = Faux(), dossier()
    assert bnb.completer(d, CLE, JOUR, faux) == "ok"
    assert d["comptes"] == {
        "statut": "ok", "consulte": "2027-01-04", "nace": "47110",
        "exercices": [
            {"fin": "2025-12-31", "mois": 12, "bilan": 111111, "fonds_propres": 22222, "ca": None,
             "marge_brute": 33333, "resultat": -4444, "etp": 5.5},
            {"fin": "2024-12-31", "mois": 12, "bilan": 120000, "fonds_propres": 26666, "ca": 99999,
             "marge_brute": 35000, "resultat": 1000.5, "etp": 6},
            {"fin": "2023-12-31", "mois": 12, "bilan": 90000, "fonds_propres": 25000, "ca": 80000,
             "marge_brute": 30000, "resultat": 0, "etp": 4},
        ],
    }
    assert faux.lus() == [N3, N1]


@pytest.mark.parametrize("cp_avis, remplacee", [("2160", True), (None, True), ("2000", False)])
def test_adresse_de_la_bnb_seulement_au_meme_code_postal(cp_avis, remplacee):
    """Un autre code postal : le siège a changé depuis le dernier dépôt, l'avis fait foi."""
    avis = {"rue": "Fictief-straat 9", "cp": cp_avis, "commune": "WOMMEL-GEM", "province": None}
    d = dossier(adresse=dict(avis))
    assert bnb.completer(d, CLE, JOUR, Faux()) == "ok"
    bnb_ = {"rue": "Fictiefstraat 99", "cp": "2160", "commune": "Wommelgem", "province": "Anvers"}
    assert d["adresse"] == (bnb_ if remplacee else avis)
    assert d["nom"] == "Atelier Fictif" and d["forme"] == "NV"


@pytest.mark.parametrize("adresse", [
    None,
    {"Street": "Fictiefstraat", "Number": "1", "PostalCode": "pcd:m2160", "City": "pcd:m2160"},
    {"Street": None, "Number": None, "PostalCode": "2160", "City": "Wommelgem"},
    {"Street": "Fictive", "Number": "1", "PostalCode": "59000", "City": "Lille", "CountryCode": "FR"},
])
def test_adresse_douteuse_ne_remplace_rien(adresse):
    d = dossier(adresse={"rue": "Fictief-straat 9", "cp": "2160", "commune": "WOMMEL-GEM", "province": "Anvers"})
    avant = copy.deepcopy(d["adresse"])
    assert bnb.completer(d, CLE, JOUR, Faux(references=depots(r3={"Address": adresse}))) == "ok"
    assert d["adresse"] == avant


def test_correctif_l_emporte_sur_l_initial():
    correctif = dict(depots()[1], ReferenceNumber="2026-00000009", DepositDate="2026-09-01",
                     DepositType="Correction")
    corrige = dict(lire(N3), ReferenceNumber="2026-00000009")
    corrige["Rubrics"] = [{"Code": "20/58", "Value": "777", "Period": "N"}]
    faux, d = Faux(references=[*depots(), correctif], **{"2026-00000009": corrige}), dossier()
    assert bnb.completer(d, CLE, JOUR, faux) == "ok"
    assert d["comptes"]["exercices"][0]["bilan"] == 777
    assert N3 not in faux.lus()


def test_correctif_posterieur_de_l_exercice_precedent():
    """Il l'emporte sur la colonne N-1 d'un dépôt fait avant lui."""
    correctif = dict(depots()[2], ReferenceNumber="2026-00000010", DepositDate="2026-09-01")
    corrige = {"ReferenceNumber": "2026-00000010", "Rubrics": [{"Code": "20/58", "Value": "888", "Period": "N"}]}
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux(references=[*depots(), correctif], **{"2026-00000010": corrige}))
    assert [(e["fin"], e["bilan"]) for e in d["comptes"]["exercices"]][:2] == [
        ("2025-12-31", 111111), ("2024-12-31", 888)]


def comptes_de(reference, n=None, nm1=None):
    return {"ReferenceNumber": reference, "Rubrics": [
        {"Code": "20/58", "Value": valeur, "Period": periode}
        for periode, valeur in (("N", n), ("NM1", nm1)) if valeur is not None]}


def periodes(debut, fin):
    return {"ExerciseDates": {"startDate": debut, "endDate": fin}}


def resume(d):
    return [(e["fin"], e["bilan"]) for e in d["comptes"]["exercices"]]


@pytest.mark.parametrize("initial, ulterieur", [
    ("m02-a", "m02-o"), ("m02-a-p", "m02-o-p"), ("m02-f", "m120-f-p"), ("m02-f", "m91-f-p"),
])
def test_depot_non_statutaire_ne_masque_pas_les_comptes(initial, ulterieur):
    autre = dict(depots()[1], ReferenceNumber="2026-00000011", DepositDate="2026-07-02", ModelType=ulterieur)
    faux, d = Faux(references=[*depots(r3={"ModelType": initial}), autre]), dossier()
    assert bnb.completer(d, CLE, JOUR, faux) == "ok"
    assert resume(d)[0] == ("2025-12-31", 111111)
    assert "2026-00000011" not in faux.lus()


def test_depot_non_statutaire_ne_bloque_pas_la_colonne_n_1():
    autre = dict(depots()[2], ReferenceNumber="2026-00000012", DepositDate="2026-09-01", ModelType="m120-f-p")
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux(references=[*depots(), autre]))
    assert resume(d)[1] == ("2024-12-31", 120000)


@pytest.mark.parametrize("champs", [{"Currency": "USD"}, {"FullFillLegalValidation": False}, {}])
def test_depot_statutaire_ulterieur_inutilisable_sans_repli(champs):
    """Devise, validation refusée ou PDF seul : l'initial du même exercice ne le remplace pas."""
    ulterieur = dict(depots()[1], ReferenceNumber="2026-00000013", DepositDate="2026-09-01", **champs)
    # Sans champ particulier, le dépôt n'a pas de JSON (404).
    json_ = comptes_de("2026-00000013", n="999") if champs else None
    faux, d = Faux(references=[*depots(), ulterieur], **{"2026-00000013": json_}), dossier()
    bnb.completer(d, CLE, JOUR, faux)
    assert "2025-12-31" not in [fin for fin, _ in resume(d)]
    assert N3 not in faux.lus()


@pytest.mark.parametrize("champs", [{"FullFillLegalValidation": True}, {"FullFillLegalValidation": None}, {}])
def test_validation_legale_non_refusee(champs):
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux(references=depots(r3=champs)))
    assert resume(d)[0] == ("2025-12-31", 111111)


@pytest.mark.parametrize("debut", ["2025-01-02", "2024-12-20"])
def test_colonne_n_1_proche_d_un_exercice_connu_ignoree(debut):
    faux = Faux(references=depots(r3=periodes(debut, "2025-12-31")), **{N2: comptes_de(N2, n="555")})
    d = dossier()
    bnb.completer(d, CLE, JOUR, faux)
    assert resume(d) == [("2025-12-31", 111111), ("2024-12-31", 555), ("2023-12-31", 90000)]


@pytest.mark.parametrize("debut, attendus", [
    ("2025-01-01", ["2025-12-31", "2024-12-31"]),
    ("2025-01-02", ["2025-12-31"]),  # finirait en 2025 : dates douteuses
])
def test_colonne_n_1_sans_exercice_voisin(debut, attendus):
    seul = [depots(r3=periodes(debut, "2025-12-31"))[1]]
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux(references=seul))
    assert [fin for fin, _ in resume(d)] == attendus


@pytest.mark.parametrize("bilan", ["0.00", None])
def test_colonne_n_1_sans_bilan_ignoree(bilan):
    reponse = comptes_de(N3, n="10", nm1=bilan)
    reponse["Rubrics"].append({"Code": "9904", "Value": "0", "Period": "NM1"})
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux(references=[depots()[1]], **{N3: reponse}))
    assert resume(d) == [("2025-12-31", 10)]


@pytest.mark.parametrize("debut, mois", [("2025-01-01", 12), ("2024-07-01", 18)])
def test_duree_des_exercices(debut, mois):
    references = [depots(r3=periodes(debut, "2025-12-31"))[1]]
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux(references=references))
    # La colonne N-1 n'a pas de dépôt à elle : durée inconnue.
    assert [e["mois"] for e in d["comptes"]["exercices"]] == [mois, None]


def test_duree_d_une_colonne_n_1_qui_a_son_depot():
    faux = Faux(references=depots(r2=periodes("2023-07-01", "2024-12-31")))
    d = dossier()
    bnb.completer(d, CLE, JOUR, faux)
    assert [(e["fin"], e["mois"]) for e in d["comptes"]["exercices"]][1] == ("2024-12-31", 18)


def test_rubrique_absente_vaut_none_et_zero_reste_zero():
    reponse = {"ReferenceNumber": N3, "Rubrics": [
        {"Code": "9904", "Value": "0", "Period": "N"},
        {"Code": "20/58", "Value": "12", "Period": "N"}, {"Code": "20/58", "Value": "13", "Period": "N"},
        {"Code": "10/15", "Value": "50"},  # sans période : ni N ni N-1
    ]}
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux(**{N3: reponse, N1: None}))
    assert d["comptes"]["exercices"] == [
        {"fin": "2025-12-31", "mois": 12, "bilan": None, "fonds_propres": None, "ca": None,
         "marge_brute": None, "resultat": 0, "etp": None}]


@pytest.mark.parametrize("champs", [
    {"Currency": "USD"}, {"Currency": None}, {"ModelType": "m120-f-p"}, {"ModelType": "m02-o"},
    {"ModelType": "m212-f-p"}, {"ModelType": None},
])
def test_depot_non_exploitable_ignore(champs):
    faux, d = Faux(references=depots(r3=champs), **{N2: {"ReferenceNumber": N2, "Rubrics": []}}), dossier()
    assert bnb.completer(d, CLE, JOUR, faux) == "ok"
    assert [e["fin"] for e in d["comptes"]["exercices"]] == ["2023-12-31", "2022-12-31"]
    assert N3 not in faux.lus()


@pytest.mark.parametrize("illisible", [None, erreur_http(406)])
def test_depot_sans_json_saute(illisible):
    faux, d = Faux(**{N3: illisible, N2: illisible}), dossier()
    assert bnb.completer(d, CLE, JOUR, faux) == "ok"
    assert [e["fin"] for e in d["comptes"]["exercices"]] == ["2023-12-31", "2022-12-31"]


def test_administrateurs_et_actionnaires_jamais_gardes(capsys):
    d = dossier()
    bnb.completer(d, CLE, JOUR, Faux())
    ecrit = json.dumps(d, ensure_ascii=False) + "".join(capsys.readouterr())
    for interdit in ("Administrators", "Shareholders", "Prenomfictif", "Nomfictif", "Actionprenom",
                     "Actionnom", "Profession inventée", CLE):
        assert interdit not in ecrit


@pytest.mark.parametrize("panne", [
    erreur_http(401), erreur_http(429), erreur_http(500), erreur_http(503), TimeoutError("corps-secret"),
    urllib.error.URLError("corps-secret"), ValueError(f"Invalid header value {CLE!r}"),
])
@pytest.mark.parametrize("ou", ["references", N1])
def test_panne_en_attente_et_comptes_conserves(panne, ou, capsys):
    d = dossier(comptes=connus())
    avant = copy.deepcopy(d)
    assert bnb.completer(d, CLE, JOUR, Faux(**{ou: panne})) == "en_attente"
    assert d == avant
    sortie = "".join(capsys.readouterr())
    assert type(panne).__name__ in sortie
    assert CLE not in sortie and "corps-secret" not in sortie


@pytest.mark.parametrize("cle", [None, ""])
def test_cle_absente(cle):
    faux, d = Faux(), dossier(comptes=connus())
    assert bnb.completer(d, cle, JOUR, faux) == "en_attente"
    assert d["comptes"] == connus() and not faux.appels
    neuf = dossier()
    assert bnb.completer(neuf, cle, JOUR, faux) == "en_attente"
    assert neuf == dossier()


@pytest.mark.parametrize("modifs", [
    {"references": b"<html>corps-secret</html>"},
    {"references": {"message": "corps-secret"}},
    {"references": [None]},
    {"references": [{"ReferenceNumber": N3}]},
    {"references": depots(r3={"ReferenceNumber": "../../autre"})},
    {"references": depots(r3={"EnterpriseName": None})},
    {"references": depots(r3={"EnterpriseNumber": "0999999999"})},
    {"references": depots(r3={"DepositDate": "01/07/2026"})},
    {"references": depots(r3={"ExerciseDates": None})},
    {N3: []},
    {N3: {"ReferenceNumber": N3}},
    {N3: {"ReferenceNumber": "2000-00000001", "Rubrics": []}},
    {N3: {"ReferenceNumber": N3, "Rubrics": ["corps-secret"]}},
    {N3: {"ReferenceNumber": N3, "Rubrics": [{"Code": "20/58", "Value": "1,5", "Period": "N"}]}},
    {N3: {"ReferenceNumber": N3, "Rubrics": [{"Code": "20/58", "Value": "NaN", "Period": "N"}]}},
])
def test_json_inattendu_en_attente(modifs, capsys):
    d = dossier()
    assert bnb.completer(d, CLE, JOUR, Faux(**modifs)) == "en_attente"
    assert d == dossier()
    assert "corps-secret" not in "".join(capsys.readouterr())


@pytest.mark.parametrize("vide", [None, []])
def test_absent(vide):
    d = dossier()
    assert bnb.completer(d, CLE, JOUR, Faux(references=vide)) == "absent"
    assert d == dossier(comptes={"statut": "absent", "consulte": "2027-01-04"})
    d = dossier(comptes=connus())
    assert bnb.completer(d, CLE, JOUR, Faux(references=vide)) == "absent"
    assert d["comptes"] == connus()


def test_aucun_depot_lisible():
    faux = Faux(**{N3: None, N2: None, N1: None})
    d = dossier()
    assert bnb.completer(d, CLE, JOUR, faux) == "absent"
    assert d["comptes"] == {"statut": "absent", "consulte": "2027-01-04", "nace": "47110"}
    d = dossier(comptes=connus())
    assert bnb.completer(d, CLE, JOUR, faux) == "absent"
    assert d["comptes"] == connus()


@pytest.mark.parametrize("avis, bnb_, concordent", [
    ("Delibarn Wommelgem", "DELIBARN WOMMELGEM", True),
    ("Delibarn", "DELIBARN WOMMELGEM NV", True),
    ("Boulangerie Dupont", "BOULANGERIE DUPOND", True),
    ("Atelier Fictif", "TRANSPORTS IMAGINAIRES", False),
    ("Bat", "COMBAT", False),
    ("Atelier Fictif", "SA", False),
])
def test_concordance_du_nom(avis, bnb_, concordent):
    references = [dict(x, EnterpriseName=bnb_) for x in depots()]
    faux, d = Faux(references=references), dossier(nom=avis)
    avant = copy.deepcopy(d)
    resultat = bnb.completer(d, CLE, JOUR, faux)
    assert resultat == ("ok" if concordent else "discordance")
    if not concordent:
        assert d == avant and not faux.lus()


def test_sans_nom_rien_n_est_verifiable():
    d = dossier(nom=None)
    assert bnb.completer(d, CLE, JOUR, Faux()) == "en_attente"
    assert d == dossier(nom=None)


def test_entetes_et_adresses():
    faux = Faux()
    bnb.completer(dossier(), CLE, JOUR, faux)
    base = "https://ws.cbso.nbb.be/authentic"
    assert [url for url, _ in faux.appels] == [
        f"{base}/legalEntity/0999999922/references",
        f"{base}/deposit/{N3}/accountingData", f"{base}/deposit/{N1}/accountingData"]
    assert [e["Accept"] for _, e in faux.appels] == [
        "application/json", "application/x.jsonxbrl", "application/x.jsonxbrl"]
    identifiants = [e["X-Request-Id"] for _, e in faux.appels]
    assert len({uuid.UUID(i) for i in identifiants}) == 3
    for _, entetes in faux.appels:
        assert set(entetes) == {"NBB-CBSO-Subscription-Key", "X-Request-Id", "Accept", "User-Agent"}
        assert entetes["NBB-CBSO-Subscription-Key"] == CLE
        assert entetes["User-Agent"] == "Mozilla/5.0 (compatible; lecture-moniteur/1.0)"


def test_appeler(monkeypatch):
    vus = []

    def urlopen(requete, timeout):
        vus.append((requete, timeout))
        if "absent" in requete.full_url:
            raise erreur_http(404)
        if "coupe" in requete.full_url:
            raise http.client.IncompleteRead(b"corps-secret")
        if "refus" in requete.full_url:
            raise erreur_http(401)
        return io.BytesIO(b"[]")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    entetes = {"NBB-CBSO-Subscription-Key": CLE, "Accept": "application/json"}
    assert bnb.appeler("https://exemple.invalid/ok", entetes) == b"[]"
    requete, delai = vus[0]
    assert delai == 120
    # La clé ne suit pas une redirection.
    assert CLE in requete.unredirected_hdrs.values() and CLE not in requete.headers.values()
    assert bnb.appeler("https://exemple.invalid/absent", entetes) is None
    with pytest.raises(OSError) as erreur:
        bnb.appeler("https://exemple.invalid/coupe", entetes)
    assert "corps-secret" not in str(erreur.value)
    with pytest.raises(urllib.error.HTTPError):
        bnb.appeler("https://exemple.invalid/refus", entetes)


def test_identite():
    faux = Faux()
    assert bnb.identite("0999.999.922", CLE, faux) == {
        "nom": "ATELIER FICTIF", "forme": "NV",
        "adresse": {"rue": "Fictiefstraat 99", "cp": "2160", "commune": "Wommelgem", "province": "Anvers"}}
    assert len(faux.appels) == 1


def test_identite_en_francais_et_forme_inconnue():
    fr = Faux(references=depots(r3={"Language": "FR", "LegalForm": "lgf:m610", "Address": None}))
    assert bnb.identite("0999999922", CLE, fr) == {"nom": "ATELIER FICTIF", "forme": "SRL", "adresse": None}
    autre = Faux(references=depots(r3={"LegalForm": "417"}))
    assert bnb.identite("0999999922", CLE, autre)["forme"] is None


@pytest.mark.parametrize("reponse", [None, [], erreur_http(500), b"pas du json", depots(r3={"EnterpriseName": ""})])
def test_identite_indisponible(reponse):
    assert bnb.identite("0999999922", CLE, Faux(references=reponse)) is None
    assert bnb.identite("0999999922", None, Faux()) is None


@pytest.mark.parametrize("nace, secteur", [
    ("01110", "Agriculture"), ("10110", "Industrie et énergie"), ("43210", "Construction"),
    ("47110", "Commerce"), ("49410", "Transport et logistique"), ("56101", "Hôtels, cafés, restaurants"),
    ("62020", "Informatique et communication"), ("68100", "Immobilier"), ("64200", "Services aux entreprises"),
    ("82990", "Services aux entreprises"), ("86210", "Santé, enseignement, action sociale"),
    ("84110", "Culture, loisirs, autres services"), ("96021", "Culture, loisirs, autres services"),
    ("", ""), (None, ""), ("00000", ""), ("04000", ""), ("5", ""), ("ab123", ""),
])
def test_secteur(nace, secteur):
    assert bnb.secteur(nace) == secteur


def test_secteurs_et_divisions():
    assert bnb.SECTEURS == (
        "Agriculture", "Industrie et énergie", "Construction", "Commerce", "Transport et logistique",
        "Hôtels, cafés, restaurants", "Informatique et communication", "Immobilier",
        "Services aux entreprises", "Santé, enseignement, action sociale", "Culture, loisirs, autres services")
    divisions = yaml.safe_load((RACINE / "data" / "nace-divisions.yml").read_text(encoding="utf-8"))
    assert len(divisions) == 87 and all(isinstance(c, str) and bnb.secteur(c) for c in divisions)
    assert divisions["56"] == "Activités de service de restauration"
