# -*- coding: utf-8 -*-
"""Banque-Carrefour : réponses inventées, bâties sur les schémas publics du service, sans accès réseau."""
import base64
import hashlib
import io
import json
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone

import pytest

from scripts.reprises import bce

JOUR = date(2027, 1, 9)
ACCES = ("utilisateur&co", "mot-de-passe-fictif")
NUMERO = "0999999922"


def x(nom, *contenu):
    return f"<d:{nom}>{''.join(contenu)}</d:{nom}>"


def libelle(texte, langue="fr", nom="Description"):
    return x(nom, x("Value", texte), x("Language", langue))


def periode(nom, debut="2010-01-01", fin=""):
    return x(nom, x("Begin", debut), x("End", fin) if fin else "")


def nom(texte, code="001", fin=""):
    return x("Denomination", x("Code", code), libelle(texte), periode("ValidityPeriod", fin=fin))


def contact(type_, valeur):
    return x("ContactInformation", x("ContactType", type_), libelle("type"), x("Value", valeur))


def activite(code, texte="Menuiserie", version="2025", groupe="001", classe="MAIN", fin=""):
    return x("Activity", x("Code", code), x("ActivityGroupAdministration", x("ActivityGroup", groupe)),
             x("Version", version), libelle("Schrijnwerk", "nl"), libelle(texte), periode("Period", fin=fin),
             x("ActivityClassification", x("Code", classe)))


PERSONNES = (contact("001", "04 222 33 44") + contact("004", "jean.dupont@exemple.be"),
             x("Function", x("Code", "10002"), libelle("Administrateur"), periode("Period"),
               x("Person", x("Surname", "Dupont"), x("GivenName", "Jean"))))


def societe(noms=nom("Atelier Fictif"), contacts=contact("003", "www.Exemple.be"), activites=activite("43320"),
            type_="ELP", numero="999999922", fin=""):
    return x("Enterprise", x("Number", numero), periode("Period", "1999-03-01+01:00", fin), x("TypeOfEnterprise", type_),
             noms, contacts, PERSONNES[0], activites, PERSONNES[1])


def etablissement(nom_="Atelier de Liège", rue="Rue Neuve", type_="BAET", suite="", numero=NUMERO):
    return x("Establishment", x("EstablishmentNumber", "2000000001"), periode("Period"), x("EnterpriseNumber", numero),
             libelle(nom_, nom="PrimaryDenomination") if nom_ else "",
             x("Address", x("Street", libelle(rue)), x("HouseNumber", "5"), x("Box", "2"), x("Zipcode", "4000"),
               x("Municipality", x("Code", "62063"), libelle("Liège")), x("TypeOfAddress", x("Code", type_)), suite))


class Faux:
    """Remplace « appeler » ; reprend la référence de la demande, comme le service."""

    def __init__(self, entreprise=None, sieges="", code="00001", situation="2027-01-08", reference=None, brut=None):
        self.corps = {"ReadEnterprise": societe() if entreprise is None else entreprise,
                      "ReadEstablishmentByEnterpriseNumber": sieges}
        self.code, self.situation, self.reference, self.brut = code, situation, reference, brut
        self.demandes = []

    def __call__(self, action, message):
        operation = action.removeprefix("http://fgov.economie.be/kbopub/")
        demande = ET.fromstring(message)
        self.demandes.append((operation, demande))
        if isinstance(self.brut, BaseException):
            raise self.brut
        if self.brut:
            return self.brut
        reference = self.reference or demande.findtext(f".//{bce.M}Id")
        date_ = f"<SnapshotDate>{self.situation}</SnapshotDate>" if self.situation else ""
        return (f'<s:Envelope xmlns:s="{bce.SOAP}"><s:Header><ReplyContext xmlns="{bce.MES}">'
                f"<RequestId>{reference}</RequestId><ReplyId>r</ReplyId><ReplyStatus><Code>{self.code}</Code>"
                f"</ReplyStatus><AccountBalance>2999</AccountBalance>{date_}</ReplyContext></s:Header><s:Body>"
                f'<{operation}Reply xmlns="{bce.MES}" xmlns:d="{bce.DAT}">{self.corps[operation]}</{operation}Reply>'
                f"</s:Body></s:Envelope>").encode()


def faute(texte):
    return (f'<s:Envelope xmlns:s="{bce.SOAP}"><s:Body><s:Fault><faultcode>soap:Server</faultcode>'
            f"<faultstring>{texte}</faultstring></s:Fault></s:Body></s:Envelope>").encode()


def dossier(**champs):
    return {"bce": "0999.999.922", "nom": "ATELIER FICTIF", **champs}


def lire(**options):
    d = dossier()
    assert bce.completer(d, ACCES, JOUR, Faux(**options)) == "ok"
    return d["registre"]


def test_donnees_gardees_et_rien_d_autre():
    lu = lire(sieges=etablissement())
    assert lu == {
        "statut": "ok", "consulte": "2027-01-09", "situation": "2027-01-08", "creation": "1999-03-01", "version": "2025",
        "activites": [{"code": "43320", "libelle": "Menuiserie", "principale": True}],
        "noms": ["Atelier de Liège"], "sites": ["http://www.exemple.be"],
        "etablissements": [{"nom": "Atelier de Liège", "rue": "Rue Neuve 5 bte 2", "cp": "4000", "commune": "Liège"}]}
    texte = json.dumps(lu, ensure_ascii=False)
    assert not any(interdit in texte for interdit in ("Dupont", "Jean", "@", "222 33 44"))


def test_demande_signee_sans_le_mot_de_passe():
    faux = Faux()
    bce.completer(dossier(), ACCES, JOUR, faux)
    assert [o for o, _ in faux.demandes] == ["ReadEnterprise", "ReadEstablishmentByEnterpriseNumber"]
    sels = set()
    for _, demande in faux.demandes:
        assert ACCES[1] not in ET.tostring(demande, encoding="unicode")
        jeton = next(e for e in demande.iter() if e.tag.endswith("}UsernameToken"))
        champs = {e.tag.split("}")[1]: e.text for e in jeton}
        sel = base64.b64decode(champs["Nonce"])
        attendu = hashlib.sha1(sel + champs["Created"].encode() + ACCES[1].encode()).digest()
        assert base64.b64decode(champs["Password"]) == attendu and champs["Username"] == ACCES[0]
        assert demande.findtext(f".//{bce.D}EnterpriseNumber") == NUMERO
        sels.add(sel)
    assert len(sels) == 2


def test_empreinte_connue():
    moment = datetime(2027, 1, 9, 14, 0, 0, 5000, tzinfo=timezone.utc)
    message = bce._enveloppe("", "r", ACCES, moment, b"0123456789abcdef").decode()
    assert "<wsu:Created>2027-01-09T14:00:00.005Z</wsu:Created>" in message
    assert "<wsu:Expires>2027-01-09T14:05:00.005Z</wsu:Expires>" in message


def test_nom_different_rien_n_est_repris():
    d, faux = dossier(), Faux(societe(noms=nom("Boulangerie Autre")))
    assert bce.completer(d, ACCES, JOUR, faux) == "discordance"
    assert "registre" not in d and len(faux.demandes) == 1


@pytest.mark.parametrize("noms, attendu", [
    (nom("Atelier Fictif SA"), "ok"),
    (nom("Autre société") + nom("Atelier Fictif", "002"), "ok"),
    (nom("Autre société") + nom("Atelier", "002"), "discordance"),       # abréviation seulement contenue
    (nom("Autre société") + nom("Atelier Fictif", "003"), "discordance"),  # nom commercial : ne prouve rien
    (nom("Autre société") + nom("Atelier Fictif", fin="2015-01-01"), "discordance"),  # ancien nom
])
def test_concordance_du_nom(noms, attendu):
    assert bce.completer(dossier(), ACCES, JOUR, Faux(societe(noms=noms))) == attendu


def test_personne_physique_jamais_reprise():
    d = dossier()
    assert bce.completer(d, ACCES, JOUR, Faux(societe(type_="EPP"))) == "absent"
    assert d["registre"] == {"statut": "absent", "consulte": "2027-01-09"}


@pytest.mark.parametrize("code", ["00010", "00014", "00016"])
def test_numero_inconnu(code):
    ancien = {"statut": "ok", "situation": "2026-12-01"}
    d = dossier(registre=ancien)
    assert bce.completer(d, ACCES, JOUR, Faux("", code=code, situation=None)) == "absent"
    assert d["registre"] is ancien


@pytest.mark.parametrize("options", [
    {"code": "00005"}, {"situation": None}, {"reference": "autre"}, {"entreprise": societe(numero="999999823")},
    {"sieges": etablissement(numero="0999999823")}, {"brut": b"<html>"}, {"brut": b"<!DOCTYPE a><a/>"},
    {"brut": faute("Unmarshalling Error")}, {"brut": TimeoutError()},
    {"brut": urllib.error.HTTPError("u", 503, "nom secret", {}, None)}])
def test_reponse_inattendue_ne_touche_a_rien(options, capsys):
    ancien = {"statut": "ok", "situation": "2026-12-01"}
    d = dossier(registre=ancien)
    assert bce.completer(d, ACCES, JOUR, Faux(**options)) == "en_attente"
    assert d["registre"] is ancien
    sortie = "".join(capsys.readouterr())
    assert "Fiche BCE non lue" in sortie
    assert not any(m in sortie.lower() for m in ("fictif", "999", "secret", "unmarshalling"))


def test_sans_nom_rien_n_est_demande():
    faux = Faux()
    assert bce.completer(dossier(nom=None), ACCES, JOUR, faux) == "en_attente" and not faux.demandes


@pytest.mark.parametrize("texte, motif", [
    ("The security token could not be authenticated or authorized", "identifiants"),
    ("You must go to https://exemple and accept the terms\nof service!", "conditions"),
    ("Quota Exceeded!", "requêtes"), ("Your balance is empty!", "requêtes")])
def test_refus_general(texte, motif):
    with pytest.raises(bce.Blocage, match=motif):
        bce.completer(dossier(), ACCES, JOUR, Faux(brut=faute(texte)))


def test_activites_version_ordre_et_doublons():
    lu = lire(entreprise=societe(activites=(
        activite("7022001", "Ancienne", "2003") + activite("16230", "Bois 2008", "2008")
        + activite("46731", "Gros", classe="SECO") + activite("43320", "ONSS", groupe="006")
        + activite("16230", "Charpentes") + activite("43320", "Doublon", classe="SECO")
        + activite("31000", "Cessée", fin="2020-01-01"))))
    assert lu["version"] == "2025"
    assert [(a["code"], a["libelle"], a["principale"]) for a in lu["activites"]] == [
        ("16230", "Charpentes", True), ("43320", "ONSS", True), ("46731", "Gros", False)]


def test_activites_anciennes_seulement():
    assert lire(entreprise=societe(activites=activite("75130", version="2003")))["activites"] == []
    assert lire(entreprise=societe(activites=activite("16230", version="2008")))["version"] == "2008"


def test_societe_arretee_garde_ce_qui_a_fini_avec_elle():
    lu = lire(entreprise=societe(fin="2026-12-01", noms=nom("Atelier Fictif", fin="2026-12-01"), activites=(
        activite("43320", fin="2026-12-01") + activite("31000", fin="2020-01-01"))))
    assert [a["code"] for a in lu["activites"]] == ["43320"]


@pytest.mark.parametrize("valeur, attendu", [
    ("www.Exemple.be", "http://www.exemple.be"), ("https://exemple.be/fr/", "https://exemple.be/fr/"),
    ("exemple.be/bois", "http://exemple.be/bois"), ("info@exemple.be", None), ("https://x@exemple.be", None),
    ("néant", None), ("javascript:alert(1)", None), ("", None)])
def test_site(valeur, attendu):
    assert lire(entreprise=societe(contacts=contact("003", valeur)))["sites"] == ([attendu] if attendu else [])


def test_plusieurs_sites_sans_doublon():
    contacts = contact("003", "www.b.be") + contact("003", "a.be") + contact("003", "www.b.be")
    assert lire(entreprise=societe(contacts=contacts))["sites"] == ["http://www.b.be", "http://a.be"]


def test_etablissements_adresse_radiee_ou_protegee():
    lu = lire(sieges=(etablissement(None, "Rue B") + etablissement("Atelier Fictif", "Rue A")
                      + etablissement(suite=x("StrikingOff", "2020-01-01")) + etablissement(type_="NOAD")))
    assert [e["rue"] for e in lu["etablissements"]] == ["Rue A 5 bte 2", "Rue B 5 bte 2"]
    assert [e["nom"] for e in lu["etablissements"]] == [None, None] and lu["noms"] == []  # le nom officiel n'est pas un nom commercial


def test_noms_commerciaux_sans_doublon():
    noms = nom("Atelier Fictif") + nom("Bois Vert", "003") + nom("BOIS VERT", "003") + nom("Vieux nom", "003", "2012-01-01")
    assert lire(entreprise=societe(noms=noms))["noms"] == ["Bois Vert"]


def test_appel_reel_une_faute_soap_est_lue(monkeypatch):
    recues = []

    def ouvrir(requete, timeout):
        recues.append(requete)
        raise urllib.error.HTTPError(requete.full_url, 500, "", {}, io.BytesIO(b"<faute/>"))

    monkeypatch.setattr(urllib.request, "urlopen", ouvrir)
    assert bce.appeler("http://action", b"<m/>") == b"<faute/>"
    requete, = recues
    assert requete.full_url.startswith("https://") and requete.get_method() == "POST"
    assert requete.get_header("Soapaction") == '"http://action"' and "avroy" not in str(requete.headers).lower()


# --- Identité d'une société dont l'avis ne donne pas le nom ----------------------

def siege(type_="REGO", suite="", cp="4000"):
    return x("Address", x("Street", libelle("Rue Neuve")), x("HouseNumber", "5"), x("Zipcode", cp),
             x("Municipality", x("Code", "62063"), libelle("Liège")), x("TypeOfAddress", x("Code", type_)), suite)


def forme(texte, actuelle=""):
    return x("JuridicalForm", x("Code", "0"), libelle(texte),
             x("JuridicalFormCAC", x("Code", "0"), libelle(actuelle), x("CACDate", "2019-05-01")) if actuelle else "")


def test_identite():
    faux = Faux(societe(noms=forme("Société anonyme") + nom("Atelier Fictif") + siege()))
    assert bce.identite("0999.999.922", ACCES, faux) == {
        "nom": "Atelier Fictif", "forme": "SA",
        "adresse": {"rue": "Rue Neuve 5", "cp": "4000", "commune": "Liège", "province": "Liège"}}
    assert len(faux.demandes) == 1


@pytest.mark.parametrize("element, attendu", [
    (forme("Société privée à responsabilité limitée", "Société à responsabilité limitée"), "SRL"),
    (forme("Forme inattendue"), None), ("", None)])
def test_identite_forme(element, attendu):
    assert bce.identite(NUMERO, ACCES, Faux(societe(noms=element + nom("X Y"))))["forme"] == attendu


def test_identite_forme_dans_la_langue_du_nom():
    neerlandais = x("Denomination", x("Code", "001"), libelle("Fictief", "nl"), periode("ValidityPeriod"))
    assert bce.identite(NUMERO, ACCES, Faux(societe(noms=forme("Société anonyme") + neerlandais)))["forme"] == "NV"


@pytest.mark.parametrize("adresse", [
    "", siege("ABBR"), siege(suite=x("StrikingOff", "2020-01-01")), siege(cp="75001")])
def test_identite_sans_siege_sur(adresse):
    assert bce.identite(NUMERO, ACCES, Faux(societe(noms=nom("X Y") + adresse)))["adresse"] is None


@pytest.mark.parametrize("options", [
    {"code": "00010"}, {"entreprise": societe(type_="NP")}, {"entreprise": societe(noms="")},
    {"entreprise": societe(noms=nom("Ancien nom", fin="2015-01-01"))}])
def test_identite_inconnue(options):
    assert bce.identite(NUMERO, ACCES, Faux(**options)) is None


def test_identite_panne_et_refus_ne_passent_pas_pour_une_inconnue():
    with pytest.raises(OSError):
        bce.identite(NUMERO, ACCES, Faux(brut=OSError()))
    with pytest.raises(ValueError):
        bce.identite(NUMERO, ACCES, Faux(societe(numero="999999823")))
    with pytest.raises(bce.Blocage):
        bce.identite(NUMERO, ACCES, Faux(brut=faute("Quota exceeded")))


@pytest.mark.parametrize("entete, nom_, attendu", [
    ("FONDERIES J. MARICHAL, KETIN ET CIE ,.", "Fonderies J. Marichal, Ketin & Cie", True),
    ("CABINET D’ETUDE EN GESTION, EXPERTISE-COMPTABLE ET CONSEIL FISCAL CEULEMA RUE DES TROIS ROIS(DAL) 5, 4607 DALHEM.",
     "Cabinet d'Etude en gestion, expertise-comptable et conseil fiscal Ceulemans & Partners", True),
    ("FONDERIES J. MARICHAL, KETIN ET CIE ,.", "Boulangerie Autre", False),
    ("BOULANGERIE DUPONT RUE ATELIER 5, 4000 LIEGE", "Atelier", False),
    ("", "Atelier", False), (None, "Atelier", False)])
def test_annonce_le_nom(entete, nom_, attendu):
    assert bce.annonce_le_nom(entete, nom_) is attendu
