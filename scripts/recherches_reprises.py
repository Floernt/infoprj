# -*- coding: utf-8 -*-
"""Outils de la tâche cloud du samedi : recherche web sur les entreprises à reprendre.

Workflow:
    python scripts/recherches_reprises.py acces
    python scripts/recherches_reprises.py a-faire [--max 20]
    python scripts/recherches_reprises.py ouvrir ADRESSE
    python scripts/recherches_reprises.py controler NUMERO
    python scripts/recherches_reprises.py enregistrer NUMERO
    python scripts/recherches_reprises.py publier

La tâche cherche et rédige ; ce script ouvre les pages, applique les règles fixes de
``scripts/reprises/web.py`` et écrit les résultats. Pour chaque société :

1. « ouvrir » affiche le texte d'une page : seul ce texte peut être cité ;
2. la tâche écrit ``<travail>/<numéro>.proposition.json`` ({"resume", "secteur", "elements"}) ;
3. « controler » écarte ce qui ne respecte pas les règles et affiche la consigne de la
   contre-vérification, à confier à un agent neuf ;
4. ses réponses vont dans ``<travail>/<numéro>.verdicts.json`` ({"verdicts": [...]}) ;
5. « enregistrer » ne garde que les phrases confirmées.

« acces », à lancer d'abord, vérifie sans rien envoyer que « publier » en aura le droit.
« publier » remplace la branche « recherches-reprises » par un commit unique, sans historique.
``build_reprises.py`` y applique à nouveau les règles avant de publier le site.

Codes de sortie : 0 fait ; 1 refus ou échec, expliqué sur la sortie d'erreur.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

if __package__ in (None, ""):  # lancé par « python scripts/recherches_reprises.py »
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.reprises import dossiers, web

# Générique à dessein : ni nom, ni adresse, ni site.
AGENT = "Mozilla/5.0 (compatible; lecture-pages/1.0)"
POIDS_MAX = 4_000_000
AFFICHAGE_MAX = 40_000
CLOS = ("terminee", "vente_autorisee")
BRANCHE = "recherches-reprises"
AUTEUR = ("-c", "user.name=reprises", "-c", "user.email=reprises@users.noreply.github.com")
MUETS = {"script", "style", "noscript", "template", "svg", "head"}
EN_LIGNE = {"a", "abbr", "b", "bdi", "bdo", "cite", "code", "em", "font", "i", "mark", "q", "s", "small", "span",
            "strong", "sub", "sup", "time", "u", "wbr"}


# Sans valeur d’exemple : un verdict tout fait orienterait la réponse.
FORMAT_VERDICTS = ("Un objet par phrase. Réponds seulement par ce JSON, où chaque … devient true ou false :\n"
                   '{"verdicts": [{"numero": 1, ' + ", ".join(f'"{q}": …' for q in web.QUESTIONS) + "}]}")


class Refus(Exception):
    """Demande impossible ; le message est destiné à la tâche."""


# --- Pages --------------------------------------------------------------------

class _Texte(HTMLParser):
    """Texte visible ; tout élément qui n'est pas en ligne termine la ligne."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.morceaux: list[str] = []
        self.muet: str | None = None

    def handle_starttag(self, tag, attrs):
        if self.muet:
            return
        if tag in MUETS:
            self.muet = tag
        if tag not in EN_LIGNE:
            self.morceaux.append("\n")

    def handle_startendtag(self, tag, attrs):
        if not self.muet and tag not in EN_LIGNE:
            self.morceaux.append("\n")

    def handle_endtag(self, tag):
        # Un « head » jamais fermé ne doit pas rendre toute la page muette : « body » le clôt.
        if tag == self.muet:
            self.muet = None
        if not self.muet and tag not in EN_LIGNE:
            self.morceaux.append("\n")

    def handle_data(self, data):
        if not self.muet:
            self.morceaux.append(re.sub(r"\s+", " ", data))


def texte_de(source: str) -> str:
    source = re.sub(r"(?is)<head\b.*?(?=<body\b)", "", source, count=1)
    lecteur = _Texte()
    lecteur.feed(source)
    lecteur.close()
    lignes = (" ".join(ligne.split()) for ligne in "".join(lecteur.morceaux).split("\n"))
    return "\n".join(ligne for ligne in lignes if ligne)


def telecharger(url: str) -> tuple[str, str, bytes, str | None]:
    """Adresse d'arrivée, type, contenu et jeu de caractères."""
    requete = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "text/html, text/plain"})
    with urllib.request.urlopen(requete, timeout=60) as reponse:
        contenu = reponse.read(POIDS_MAX + 1)
        return reponse.geturl(), reponse.headers.get_content_type(), contenu, reponse.headers.get_content_charset()


def _decoder(contenu: bytes, jeu: str | None) -> str:
    if not jeu and (m := re.search(rb'charset=["\']?([\w-]+)', contenu[:2048])):
        jeu = m[1].decode("ascii")
    try:
        return contenu.decode(jeu or "utf-8", errors="replace")
    except LookupError:
        return contenu.decode("utf-8", errors="replace")


def ouvrir(url: str, travail: Path) -> str:
    """Garde le texte de la page et le rend, précédé de l'adresse à citer."""
    if not web._cle(url):
        raise Refus("Adresse refusée : ni http(s), ou site exclu.")
    try:
        arrivee, type_, contenu, jeu = telecharger(url)
    except urllib.error.HTTPError as erreur:
        raise Refus(f"Page non lue : erreur HTTP {erreur.code}. Ne pas contourner, passer à une autre source.") from None
    except (OSError, ValueError, http.client.HTTPException) as erreur:
        raise Refus(f"Page non lue : {type(erreur).__name__}. Ne pas contourner, passer à une autre source.") from None
    if not web._cle(arrivee):
        raise Refus("Page refusée : elle renvoie vers un site exclu.")
    if type_ not in ("text/html", "application/xhtml+xml", "text/plain") or len(contenu) > POIDS_MAX:
        raise Refus(f"Page refusée : type {type_} ou poids non admis.")
    source = _decoder(contenu, jeu)
    texte = source if type_ == "text/plain" else texte_de(source)
    if not texte.strip():
        raise Refus("Page sans texte lisible.")
    pages = travail / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    nom = hashlib.sha256(arrivee.encode("utf-8")).hexdigest()[:24]
    _ecrire(pages / f"{nom}.json", {"url": arrivee, "texte": texte})
    suite = "\n[suite non affichée]" if len(texte) > AFFICHAGE_MAX else ""
    return f"Adresse à citer : {arrivee}\n\n{texte[:AFFICHAGE_MAX]}{suite}"


# --- Fichiers -----------------------------------------------------------------

def _ecrire(chemin: Path, contenu: object) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(contenu, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8", newline="\n")


def _lire(chemin: Path) -> object:
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Refus(f"{chemin.name} manque dans {chemin.parent}.") from None
    except (OSError, ValueError):
        raise Refus(f"{chemin.name} n'est pas un JSON lisible.") from None


def _charger(donnees: Path) -> dict[str, dict]:
    if not (donnees / dossiers.ETAT).is_file():
        raise Refus(f"Pas de données dans {donnees} : la branche donnees-reprises est-elle lue ?")
    return dossiers.charger(donnees)


def _dossier(args: argparse.Namespace) -> tuple[str, dict]:
    numero = re.sub(r"\D", "", args.numero)
    for bce, d in _charger(args.donnees).items():
        if bce.replace(".", "") == numero:
            return numero, d
    raise Refus("Ce numéro n'est pas celui d'un dossier.")


# --- Étapes -------------------------------------------------------------------

def a_faire(args: argparse.Namespace) -> str:
    """Sociétés à chercher, dossiers en cours d'abord. Retire les résultats des dossiers disparus."""
    fiches = _charger(args.donnees)
    suivis = {bce.replace(".", "") for bce in fiches}
    for chemin in args.recherches.glob("*.json"):
        if chemin.stem not in suivis:
            chemin.unlink()
    choix = []
    for bce, d in fiches.items():
        etat = dossiers.statut(d, args.today).etat
        chemin = args.recherches / f"{bce.replace('.', '')}.json"
        if (not d.get("nom") or etat in CLOS or not dossiers.publiable(d)
                or (d.get("web") or {}).get("statut") != "en_attente"):
            continue
        if chemin.is_file():
            try:
                if web.relire(json.loads(chemin.read_text(encoding="utf-8")), d, args.today):
                    continue
            except (OSError, ValueError):
                pass
        choix.append((etat != "en_cours", bce, d))
    choix.sort(key=lambda c: c[:2])
    liste = [{"numero": bce, "nom": d["nom"], "forme": d.get("forme"), "activite": d.get("activite"),
              "rue": d["adresse"].get("rue"), "cp": d["adresse"].get("cp"), "commune": d["adresse"].get("commune")}
             for _, bce, d in choix[:max(args.max, 0)]]
    return json.dumps({"a_faire": liste, "restent_ensuite": len(choix) - len(liste)}, ensure_ascii=False, indent=1)


def controler(args: argparse.Namespace) -> str:
    numero, d = _dossier(args)
    proposition = _lire(args.travail / f"{numero}.proposition.json")
    if not isinstance(proposition, dict):
        raise Refus("La proposition doit être un objet JSON.")
    pages = [_lire(p) for p in sorted((args.travail / "pages").glob("*.json"))]
    garde = web.controler(proposition, {p["url"]: p["texte"] for p in pages}, d)
    _ecrire(args.travail / f"{numero}.garde.json", garde)
    elements = proposition.get("elements")
    proposees = bool(proposition.get("resume")) + (len(elements) if isinstance(elements, list) else 0)
    gardees = len(web.phrases(garde))
    tete = f"{gardees} phrase(s) gardée(s) sur {proposees}."
    if not gardees:
        return f"{tete} Pas de contre-vérification : lancer « enregistrer »."
    return f"{tete} Consigne de la contre-vérification :\n\n{web.consigne_verification(garde, d)}\n\n{FORMAT_VERDICTS}"


def enregistrer(args: argparse.Namespace) -> str:
    numero, d = _dossier(args)
    garde = _lire(args.travail / f"{numero}.garde.json")
    if web.phrases(garde):
        reponse = _lire(args.travail / f"{numero}.verdicts.json")
        verdicts = reponse.get("verdicts") if isinstance(reponse, dict) else None
        if not isinstance(verdicts, list):
            raise Refus('Verdicts attendus sous la forme {"verdicts": [...]}.')
        garde = web.confirmer(garde, verdicts)
    if not web.phrases(garde):
        garde["secteur"] = None
    resultat = web.resultat(garde, args.today)
    if not web.relire(resultat, d, args.today):
        raise Refus("Résultat inutilisable : rien n'est enregistré.")
    _ecrire(args.recherches / f"{numero}.json", resultat)
    return f"Enregistré : {resultat['statut']}, {len(web.phrases(garde))} phrase(s)."


def _git(*commande: str, env: dict | None = None) -> str:
    fait = subprocess.run(["git", *commande], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})})
    if fait.returncode:
        raise Refus(f"git {commande[0]} a échoué : {fait.stderr.strip()[-600:]}")
    return fait.stdout.strip()


def acces(args: argparse.Namespace) -> str:
    """Envoi à blanc : GitHub y répond comme à un vrai envoi, mais rien n'est écrit."""
    _git("push", "-q", "--dry-run", "--force", args.depot, f"HEAD:refs/heads/{BRANCHE}")
    return "Accès en écriture : oui."


def publier(args: argparse.Namespace) -> str:
    """Un commit sans parent, avec les seuls résultats valables, sans toucher à la copie de travail."""
    fiches = _charger(args.donnees)
    valables = []
    for bce, d in sorted(fiches.items()):
        chemin = args.recherches / f"{bce.replace('.', '')}.json"
        if chemin.is_file() and web.relire(_lire(chemin), d, args.today):
            valables.append(chemin)
    if not valables:
        return "Aucun résultat à publier."
    depot = Path(_git("rev-parse", "--absolute-git-dir"))
    with tempfile.TemporaryDirectory() as dossier:
        index = {"GIT_INDEX_FILE": str(Path(dossier) / "index"), "GIT_DIR": str(depot)}
        for chemin in valables:
            objet = _git("hash-object", "-w", "--no-filters", str(chemin.resolve()), env=index)
            _git("update-index", "--add", "--cacheinfo", f"100644,{objet},{chemin.name}", env=index)
        arbre = _git("write-tree", env=index)
    commit = _git(*AUTEUR, "commit-tree", arbre, "-m", "Recherches web des reprises : mise à jour hebdomadaire")
    distante = _git("ls-remote", "--heads", args.depot, f"refs/heads/{BRANCHE}").split()
    if distante and _git("rev-parse", f"{commit}^{{tree}}") == _arbre_distant(args.depot):
        return "Rien de neuf : la branche est déjà à jour."
    attendu = distante[0] if distante else ""
    _git("push", "-q", f"--force-with-lease=refs/heads/{BRANCHE}:{attendu}", args.depot,
         f"{commit}:refs/heads/{BRANCHE}")
    return f"Publié : {len(valables)} résultat(s) dans la branche {BRANCHE}."


def _arbre_distant(depot: str) -> str:
    _git("fetch", "-q", "--depth=1", depot, f"refs/heads/{BRANCHE}")
    return _git("rev-parse", "FETCH_HEAD^{tree}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Recherche web sur les entreprises à reprendre.")
    parser.add_argument("--donnees", type=Path, default=Path("data/reprises"), help="Dossiers JSON.")
    parser.add_argument("--recherches", type=Path, default=Path("data/recherches"), help="Résultats.")
    parser.add_argument("--travail", type=Path, default=Path("data/travail-recherches"), help="Fichiers de travail.")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(), help="Date de référence.")
    etapes = parser.add_subparsers(dest="etape", required=True)
    etapes.add_parser("acces").add_argument("--depot", default="origin")
    etapes.add_parser("a-faire").add_argument("--max", type=int, default=20)
    etapes.add_parser("ouvrir").add_argument("adresse")
    etapes.add_parser("controler").add_argument("numero")
    etapes.add_parser("enregistrer").add_argument("numero")
    etapes.add_parser("publier").add_argument("--depot", default="origin")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    faire = {"acces": acces, "a-faire": a_faire, "ouvrir": lambda a: ouvrir(a.adresse, a.travail), "controler": controler,
             "enregistrer": enregistrer, "publier": publier}[args.etape]
    try:
        print(faire(args))
    except Refus as refus:
        print(refus, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
