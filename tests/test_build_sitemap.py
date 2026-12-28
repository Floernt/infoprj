"""Tests du générateur de sitemap statique."""
from __future__ import annotations

from pathlib import Path

from scripts.build_sitemap import page_url, render_sitemap, main


def _site(tmp_path: Path) -> Path:
    (tmp_path / "zensical.toml").write_text(
        '[project]\nsite_url = "https://example.be/"\n', encoding="utf-8"
    )
    (tmp_path / "overrides").mkdir()
    pages = {
        "README.md": "---\nupdated: '2026-10-01'\n---\n# Accueil\n",
        "delais.md": "# Délais\n",
        "faillis/README.md": "---\nupdated: '2026-09-02'\n---\n# Faillis\n",
        "faillis/effacement.md": "---\nupdated: '2026-10-28'\n---\n# Effacement\n",
    }
    for rel, content in pages.items():
        path = tmp_path / "docs" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return tmp_path


def test_page_url_maps_readme_to_directory() -> None:
    base = "https://example.be/"
    assert page_url(base, "README.md") == "https://example.be/"
    assert page_url(base, "faillis/README.md") == "https://example.be/faillis/"
    assert page_url(base, "faillis/effacement.md") == "https://example.be/faillis/effacement/"
    assert page_url(base, "delais.md") == "https://example.be/delais/"


def test_render_lists_every_page_with_lastmod_when_known(tmp_path: Path) -> None:
    site = _site(tmp_path)
    xml = render_sitemap(site)
    assert xml.count("<url>") == 4
    assert "<loc>https://example.be/faillis/effacement/</loc>\n    <lastmod>2026-10-28</lastmod>" in xml
    assert "<loc>https://example.be/delais/</loc>\n  </url>" in xml  # pas de date connue


def test_main_writes_then_check_passes(tmp_path: Path, capsys) -> None:
    site = _site(tmp_path)
    assert main(["--check"], repo_root=site) == 1
    assert main([], repo_root=site) == 0
    assert (site / "overrides" / "sitemap.xml").read_text(encoding="utf-8").startswith("{#-")
    assert main(["--check"], repo_root=site) == 0


def test_scheduled_notes_are_left_out_until_their_date(tmp_path: Path) -> None:
    site = _site(tmp_path)
    note = site / "docs" / "actualites" / "2026-12-03-programmee.md"
    note.parent.mkdir(parents=True)
    note.write_text("---\ndate: '2026-12-03'\n---\n# Note\n", encoding="utf-8")
    assert "programmee" not in render_sitemap(site, "2026-11-01")
    assert "https://example.be/actualites/2026-12-03-programmee/" in render_sitemap(site, "2026-12-03")


def test_scheduled_guides_are_left_out_until_their_date(tmp_path: Path) -> None:
    site = _site(tmp_path)
    guide = site / "docs" / "guides" / "programme.md"
    guide.parent.mkdir(parents=True)
    guide.write_text("---\ndate: '2027-01-05'\n---\n# Guide\n", encoding="utf-8")
    assert "programme" not in render_sitemap(site, "2026-11-12")
    assert "https://example.be/guides/programme/" in render_sitemap(site, "2027-01-05")


def test_render_skips_draft_pages(tmp_path: Path) -> None:
    site = _site(tmp_path)
    (site / "docs" / "brouillon.md").write_text(
        "---\ndraft: true\n---\n# Brouillon\n", encoding="utf-8"
    )
    assert "brouillon" not in render_sitemap(site)


def test_render_skips_noindex_pages(tmp_path: Path) -> None:
    site = _site(tmp_path)
    fiche = site / "docs" / "reprises" / "close.md"
    fiche.parent.mkdir(parents=True)
    fiche.write_text("---\nrobots: noindex\n---\n# Close\n", encoding="utf-8")
    assert "reprises/close" not in render_sitemap(site, reprises=True)
    fiche.write_text("---\ntitle: Ouverte\n---\n# Ouverte\n", encoding="utf-8")
    assert "reprises/close" in render_sitemap(site, reprises=True)


def test_company_pages_only_on_demand(tmp_path: Path) -> None:
    """Un aperçu local ne doit pas faire entrer des noms de sociétés dans le sitemap commité."""
    site = _site(tmp_path)
    reprises = site / "docs" / "reprises"
    reprises.mkdir(parents=True)
    (reprises / "README.md").write_text("# Liste\n", encoding="utf-8")
    (reprises / "exemple-0999000101.md").write_text("# Exemple\n", encoding="utf-8")
    sitemap = site / "overrides" / "sitemap.xml"
    assert main([], repo_root=site) == 0
    assert "https://example.be/reprises/</loc>" in sitemap.read_text(encoding="utf-8")
    assert "exemple" not in sitemap.read_text(encoding="utf-8")
    assert main(["--reprises"], repo_root=site) == 0
    assert "https://example.be/reprises/exemple-0999000101/" in sitemap.read_text(encoding="utf-8")
