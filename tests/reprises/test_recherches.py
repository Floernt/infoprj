# -*- coding: utf-8 -*-
"""Recherche web du samedi : sociétés et pages fictives, dépôt distant local."""
import json
import subprocess
import urllib.error
from copy import deepcopy
from datetime import date

import pytest

from scripts import build_reprises
from scripts import recherches_reprises as tache
from scripts.reprises import web
from scripts.reprises.dossiers import enregistrer
from tests.reprises.test_pages import fictif
from tests.reprises.test_web import EXTRAIT, PAGE, URL, dossier, element

JOUR = date(2026, 12, 28)
NUMERO = "0999000129"
SOURCE = "<html><head><title>T</title></head><body><script>x()</script>" + "".join(
    f"<p>{ligne}</p>" for ligne in PAGE.split("\n")) + "</body></html>"
OUI = {"soutenue": True, "societe": True, "apport": True, "personne": False, "defavorable": False}


def societe(**champs):
    return fictif(**{**dossier(), "web": {"statut": "en_attente"}, **champs})


@pytest.fixture
def poste(tmp_path, monkeypatch):
    enregistrer(tmp_path / "d", {"0999.000.129": societe()}, {"dernier_jour_lu": "2026-12-27"})
    monkeypatch.setattr(tache, "telecharger", lambda url: (url, "text/html", SOURCE.encode(), "utf-8"))
    return tmp_path


def lancer(poste, *etape, jour=JOUR):
    return tache.main(["--donnees", str(poste / "d"), "--recherches", str(poste / "r"),
                       "--travail", str(poste / "t"), "--today", jour.isoformat(), *etape])


def proposer(poste, *elements, **champs):
    (poste / "t").mkdir(exist_ok=True)
    (poste / "t" / f"{NUMERO}.proposition.json").write_text(json.dumps(
        {"resume": None, "secteur": "construction", "elements": list(elements), **champs}), encoding="utf-8")


def juger(poste, *verdicts):
    (poste / "t" / f"{NUMERO}.verdicts.json").write_text(json.dumps({"verdicts": list(verdicts)}), encoding="utf-8")


def resultat(poste):
    return json.loads((poste / "r" / f"{NUMERO}.json").read_text(encoding="utf-8"))


def enregistre(**champs):
    return {"statut": "ok", "consulte": "2026-12-28", "regles": web.REGLES, "secteur": None, "resume": None,
            "elements": [element()], **champs}


def a_faire(poste, capsys, *options):
    assert lancer(poste, "a-faire", *options) == 0
    return [s["numero"] for s in json.loads(capsys.readouterr().out)["a_faire"]]


# --- Parcours -------------------------------------------------------------------

def test_parcours_complet(poste, capsys):
    assert a_faire(poste, capsys) == ["0999.000.129"]
    assert lancer(poste, "ouvrir", URL) == 0
    assert EXTRAIT in capsys.readouterr().out
    proposer(poste, element(), element(texte="L’entreprise compte 45 escaliers."))
    assert lancer(poste, "controler", NUMERO) == 0
    sortie = capsys.readouterr().out
    assert "1 phrase(s) gardée(s) sur 2" in sortie and "soutenue" in sortie
    juger(poste, {"numero": 1, **OUI})
    assert lancer(poste, "enregistrer", NUMERO) == 0
    assert [e["texte"] for e in resultat(poste)["elements"]] == [element()["texte"]]
    assert "contexte" not in resultat(poste)["elements"][0]
    capsys.readouterr()
    assert a_faire(poste, capsys) == []


@pytest.mark.parametrize("verdict", [{**OUI, "soutenue": False}, {**OUI, "personne": True}, {"soutenue": True}])
def test_phrase_non_confirmee(poste, verdict):
    lancer(poste, "ouvrir", URL)
    proposer(poste, element())
    lancer(poste, "controler", NUMERO)
    juger(poste, {"numero": 1, **verdict})
    assert lancer(poste, "enregistrer", NUMERO) == 0
    assert resultat(poste) == {"statut": "absent", "consulte": "2026-12-28", "regles": web.REGLES}


def test_sans_verdict_rien_n_est_enregistre(poste, capsys):
    lancer(poste, "ouvrir", URL)
    proposer(poste, element())
    lancer(poste, "controler", NUMERO)
    assert lancer(poste, "enregistrer", NUMERO) == 1
    assert not (poste / "r").exists()


def test_page_citee_sans_avoir_ete_ouverte(poste, capsys):
    proposer(poste, element())
    assert lancer(poste, "controler", NUMERO) == 0
    assert "0 phrase(s) gardée(s) sur 1" in capsys.readouterr().out


def test_numero_etranger_aux_dossiers(poste, capsys):
    assert lancer(poste, "controler", "../../etc") == 1


def test_donnees_absentes(tmp_path, capsys):
    assert lancer(tmp_path, "a-faire") == 1
    assert "donnees-reprises" in capsys.readouterr().err


def test_resultat_d_un_dossier_disparu_retire(poste, capsys):
    (poste / "r").mkdir()
    (poste / "r" / "0999000228.json").write_text("{}", encoding="utf-8")
    a_faire(poste, capsys)
    assert list((poste / "r").iterdir()) == []


# --- Pages ----------------------------------------------------------------------

def test_texte_des_pages():
    assert tache.texte_de("<head><title>non</title><body><style>p{}</style><h1>Menuiserie</h1><p>Portes en "
                          "<b>bois</b> &amp; ch&acirc;ssis<br>Li\nège</p>") == "Menuiserie\nPortes en bois & châssis\nLi ège"


@pytest.mark.parametrize("url", ["file:///etc/passwd", "https://www.facebook.com/x",
                                 "https://busibee.be/fr/x", "ftp://a.example/b"])
def test_adresse_refusee(poste, url):
    assert lancer(poste, "ouvrir", url) == 1


def test_renvoi_vers_un_site_exclu(poste, monkeypatch):
    monkeypatch.setattr(tache, "telecharger", lambda url: ("https://www.linkedin.com/x", "text/html", b"<p>a", None))
    assert lancer(poste, "ouvrir", URL) == 1
    assert not (poste / "t" / "pages").exists()


def test_page_qui_refuse(poste, monkeypatch, capsys):
    def refuser(url):
        raise urllib.error.HTTPError(url, 403, "non", {}, None)
    monkeypatch.setattr(tache, "telecharger", refuser)
    assert lancer(poste, "ouvrir", URL) == 1
    assert "HTTP 403" in capsys.readouterr().err


def test_pdf_refuse(poste, monkeypatch):
    monkeypatch.setattr(tache, "telecharger", lambda url: (url, "application/pdf", b"%PDF", None))
    assert lancer(poste, "ouvrir", URL) == 1


# --- Relecture à la construction --------------------------------------------------

def test_relire_ne_publie_pas_l_extrait():
    assert web.relire(enregistre(), dossier(), JOUR) == {
        "statut": "ok", "consulte": "2026-12-28", "secteur": None, "resume": None,
        "elements": [{"texte": element()["texte"], "url": URL, "titre": "verlinette.example"}]}


@pytest.mark.parametrize("faux", [
    enregistre(consulte="2027-01-01"), enregistre(regles=1), {"statut": "absent", "consulte": "2026-12-28"}, enregistre(consulte="20261228"), enregistre(statut="autre"),
    enregistre(elements=[]), enregistre(elements=None), [], None, {},
    enregistre(elements=[element(texte="L’entreprise est en faillite.")]),
    enregistre(elements=[element(texte="Le gérant fabrique des portes.")]),
    enregistre(elements=[element(url="javascript:alert(1)")]),
    enregistre(elements=[element(texte="L’entreprise a 12 ateliers.")]),
    enregistre(elements=[element(extrait="court")]),
])
def test_relire_refuse(faux):
    assert web.relire(faux, dossier(), JOUR) is None


def test_construction_joint_les_recherches(tmp_path, capsys):
    (tmp_path / f"{NUMERO}.json").write_text(json.dumps(enregistre()), encoding="utf-8")
    (tmp_path / "0999000101.json").write_text("pas du json", encoding="utf-8")
    deja = fictif()
    fiches = {"0999.000.129": societe(), "0999.000.101": societe(bce="0999.000.101"), "0999.000.200": deepcopy(deja)}
    build_reprises._joindre_recherches(fiches, tmp_path, JOUR)
    assert fiches["0999.000.129"]["web"]["statut"] == "ok"
    assert fiches["0999.000.101"]["web"] == {"statut": "en_attente"}
    assert fiches["0999.000.200"] == deja
    assert "1 recherche(s) web inutilisable(s)" in capsys.readouterr().err


# --- Publication ------------------------------------------------------------------

def git(*commande, dans):
    return subprocess.run(["git", *commande], cwd=dans, check=True, capture_output=True, text=True).stdout.strip()


def test_publier_un_commit_unique(poste, monkeypatch, capsys):
    distant, local = poste / "distant.git", poste / "local"
    git("init", "-q", "--bare", str(distant), dans=poste)
    git("init", "-q", str(local), dans=poste)
    git("remote", "add", "origin", str(distant), dans=local)
    monkeypatch.chdir(local)
    (poste / "r").mkdir()
    fichier = poste / "r" / f"{NUMERO}.json"
    fichier.write_text(json.dumps(enregistre()), encoding="utf-8")
    (poste / "r" / "0999000228.json").write_text(json.dumps(enregistre()), encoding="utf-8")
    assert lancer(poste, "publier") == 0
    assert lancer(poste, "publier") == 0
    assert "déjà à jour" in capsys.readouterr().out
    fichier.write_text(json.dumps(enregistre(consulte="2026-12-27")), encoding="utf-8")
    assert lancer(poste, "publier") == 0
    assert git("rev-list", "--count", "recherches-reprises", dans=distant) == "1"
    assert git("ls-tree", "--name-only", "recherches-reprises", dans=distant) == f"{NUMERO}.json"
    assert "2026-12-27" in git("show", f"recherches-reprises:{NUMERO}.json", dans=distant)
    assert git("status", "--porcelain", dans=local) == ""


def test_format_des_verdicts_sans_reponse_suggeree():
    assert all(f'"{question}": …' in tache.FORMAT_VERDICTS for question in tache.web.QUESTIONS)
    assert '": true' not in tache.FORMAT_VERDICTS and '": false' not in tache.FORMAT_VERDICTS


def test_acces_verifie_sans_rien_envoyer(poste, monkeypatch, capsys):
    distant, local = poste / "distant.git", poste / "local"
    git("init", "-q", "--bare", str(distant), dans=poste)
    git("init", "-q", str(local), dans=poste)
    git("-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-q", "--allow-empty", "-m", "a", dans=local)
    monkeypatch.chdir(local)
    assert lancer(poste, "acces", "--depot", str(distant)) == 0
    assert git("for-each-ref", dans=distant) == ""
    assert lancer(poste, "acces", "--depot", str(poste / "absent.git")) == 1
    assert "git push a échoué" in capsys.readouterr().err


def test_resultat_d_anciennes_regles_a_refaire(poste, capsys):
    (poste / "r").mkdir()
    fichier = poste / "r" / f"{NUMERO}.json"
    absent = {"statut": "absent", "consulte": "2026-12-28"}
    fichier.write_text(json.dumps(absent), encoding="utf-8")
    assert a_faire(poste, capsys) == ["0999.000.129"]
    fichier.write_text(json.dumps({**absent, "regles": web.REGLES}), encoding="utf-8")
    assert a_faire(poste, capsys) == []
