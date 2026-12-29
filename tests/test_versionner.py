# -*- coding: utf-8 -*-
from scripts.versionner import main, versionner

PAGE = ('<link href="{p}stylesheets/extra.css"><script src="{p}javascripts/a.js"></script>'
        '<link href="{p}assets/stylesheets/main.123.css"><script src="https://x.be/javascripts/a.js"></script>'
        '<script src="{p}javascripts/absent.js"></script>')


def site(tmp_path, css="a{}"):
    for nom, texte in {"stylesheets/extra.css": css, "javascripts/a.js": "1", "index.html": PAGE.format(p=""),
                       "x/index.html": PAGE.format(p="../"), "404.html": PAGE.format(p="/")}.items():
        (tmp_path / nom).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / nom).write_text(texte, encoding="utf-8")
    return tmp_path


def test_version_suit_le_contenu(tmp_path):
    s = site(tmp_path)
    assert versionner(s) == (3, 2)
    page = (s / "x/index.html").read_text(encoding="utf-8")
    assert page.count("?v=") == 2 and '"../stylesheets/extra.css?v=' in page and '"../javascripts/a.js?v=' in page
    assert versionner(s) == (0, 0)  # déjà fait
    avant = (s / "404.html").read_text(encoding="utf-8")
    versionner(site(tmp_path, "b{}"))
    apres = (s / "404.html").read_text(encoding="utf-8")
    assert avant != apres and avant.split("javascripts")[1] == apres.split("javascripts")[1]


def test_rien_a_numeroter_est_une_erreur(tmp_path):
    assert main(["--site", str(tmp_path)]) == 1
