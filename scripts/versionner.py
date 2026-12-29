# -*- coding: utf-8 -*-
"""Ajoute aux feuilles de style et aux scripts du site construit une version tirée de leur contenu.

Workflow : zensical build, puis python scripts/versionner.py [--site site]

« stylesheets/extra.css » devient « stylesheets/extra.css?v=1a2b3c4d » : le navigateur ne reprend
son ancienne copie que si le fichier n'a pas changé.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

LIEN = re.compile(r'((?:href|src)=")([^"?#:]*?)((?:stylesheets|javascripts)/[^"?#]+\.(?:css|js))(")')


def versionner(site: Path) -> tuple[int, int]:
    """Nombre de pages modifiées et de fichiers numérotés."""
    versions: dict[str, str] = {}
    pages = 0

    def remplacer(m: re.Match) -> str:
        fichier = m[3]
        if fichier not in versions:
            chemin = site / fichier
            versions[fichier] = hashlib.sha256(chemin.read_bytes()).hexdigest()[:8] if chemin.is_file() else ""
        version = versions[fichier]
        return f"{m[1]}{m[2]}{fichier}?v={version}{m[4]}" if version else m[0]

    for page in site.rglob("*.html"):
        avant = page.read_bytes().decode("utf-8")
        apres = LIEN.sub(remplacer, avant)
        if apres != avant:
            page.write_bytes(apres.encode("utf-8"))
            pages += 1
    return pages, sum(map(bool, versions.values()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Numérote les styles et les scripts du site construit.")
    parser.add_argument("--site", type=Path, default=Path("site"))
    pages, fichiers = versionner(parser.parse_args(argv).site)
    if not fichiers:
        print("Aucun style ni script reconnu dans les pages.", file=sys.stderr)
        return 1
    print(f"{fichiers} fichier(s) numéroté(s) dans {pages} page(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
