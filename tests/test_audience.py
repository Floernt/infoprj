# -*- coding: utf-8 -*-
"""Mesure d'audience : Umami seul, chargé par le bandeau de consentement, et annoncé dans À propos."""
import re
from pathlib import Path

from tests.test_nav import _config

RACINE = Path(__file__).resolve().parent.parent
JS = (RACINE / "docs/javascripts/consentement.js").read_text(encoding="utf-8")
APROPOS = (RACINE / "docs/a-propos.md").read_text(encoding="utf-8")


def test_clicky_a_disparu():
    fichiers = [RACINE / "zensical.toml", *(RACINE / "overrides").rglob("*.html"), *(RACINE / "docs").rglob("*.md"),
                *(RACINE / "docs/javascripts").glob("*.js")]
    assert not [f.name for f in fichiers if "clicky" in f.read_text(encoding="utf-8").lower()]


def test_umami_n_est_charge_que_par_le_bandeau():
    scripts = _config()["project"]["extra_javascript"]
    assert "javascripts/consentement.js" in scripts
    assert not [s for s in scripts if "umami" in s]
    assert (RACINE / "docs/javascripts/umami.js").is_file()
    assert 'choix === "oui") charger()' in JS and len(re.findall(r"(?<!function )charger\(\)", JS)) == 3


def test_la_page_a_propos_decrit_les_reglages():
    section = APROPOS.split("{ #statistiques }")[1].split("\n---\n")[0]
    assert re.search(r'hostUrl = "https://([^"]+)"', JS)[1] in section
    assert "var CLE" in JS and "MOIS = 6" in JS and "**six mois**" in section
    assert "data-ifa-audience" in section
    assert "data-ifa-audience" in (RACINE / "overrides/partials/footer.html").read_text(encoding="utf-8")


def test_seuls_les_parametres_de_campagne_sont_envoyes():
    assert 'beforeSend = "ifaAudience"' in JS and 'excludeHash = "true"' in JS
    assert "/^utm_(source|medium|campaign|content|term)=/" in JS
    assert "« utm_ »" in APROPOS.split("{ #statistiques }")[1].replace("\u00a0", " ")
