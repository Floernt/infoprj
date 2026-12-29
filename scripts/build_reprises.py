# -*- coding: utf-8 -*-
"""Génère les pages « Entreprises à reprendre » à partir des dossiers JSON.

Workflow:
    python scripts/build_reprises.py [--donnees DOSSIER] [--recherches DOSSIER] [--today AAAA-MM-JJ] [--check]
    python scripts/build_reprises.py --vider [--check]

Écrit une fiche par société dans ``docs/reprises/`` (ignorée par Git), la liste
entre les marqueurs de ``docs/reprises/README.md`` et l'encart de la page
« Racheter une entreprise », ainsi que ``docs/reprises/alerte.json`` (dossiers en cours, pour le
relais d'alerte). Les fiches des dossiers disparus sont supprimées.
« --recherches » (défaut : data/recherches) reçoit les résultats de la recherche web du
samedi ; absent, les fiches paraissent sans eux.
« --vider » défait tout cela après un aperçu local, avant tout commit : fiches et alerte.json
supprimés, blocs entre marqueurs remis à leur état versionné.

Codes de retour : 0 si tout est à jour ; 1 avec ``--check`` si une page est à
régénérer ; 2 sans rien modifier si les données ou les marqueurs manquent.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.reprises import pages, web  # noqa: E402
from scripts.reprises.dossiers import ETAT, a_retirer, charger, lies, publiable  # noqa: E402

DEBUT, FIN = "<!-- reprises:auto:start -->", "<!-- reprises:auto:end -->"
LISTE = "docs/reprises/README.md"
RACHETER = "docs/comprendre/racheter-une-entreprise-en-difficulte.md"
ALERTE = "docs/reprises/alerte.json"


def _lire(chemin: Path) -> str:
    return chemin.read_bytes().decode("utf-8")


def _entre_marqueurs(chemin: Path, contenu: str) -> str:
    """Texte du fichier avec ce contenu entre les marqueurs ; fins de ligne conservées."""
    texte = _lire(chemin)
    if texte.count(DEBUT) != 1 or texte.count(FIN) != 1 or texte.index(DEBUT) > texte.index(FIN):
        raise ValueError(f"marqueurs « reprises:auto » absents ou en double dans {chemin.name}")
    bloc = f"{DEBUT}\n{contenu}\n{FIN}" if contenu else f"{DEBUT}\n{FIN}"
    if "\r\n" in texte:
        bloc = bloc.replace("\n", "\r\n")
    return texte[:texte.index(DEBUT)] + bloc + texte[texte.index(FIN) + len(FIN):]


def _verifier_dates(d: dict) -> None:
    """Dates en AAAA-MM-JJ seulement : Python lit aussi « 20261201 », pas le navigateur."""
    comptes, web, registre = (d.get(c) or {} for c in ("comptes", "web", "registre"))
    dates = [a[c] for a in d["avis"] for c in ("publie", "jugement", "echeance")]
    dates += [a.get("vise") for a in d["avis"]]
    dates += [comptes.get("consulte"), web.get("consulte"), *(e["fin"] for e in comptes.get("exercices") or [])]
    dates += [registre.get(c) for c in ("consulte", "situation", "creation")]
    if any(x is not None and date.fromisoformat(x).isoformat() != x for x in dates):
        raise ValueError("date non canonique")


def _retenus(dossiers: dict[str, dict], jour: date) -> dict[str, dict]:
    """Dossiers à publier. Un dossier mal formé est écarté : il ne bloque pas les autres."""
    retenus, erreurs = {}, 0
    for bce, d in dossiers.items():
        try:
            _verifier_dates(d)
            if publiable(d) and not a_retirer(d, jour):
                pages.fiche(d, jour, None)
                pages.ligne(d, jour)
                retenus[bce] = d
        except (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError) as erreur:
            erreurs += 1
            numero = re.sub(r"\D", "", str(bce))
            print(f"Dossier mal formé, ignoré : {numero} ({type(erreur).__name__})", file=sys.stderr)
    if erreurs and not retenus:
        raise ValueError("aucun dossier publiable, dont certains mal formés")
    return retenus


def _joindre_recherches(dossiers: dict[str, dict], recherches: Path, jour: date) -> None:
    """Complète d["web"] là où la mise à jour des dossiers n'a rien trouvé elle-même."""
    ignores = 0
    for bce, d in dossiers.items():
        chemin = recherches / f"{re.sub(r'[^0-9]', '', str(bce))}.json"
        if not chemin.is_file() or (d.get("web") or {}).get("statut") == "ok":
            continue
        try:
            trouve = web.relire(json.loads(chemin.read_text(encoding="utf-8")), d, jour)
        except (OSError, ValueError):
            trouve = None
        if trouve:
            d["web"] = trouve
        else:
            ignores += 1
    if ignores:
        print(f"{ignores} recherche(s) web inutilisable(s), ignorée(s).", file=sys.stderr)


def _lu_jusqu_au(donnees: Path) -> str | None:
    """Dernier jour lu au Moniteur : une exécution sans lecture ne rafraîchit rien."""
    try:
        valeur = json.loads((donnees / ETAT).read_text(encoding="utf-8"))["dernier_jour_lu"]
        return date.fromisoformat(valeur[:10]).isoformat()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _pages(racine: Path, dossiers: dict[str, dict], jour: date, lu: str | None) -> dict[Path, str]:
    situes = {bce: d for bce, d in dossiers.items()
              if all(isinstance((d.get("adresse") or {}).get(c), str) for c in ("cp", "rue"))}
    voisins = lies(situes)
    tous = list(dossiers.values())
    contenu = {
        racine / LISTE: _entre_marqueurs(racine / LISTE, pages.liste(tous, jour, lu)),
        racine / RACHETER: _entre_marqueurs(racine / RACHETER, pages.encart(tous, jour, lu)),
        racine / ALERTE: pages.alerte(tous, jour, lu),
    }
    for bce, d in dossiers.items():
        contenu[racine / "docs" / pages.adresse_fiche(d)] = pages.fiche(
            d, jour, lu, [dossiers[v] for v in voisins.get(bce, [])])
    return contenu


def _pages_vides(racine: Path) -> dict[Path, str]:
    return {racine / LISTE: _entre_marqueurs(racine / LISTE, pages.liste([], date.today(), None)),
            racine / RACHETER: _entre_marqueurs(racine / RACHETER, "")}


def main(argv: list[str] | None = None, repo_root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description="Génère les pages « Entreprises à reprendre ».")
    parser.add_argument("--donnees", type=Path, metavar="DOSSIER", help="Dossiers JSON (défaut : data/reprises).")
    parser.add_argument("--recherches", type=Path, metavar="DOSSIER",
                        help="Résultats de la recherche web (défaut : data/recherches).")
    parser.add_argument("--today", type=date.fromisoformat, metavar="AAAA-MM-JJ",
                        help="Date de référence (défaut : aujourd'hui).")
    parser.add_argument("--check", action="store_true", help="Ne rien écrire ; exit 1 si une page est à régénérer.")
    parser.add_argument("--vider", action="store_true",
                        help="Retirer les pages produites (à faire avant tout commit qui suit un aperçu local).")
    args = parser.parse_args(argv)

    racine = repo_root or Path.cwd()
    donnees = args.donnees or racine / "data" / "reprises"
    jour = args.today or date.today()
    dossiers = charger(donnees) if donnees.is_dir() and not args.vider else {}
    if not dossiers and not args.vider:
        print(f"Aucun dossier lisible dans {donnees} : rien n'est modifié.", file=sys.stderr)
        return 2
    try:
        _joindre_recherches(dossiers, args.recherches or racine / "data" / "recherches", jour)
        retenus = _retenus(dossiers, jour)
        contenu = _pages_vides(racine) if args.vider else _pages(racine, retenus, jour, _lu_jusqu_au(donnees))
    except (OSError, ValueError) as erreur:
        print(f"Rien n'est modifié : {erreur}", file=sys.stderr)
        return 2

    a_ecrire = {p: t for p, t in contenu.items() if not p.exists() or _lire(p) != t}
    produites = [*(racine / "docs" / "reprises").glob("*.md"), racine / ALERTE]
    perimees = [p for p in produites if p not in contenu and p.exists()]
    if args.check:
        print(f"{len(a_ecrire)} page(s) à régénérer, {len(perimees)} à supprimer.")
        return 1 if a_ecrire or perimees else 0
    for chemin, texte in a_ecrire.items():
        chemin.write_bytes(texte.encode("utf-8"))
    for chemin in perimees:
        chemin.unlink()
    print(f"{len(retenus)} fiche(s) ; {len(a_ecrire)} page(s) écrite(s), {len(perimees)} supprimée(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
