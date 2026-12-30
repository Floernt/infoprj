# -*- coding: utf-8 -*-
import http.client
import io
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import pytest

from scripts.reprises import moniteur
from scripts.reprises.moniteur import SourceIndisponible, convertir, numeros, telecharger

LUNDI, MARDI = date(2026, 10, 12), date(2026, 10, 13)
BASE = "https://www.ejustice.just.fgov.be/mopdf/"


def pdf(texte):
    """Faux PDF : la conversion est remplacée par la lecture de son contenu."""
    return b"%PDF-1.4\n" + texte.encode() + b"\n%%EOF\n"


class Reseau:
    """Faux « ouvrir » et « attendre », qui notent tout dans un même journal."""

    def __init__(self, reponses):
        self.reponses = {BASE + cle + ".pdf": valeur for cle, valeur in reponses.items()}
        self.journal = []

    def ouvrir(self, url):
        self.journal.append(url.removeprefix(BASE).removesuffix(".pdf"))
        reponse = self.reponses.get(url)
        if isinstance(reponse, list):
            reponse = reponse.pop(0) if len(reponse) > 1 else reponse[0]
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    def attendre(self, secondes):
        self.journal.append(secondes)

    @property
    def demandes(self):
        return [e for e in self.journal if isinstance(e, str)]


@pytest.fixture(autouse=True)
def conversions(monkeypatch):
    """Remplace pdftotext et garde le chemin des PDF temporaires."""
    vus = []

    def faux(chemin):
        vus.append(chemin)
        return chemin.read_bytes().split(b"\n")[1].decode()

    monkeypatch.setattr(moniteur, "convertir", faux)
    return vus


def lire(reseau, du=MARDI, au=MARDI, cache=None):
    return list(numeros(du, au, cache, ouvrir=reseau.ouvrir, attendre=reseau.attendre))


def test_deux_editions_puis_404(conversions):
    reseau = Reseau({"2026/10/13_1": pdf("un"), "2026/10/13_2": pdf("deux")})
    assert lire(reseau) == [(MARDI, 1, "un"), (MARDI, 2, "deux")]
    assert reseau.demandes == ["2026/10/13_1", "2026/10/13_2", "2026/10/13_3"]
    assert conversions and not any(chemin.exists() for chemin in conversions)


def test_fin_de_semaine_jamais_demandee():
    reseau = Reseau({})
    assert lire(reseau, date(2026, 10, 9), date(2026, 10, 12)) == []
    assert reseau.demandes == ["2026/10/09_1", "2026/10/12_1"]


def test_jour_ferie_passe_au_suivant():
    reseau = Reseau({"2026/10/13_1": pdf("un")})
    assert lire(reseau, LUNDI, MARDI) == [(MARDI, 1, "un")]
    assert reseau.demandes[:2] == ["2026/10/12_1", "2026/10/13_1"]


def test_deux_secondes_entre_deux_requetes():
    reseau = Reseau({"2026/10/12_1": pdf("un"), "2026/10/13_1": pdf("deux")})
    lire(reseau, LUNDI, MARDI)
    assert isinstance(reseau.journal[0], str)
    pause, demandes = 0, 0
    for entree in reseau.journal:
        if isinstance(entree, str):
            assert demandes == 0 or pause >= 2
            pause, demandes = 0, demandes + 1
        else:
            pause += entree
    assert demandes == 4


@pytest.mark.parametrize("panne", [
    OSError("503"),
    b"<html>Erreur</html>",
    b"%PDF-1.4\ntronque",
])
def test_panne_persistante_trois_essais(panne, conversions):
    reseau = Reseau({"2026/10/13_1": pdf("un"), "2026/10/13_2": panne})
    lus = []
    with pytest.raises(SourceIndisponible) as erreur:
        for numero in numeros(LUNDI, MARDI, ouvrir=reseau.ouvrir, attendre=reseau.attendre):
            lus.append(numero)
    assert erreur.value.jour == MARDI
    assert lus == [(MARDI, 1, "un")]
    assert reseau.demandes.count("2026/10/13_2") == 3
    assert reseau.journal.count(30) == 2
    assert not any(chemin.exists() for chemin in conversions)


def test_panne_passagere():
    reseau = Reseau({"2026/10/13_1": [OSError("503"), pdf("un")]})
    assert lire(reseau) == [(MARDI, 1, "un")]
    assert reseau.journal[:3] == ["2026/10/13_1", 30, "2026/10/13_1"]


def test_conversion_en_echec(monkeypatch, tmp_path):
    vus = []

    def echec(chemin):
        vus.append(chemin)
        raise OSError("pdftotext : code 1")

    monkeypatch.setattr(moniteur, "convertir", echec)
    reseau = Reseau({"2026/10/13_1": pdf("un")})
    with pytest.raises(SourceIndisponible):
        lire(reseau, cache=tmp_path)
    assert len(vus) == 1 and not vus[0].exists()
    # Le PDF était bon : il n'est ni redemandé ni attendu.
    assert reseau.journal == ["2026/10/13_1"]
    assert list(tmp_path.iterdir()) == []


def test_cache_ecrit_puis_relu_sans_reseau(tmp_path):
    cache = tmp_path / "textes"
    reseau = Reseau({"2026/10/13_1": pdf("a\fb"), "2026/10/13_2": pdf("deux")})
    attendu = [(MARDI, 1, "a\fb"), (MARDI, 2, "deux")]
    assert lire(reseau, cache=cache) == attendu
    assert sorted(f.name for f in cache.iterdir()) == ["2026-10-13.txt", "2026-10-13_2.txt"]

    relecture = Reseau({})
    assert lire(relecture, cache=cache) == attendu
    # Seule l'édition suivante, absente du cache, est demandée.
    assert relecture.demandes == ["2026/10/13_3"]


def test_cache_garde_les_fins_de_ligne(tmp_path):
    (tmp_path / "2026-10-13.txt").write_bytes(b"a\r\n\fb\r\n")
    assert lire(Reseau({}), cache=tmp_path) == [(MARDI, 1, "a\r\n\fb\r\n")]


class Reponse(io.BytesIO):
    def __enter__(self):
        return self


def repondre(monkeypatch, resultat):
    requetes = []

    def faux(requete, timeout):
        requetes.append(requete)
        if isinstance(resultat, Exception):
            raise resultat
        return Reponse(resultat)

    monkeypatch.setattr(urllib.request, "urlopen", faux)
    return requetes


def test_telecharger_en_tete_anonyme(monkeypatch):
    requetes = repondre(monkeypatch, b"contenu")
    assert telecharger(BASE) == b"contenu"
    assert requetes[0].header_items() == [("User-agent", "Mozilla/5.0 (compatible; lecture-moniteur/1.0)")]


def test_telecharger_distingue_le_404(monkeypatch):
    def erreur(code):
        return urllib.error.HTTPError(BASE, code, "", {}, None)

    repondre(monkeypatch, erreur(404))
    assert telecharger(BASE) is None
    for panne in (erreur(503), urllib.error.URLError("réseau"), http.client.IncompleteRead(b"x")):
        repondre(monkeypatch, panne)
        with pytest.raises(OSError):
            telecharger(BASE)


@pytest.mark.parametrize("code, sortie", [(1, b"texte"), (0, b""), (0, b" \r\n\f"), (0, b"\xff" * 50 + b"texte")])
def test_convertir_refuse(monkeypatch, code, sortie):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, code, sortie, b""))
    with pytest.raises((OSError, ValueError)):
        convertir(Path("x.pdf"))


def rendre(monkeypatch, sortie):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, sortie, b""))


# Un substitut encodé, invalide en UTF-8, au milieu d'un texte sain.
MAL_ENCODE = b"a" * 400 + b"\r\n\f\xed\xa0\x80\r\nfin\f"


def test_convertir_tolere_quelques_octets_invalides(monkeypatch):
    rendre(monkeypatch, MAL_ENCODE)
    assert convertir(Path("x.pdf")) == "a" * 400 + "\r\n\f\ufffd\ufffd\ufffd\r\nfin\f"


@pytest.mark.parametrize("invalides, accepte", [(10, True), (11, False)])
def test_convertir_seuil_des_illisibles(monkeypatch, invalides, accepte):
    rendre(monkeypatch, b"a" * (1000 - invalides) + b"\xff" * invalides)
    if accepte:
        assert convertir(Path("x.pdf")).count("\ufffd") == invalides
    else:
        with pytest.raises(ValueError, match="illisible"):
            convertir(Path("x.pdf"))


def test_texte_mal_encode_garde_puis_relu_a_l_identique(monkeypatch, tmp_path):
    rendre(monkeypatch, MAL_ENCODE)
    # La vraie conversion, et non la factice de la fixture.
    monkeypatch.setattr(moniteur, "convertir", convertir)
    lu = lire(Reseau({"2026/10/13_1": pdf("un")}), cache=tmp_path)
    assert lu[0][2].count("\ufffd") == 3
    assert lire(Reseau({}), cache=tmp_path) == lu


def test_cache_mal_encode_tolere(tmp_path):
    (tmp_path / "2026-10-13.txt").write_bytes(MAL_ENCODE)
    (texte,) = [t for _, _, t in lire(Reseau({}), cache=tmp_path)]
    assert texte == "a" * 400 + "\r\n\f\ufffd\ufffd\ufffd\r\nfin\f"


def test_cache_illisible(tmp_path):
    (tmp_path / "2026-10-13.txt").write_bytes(b"\xff" * 100)
    with pytest.raises(SourceIndisponible) as erreur:
        lire(Reseau({}), cache=tmp_path)
    assert erreur.value.jour == MARDI


def test_convertir_trop_long(monkeypatch):
    delais = []

    def bloque(commande, **options):
        delais.append(options["timeout"])
        raise subprocess.TimeoutExpired(commande, options["timeout"])

    monkeypatch.setattr(subprocess, "run", bloque)
    with pytest.raises(OSError, match="pdftotext"):
        convertir(Path("x.pdf"))
    assert delais == [moniteur.DELAI_CONVERSION]


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="pdftotext absent")
def test_convertir_garde_les_sauts_de_page(tmp_path):
    pages = [b"BT /F1 12 Tf 72 700 Td (%s) Tj ET" % mot for mot in (b"Premiere", b"Seconde")]
    objets = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 /MediaBox [0 0 595 842]"
        b" /Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>",
    ]
    for rang, flux in enumerate(pages):
        objets.append(b"<< /Type /Page /Parent 2 0 R /Contents %d 0 R >>" % (4 + 2 * rang))
        objets.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(flux), flux))
    contenu, positions = b"%PDF-1.4\n", []
    for numero, objet in enumerate(objets, 1):
        positions.append(len(contenu))
        contenu += b"%d 0 obj\n%s\nendobj\n" % (numero, objet)
    table = b"".join(b"%010d 00000 n \n" % p for p in positions)
    contenu += b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objets) + 1, table, len(objets) + 1, len(contenu))
    chemin = tmp_path / "deux.pdf"
    chemin.write_bytes(contenu)
    # « convertir » d'origine : la fixture a remplacé celui du module.
    assert [p.strip() for p in convertir(chemin).split("\f")[:2]] == ["Premiere", "Seconde"]


# --- Relais -------------------------------------------------------------------

JETON = "j" * 40
NUMERO = BASE + "2026/10/13_1.pdf"


def refus(code, **entetes):
    message = http.client.HTTPMessage()
    for nom, valeur in entetes.items():
        message[nom.replace("_", "-")] = valeur
    return urllib.error.HTTPError("https://relais.invalid", code, "", message, None)


def relais_repond(monkeypatch, resultat):
    requetes = []

    def faux(requete, timeout):
        requetes.append(requete)
        if isinstance(resultat, Exception):
            raise resultat
        return Reponse(resultat)

    monkeypatch.setattr(moniteur, "_ouvrir_relais", faux)
    return requetes


def test_relais_adresse_et_jeton(monkeypatch):
    requetes = relais_repond(monkeypatch, pdf("x"))
    assert moniteur.telecharger_par_relais(NUMERO, JETON) == pdf("x")
    assert requetes[0].full_url == "https://alerte.infoprj.be/moniteur/2026-10-13_1"
    assert requetes[0].get_header("Authorization") == f"Bearer {JETON}"


def test_relais_seul_le_404_du_moniteur_clot_la_journee(monkeypatch):
    relais_repond(monkeypatch, refus(404, X_Moniteur="absent"))
    assert moniteur.telecharger_par_relais(NUMERO, JETON) is None
    for panne in (refus(404), refus(401), refus(502), http.client.IncompleteRead(b"x")):
        relais_repond(monkeypatch, panne)
        with pytest.raises(OSError):
            moniteur.telecharger_par_relais(NUMERO, JETON)


def test_relais_ne_suit_aucune_redirection():
    assert moniteur._SansRedirection().redirect_request(None, None, 302, "", {}, "https://ailleurs.invalid") is None


def voies(monkeypatch, direct, relais):
    """Voies dont chaque réponse vient d'une liste ; rend aussi l'ordre des appels."""
    appels = []

    def faux(nom, reponses):
        def ouvrir(url, *jeton):
            appels.append(nom)
            reponse = reponses.pop(0)
            if isinstance(reponse, Exception):
                raise reponse
            return reponse
        return ouvrir

    monkeypatch.setattr(moniteur, "telecharger", faux("direct", direct))
    monkeypatch.setattr(moniteur, "telecharger_par_relais", faux("relais", relais))
    return moniteur.Voies(JETON), appels


def test_voies_le_relais_ne_sert_que_si_l_acces_direct_echoue(monkeypatch):
    v, appels = voies(monkeypatch, [pdf("a"), None], [])
    assert (v(NUMERO), v(NUMERO)) == (pdf("a"), None)
    assert appels == ["direct", "direct"] and v.par_relais == 0 and v.panne_relais is None


def test_voies_celle_qui_repond_passe_devant(monkeypatch):
    coupe = ConnectionResetError()
    v, appels = voies(monkeypatch, [coupe, pdf("d")], [pdf("a"), None, OSError()])
    assert (v(NUMERO), v(NUMERO), v(NUMERO)) == (pdf("a"), None, pdf("d"))
    assert appels == ["direct", "relais", "relais", "relais", "direct"]
    assert v.par_relais == 1 and v.panne_relais == "OSError"


def test_voies_page_d_erreur_directe(monkeypatch):
    v, _ = voies(monkeypatch, [b"<html>"], [pdf("a")])
    assert v(NUMERO) == pdf("a")


def test_voies_toutes_deux_coupees(monkeypatch):
    v, _ = voies(monkeypatch, [ConnectionResetError()], [refus(401)])
    with pytest.raises(ConnectionResetError):
        v(NUMERO)
    assert v.panne_relais == "HTTP 401"


@pytest.mark.parametrize("jeton", ["", "court", "a" * 40 + "\n" + "b" * 40, "é" * 40])
def test_voies_jeton_mal_colle(jeton):
    with pytest.raises(ValueError) as erreur:
        moniteur.Voies(jeton)
    assert str(erreur.value) == "jeton du relais mal formé"
