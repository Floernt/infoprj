# -*- coding: utf-8 -*-
"""Met en page les dossiers : une fiche par société, la liste, l'encart de la page Racheter et alerte.json.

Tout ce qui vient des données est étranger au site et publié sans relecture : `h` pour le HTML,
`sobre` pour le front matter, `url_web` pour les liens. Le gabarit n'échappe rien lui-même.
Les durées portent la date du calcul, pour rester vraies sans JavaScript et après un retard ;
docs/javascripts/reprises.js les recalcule dans le navigateur.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from base64 import b64encode
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from urllib.parse import quote, urlsplit

import yaml

from scripts.reprises.bnb import SECTEURS, secteur
from scripts.reprises.dossiers import (
    CREATIONS, PROVINCES, RETRAIT, avis_de_transfert, est_fin, est_nouveau, fins, lien_avis, qui_comptent,
    rapportees, statut,
)

DIVISIONS = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "data" / "nace-divisions.yml").read_text(encoding="utf-8"))
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
        "octobre", "novembre", "décembre")
AVIS = {
    "ouverture": "Ouverture du transfert sous autorité de justice",
    "conversion": "Conversion en transfert sous autorité de justice",
    "prorogation": "Prorogation du sursis",
    "rejet_prorogation": "Prorogation du sursis refusée",
    "vente_autorisee": "Vente autorisée par le tribunal",
    "fin_faillite": "Fin de la procédure : faillite",
    "fin_dissolution": "Fin de la procédure : dissolution",
    "fin_cloture": "Clôture anticipée de la procédure",
    RETRAIT: "Faillite rapportée",
}
# Par type d'avis de fin : cause en deux mots, phrase de la fiche. Un type absent d'ici reçoit FIN_NEUTRE.
CAUSES = {
    "fin_faillite": ("faillite", "La procédure a pris fin : l'entreprise a été déclarée en faillite."),
    "fin_dissolution": ("dissolution", "La procédure a pris fin par la dissolution de la société."),
    "fin_cloture": ("clôture anticipée",
                    "La procédure a été clôturée avant son terme. L'avis ne dit pas ce que devient la société."),
}
FIN_NEUTRE = ("jugement", "La procédure a pris fin.")
CLOS = ("vente_autorisee", "terminee")
RANG = {"en_cours": 0, "echeance_depassee": 1, "echeance_inconnue": 2, "vente_autorisee": 3, "terminee": 4}
JOURS_PROCHES = 21
# Adresse publique du site (site_url de zensical.toml), pour les liens lus hors du site.
SITE = "https://infoprj.be/"
# Au-delà, la fiche donne le nombre restant.
ACTIVITES_MAX, ETABLISSEMENTS_MAX = 8, 10
ATTENTE = {"en_attente": "pas encore repris sur ce site", "absent": "non communiqués"}
# Le gabarit (overrides/main.html) coupe le contenu à ces repères.
FIN_BANDEAU, FORMULAIRE = "<!-- reprises:fin-bandeau -->", "<!-- reprises:formulaire -->"
MENTIONS = (
    "Informations tirées de sources publiques, sans garantie d'exhaustivité. Seul le texte publié au "
    "Moniteur belge fait foi. Une fiche ne constitue ni un conseil, ni une offre de vente.")
# Fiches publiques, suivies du numéro d'entreprise en dix chiffres.
FICHE_BCE = "https://kbopub.economie.fgov.be/kbopub/toonondernemingps.html?lang=fr&ondernemingsnummer="
# Liste des comptes déposés ; à revoir quand les chiffres seront repris sur la fiche.
FICHE_BNB = "https://consult.cbso.nbb.be/consult-enterprise/"
VERIFICATIONS = (
    ("Le prix plancher", "Votre offre doit au moins égaler la valeur de réalisation forcée des actifs vendus, "
     "estimée en cas de faillite ou de liquidation (article XX.87, § 1er). Demandez l'estimation retenue."),
    ("Le délai de remise des offres", "Le praticien fixe un délai ultime : passé ce délai, aucune nouvelle offre "
     "n'est prise en considération (article XX.87, § 1er). Après sa requête au tribunal, une offre ne peut plus "
     "être modifiée non plus (article XX.87, § 5)."),
    ("Les contrats à reprendre", "Vous pouvez désigner des contrats en cours, sauf ceux conclus en considération "
     "de la personne, mais vous reprenez alors aussi leurs dettes passées (article XX.87, § 3)."),
    ("Le personnel", "Vous choisissez les travailleurs repris, pour des raisons techniques, économiques ou "
     "organisationnelles et sans différenciation interdite. Le tribunal contrôle la motivation de ce choix "
     "(article XX.86, § 3)."),
    ("Ce qui appartient à l'entreprise", "Bâtiment, machines, véhicules, marque, logiciels : faites distinguer "
     "ce qui est vendu de ce qui est loué ou financé."),
)


# --- Textes venus des données -------------------------------------------------

def _net(valeur: object) -> str:
    """Texte sur une ligne, sans caractère de contrôle ni invisible ; vide pour tout autre type."""
    if not isinstance(valeur, str):
        return ""
    return " ".join("".join(" " if unicodedata.category(c)[0] == "C" else c for c in valeur).split())


def h(valeur: object) -> str:
    """Texte pour le corps ou un attribut HTML.

    Seuls passent lettres, chiffres et ponctuation inerte : ni balise, ni Markdown, ni Jinja.
    """
    return "".join(c if c.isalnum() or c in " .,;'’-/+%€\u00a0" else f"&#{ord(c)};" for c in _net(valeur))


def sobre(valeur: object) -> str:
    """Texte pour le front matter, que le gabarit recopie dans des attributs sans l'échapper."""
    return " ".join(re.sub(r"[<>\"{}\[\]|`\\]", " ", _net(valeur)).split())


def url_web(valeur: object) -> str:
    """Adresse http(s) prête pour un attribut ; vide si elle n'en est pas une."""
    if not isinstance(valeur, str) or re.search(r"[\s\x00-\x1f\x7f]", valeur):
        return ""
    try:
        parties = urlsplit(valeur)
        parties.port  # lève ValueError sur un port illisible
    except ValueError:
        return ""
    if parties.scheme not in ("http", "https") or not parties.hostname:
        return ""
    return quote(valeur, safe=":/?#@!$&+,;=%~-._").replace("&", "&amp;")


# Mots de liaison, en minuscules à l'intérieur d'un nom ou d'une adresse.
LIAISONS = set("de du des le la les et en au aux sur sous lez d l van der den het ter ten".split())
# Débuts de mot prononçables ; un mot court qui en a un autre est un sigle.
ATTAQUE = re.compile(r"[^AEIOUY]?[AEIOUY]|(?:[BCFGKPVW][LR]|[DT]R|[CPST]H|S[CKLMNPTW]|KN|GN|QU|TS|ZW)")


def _mot(mot: str, genre: str, premier: bool) -> str:
    if not mot.isupper() or any(c.isdigit() for c in mot):
        return mot
    if not premier and genre != "personne" and mot.lower() in LIAISONS:
        return mot.lower()
    sans_accents = "".join(c for c in unicodedata.normalize("NFD", mot) if not unicodedata.combining(c))
    voyelle = re.search("[AEIOUY]", sans_accents)
    court = len(mot) <= 3 and mot.lower() not in LIAISONS
    if genre == "societe" and (court or not voyelle or not ATTAQUE.match(sans_accents)):
        return mot
    return mot if genre == "lieu" and not voyelle else mot.capitalize()


def casse(texte: object, genre: str) -> str:
    """Ramène un texte tout en capitales à une casse ordinaire, sans rétablir d'accent.

    `genre` : « societe » (les sigles restent), « lieu » ou « personne ».
    """
    texte = _net(texte)
    if genre != "personne" and not texte.isupper():
        return texte
    if genre == "lieu":
        texte = re.sub(r",(?=\S)", ", ", texte)
    morceaux = re.split(r"([^\W_]+(?:/[^\W_]+)*)", texte)
    for i in range(1, len(morceaux), 2):
        morceaux[i] = _mot(morceaux[i], genre, premier=i == 1)
    return "".join(morceaux)


def nom_complet(d: dict) -> str:
    nom = casse(d.get("nom"), "societe") or f"Société {_net(d['bce'])}"
    return " ".join(filter(None, (nom, _net(d.get("forme")))))


def _chiffres(d: dict) -> str:
    chiffres = re.sub(r"\D", "", d["bce"])
    if len(chiffres) != 10:
        raise ValueError("numéro d'entreprise invalide")
    return chiffres


def adresse_fiche(d: dict) -> str:
    """Chemin de la fiche, relatif à docs/."""
    nom = _net(d.get("nom")).lower().replace("œ", "oe").replace("æ", "ae")
    ascii_ = unicodedata.normalize("NFD", nom).encode("ascii", "ignore").decode()
    slug = "-".join(re.findall(r"[a-z0-9]+", re.sub(r"['’]", " ", ascii_)))[:60].strip("-")
    return f"reprises/{slug or 'societe'}-{_chiffres(d)}.md"


def _dossier_web(d: dict) -> str:
    """Dernier segment de l'adresse publiée."""
    return adresse_fiche(d).removeprefix("reprises/").removesuffix(".md") + "/"


# --- Nombres et dates ---------------------------------------------------------

def date_fr(iso: str) -> str:
    jour = date.fromisoformat(iso)
    return f"{'1er' if jour.day == 1 else jour.day} {MOIS[jour.month - 1]} {jour.year}"


def _arrondi(valeur: float, decimales: int = 0) -> str:
    """« −1 234,5 » : arrondi au plus proche, espaces insécables."""
    exact = Decimal(str(valeur)).quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP)
    return f"{exact + 0:,.{decimales}f}".replace(",", "\u00a0").replace(".", ",").replace("-", "−")


def nombre(valeur: float) -> str:
    """Au plus une décimale, seulement si elle est utile."""
    texte = _arrondi(valeur, 1)
    return texte.removesuffix(",0")


def euros(valeur: float) -> str:
    if abs(valeur) >= 999_500:
        return _arrondi(valeur / 1_000_000, 1) + "\u00a0M€"
    if abs(valeur) >= 1000:
        return _arrondi(valeur / 1000) + "\u00a0k€"
    return _arrondi(valeur) + "\u00a0€"


def milliers(valeur: float) -> str:
    """Milliers d'euros, sans jamais réduire un petit montant à zéro."""
    if valeur == 0 or abs(valeur) >= 1000:
        return _arrondi(valeur / 1000)
    return _arrondi(valeur / 1000, 3).rstrip("0").removesuffix(",")


def _nombre_ou_rien(valeur: object) -> float | None:
    valide = isinstance(valeur, (int, float)) and not isinstance(valeur, bool) and math.isfinite(valeur)
    return valeur if valide else None


# --- Comptes ------------------------------------------------------------------

@dataclass
class Exercice:
    fin: str
    mois: int | None
    bilan: float | None
    fonds_propres: float | None
    ca: float | None
    marge_brute: float | None
    resultat: float | None
    etp: float | None
    nom: str = ""  # « 2025 », ou « 06/2025 » si deux exercices finissent la même année

    @property
    def duree(self) -> str:
        """« exercice de 18 mois », vide pour une année ordinaire ou une durée inconnue."""
        return f"exercice de {self.mois} mois" if self.mois not in (None, 12) else ""


def exercices(d: dict) -> list[Exercice]:
    """Exercices connus, du plus ancien au plus récent."""
    comptes = d.get("comptes") or {}
    if comptes.get("statut") != "ok":
        return []
    champs = ("bilan", "fonds_propres", "ca", "marge_brute", "resultat", "etp")
    lus = [Exercice(date.fromisoformat(e["fin"]).isoformat(),
                    e.get("mois") if type(e.get("mois")) is int else None,
                    **{c: _nombre_ou_rien(e.get(c)) for c in champs})
           for e in comptes.get("exercices") or []]
    lus = sorted((e for e in lus if any(getattr(e, c) is not None for c in champs)), key=lambda e: e.fin)
    annees = [e.fin[:4] for e in lus]
    for e in lus:
        e.nom = e.fin[:4] if annees.count(e.fin[:4]) == 1 else f"{e.fin[5:7]}/{e.fin[:4]}"
    return lus


def _evolution_marge(ex: list[Exercice]) -> tuple[Exercice, Exercice, int | None] | None:
    """Premier et dernier exercices dont la marge est connue, et l'évolution en pour cent.

    None s'ils ne sont pas comparables ; pas de pourcentage si une des marges n'est pas positive.
    """
    connus = [e for e in ex if e.marge_brute is not None]
    if len(connus) < 2:
        return None
    a, b = connus[0], connus[-1]
    if a.mois and b.mois and a.mois != b.mois:
        return None
    if a.marge_brute <= 0 or b.marge_brute <= 0:
        return a, b, None
    ratio = Decimal(str(b.marge_brute)) / Decimal(str(a.marge_brute))
    return a, b, int((100 * (ratio - 1)).quantize(Decimal(1), ROUND_HALF_UP))


def _dix_huit_mois_apres(iso: str) -> date:
    fin = date.fromisoformat(iso)
    mois = fin.month + 17
    annee, mois = fin.year + mois // 12, mois % 12 + 1
    dernier = (date(annee + mois // 12, mois % 12 + 1, 1) - date(annee, mois, 1)).days
    return date(annee, mois, min(fin.day, dernier))


def constats(d: dict, jour: date) -> list[str]:
    """Faits calculés sur les avis et les comptes : ni note, ni avis sur l'opportunité."""
    c = []
    if refus := qui_comptent(d, "rejet_prorogation"):
        c.append(f"La prorogation du sursis a été refusée par un jugement du {date_fr(refus[-1]['jugement'])}.")
    ex = exercices(d)
    if not ex:
        return c
    dernier = ex[-1]
    if fp := dernier.fonds_propres:
        signe = "négatifs" if fp < 0 else "positifs"
        c.append(f"Les fonds propres sont {signe} au {date_fr(dernier.fin)} ({euros(fp)}).")
    if evolution := _evolution_marge(ex):
        a, b, pct = evolution
        if pct is None:
            c.append(f"La marge brute est passée de {euros(a.marge_brute)} en {a.nom} "
                     f"à {euros(b.marge_brute)} en {b.nom}.")
        elif pct == 0:
            c.append(f"La marge brute est restée stable entre {a.nom} et {b.nom}.")
        else:
            c.append(f"La marge brute a {'reculé' if pct < 0 else 'progressé'} de {abs(pct)}\u00a0% "
                     f"entre {a.nom} et {b.nom}.")
    if r := dernier.resultat:
        duree = f" ({dernier.duree})" if dernier.duree else ""
        c.append(f"L'exercice {dernier.nom}{duree} se clôture sur "
                 f"{'une perte' if r < 0 else 'un bénéfice'} de {euros(abs(r))}.")
    if _dix_huit_mois_apres(dernier.fin) < jour:
        c.append(f"Les derniers comptes connus sont clos au {date_fr(dernier.fin)}, il y a plus de "
                 "dix-huit mois : la situation récente n'est pas connue.")
    return c


def manques(d: dict) -> list[str]:
    """Ce que le lecteur chercherait en vain sur la fiche, déduit des champs vides."""
    m, ex = [], exercices(d)
    comptes, web = d.get("comptes") or {}, d.get("web") or {}
    if not ex:
        m.append(f"Les comptes annuels : {ATTENTE.get(comptes.get('statut'), 'non communiqués')}")
    else:
        for champ, libelle in (("ca", "Le chiffre d'affaires"), ("marge_brute", "La marge brute"),
                               ("etp", "Le nombre de travailleurs")):
            if getattr(ex[-1], champ) is None:
                m.append(f"{libelle}, absent des comptes de {ex[-1].nom}")
    if not (_net(d.get("activite")) or _nace(d)):
        m.append("L'activité de l'entreprise, que les avis ne précisent pas")
    if not _web(d)[1] and not _web(d)[0]:
        etat = "recherche en cours" if web.get("statut") == "en_attente" else "non communiquées"
        m.append(f"D'autres informations sur l'activité : {etat}")
    if not _praticiens(d):
        m.append("Le nom du praticien de la liquidation, absent des avis lus")
    if not _siege(d):
        m.append("L'adresse du siège")
    if not (fins(d) or qui_comptent(d, "vente_autorisee")):
        m.append("Le délai fixé par le praticien pour remettre une offre")
    return m


# --- Champs composés ----------------------------------------------------------

def _registre(d: dict) -> dict:
    """Données de la Banque-Carrefour ; vide si elles n'ont pas été lues ou si leur date manque."""
    registre = d.get("registre") or {}
    return registre if registre.get("statut") == "ok" and registre.get("situation") else {}


def _activites(d: dict) -> list[dict]:
    """Activités enregistrées à la Banque-Carrefour, les principales d'abord."""
    return [a for a in _registre(d).get("activites") or []
            if _net(a.get("libelle")) and re.fullmatch(r"\d{4,7}", _net(a.get("code")))]


def _nace(d: dict) -> str:
    """Code NACE de la Banque-Carrefour ; à défaut, celui des comptes."""
    if activites := _activites(d):
        return activites[0]["code"]
    code = (d.get("comptes") or {}).get("nace")
    return code if isinstance(code, str) and re.fullmatch(r"\d{2,5}", code) and secteur(code) else ""


def _division(d: dict) -> str:
    """Division NACE, si son libellé vaut pour ce code : la liste est celle de 2025."""
    if _activites(d) and _registre(d).get("version") != "2025":
        return ""
    division = _nace(d)[:2]
    return division if division in DIVISIONS else ""


def _code_nace(code: str) -> str:
    return "NACE\u00a0" + ".".join(filter(None, (code[:2], code[2:])))


def _secteur(d: dict) -> str:
    """Secteur du code NACE ; à défaut, celui que la recherche web propose, si le résumé vérifié l'appuie."""
    propose = d["web"].get("secteur") if _web(d)[0] else None
    return secteur(_nace(d)) or (propose if propose in SECTEURS else "")


def _praticiens(d: dict) -> list[str]:
    """Praticiens, en HTML ; le nom ouvre un courriel quand l'avis donne l'adresse.

    L'adresse est encodée, contre la collecte : contact.js en fait un lien.
    """
    noms = []
    for p in d.get("praticiens") or []:
        if nom := h(casse(p.get("nom"), "personne")):
            ville = h(casse(p.get("ville"), "lieu"))
            courriel = re.fullmatch(r"([\w.+\-]+)@([a-z0-9.\-]+)", p.get("courriel") or "", re.ASCII)
            if courriel:
                u, domaine = (b64encode(partie.encode()).decode() for partie in courriel.groups())
                objet = h(f"Reprise de {nom_complet(d)} ({d['bce']})")
                nom = (f'<a data-ifa-mail data-u="{u}" data-d="{domaine}" data-objet="{objet}" '
                       f'title="Écrire au praticien">{nom}</a>')
            noms.append(f"{nom}, à {ville}" if ville else nom)
    return noms


def _adresse(d: dict, champ: str) -> str:
    return casse((d.get("adresse") or {}).get(champ), "lieu")


def _siege(d: dict) -> str:
    localite = " ".join(filter(None, (_adresse(d, "cp"), _adresse(d, "commune"))))
    return ", ".join(filter(None, (_adresse(d, "rue"), localite)))


def _activite(d: dict) -> str:
    """Activité selon l'avis ; à défaut, celle de la Banque-Carrefour, puis la division du code NACE."""
    declaree = next((_net(a["libelle"]) for a in _activites(d)), "")
    texte = _net(d.get("activite")) or declaree or DIVISIONS.get(_division(d), "")
    return texte[:1].upper() + texte[1:]


def _web(d: dict) -> tuple[dict | None, list[dict]]:
    """Résumé et éléments publiables : jamais une affirmation sans le lien de sa source et la date de consultation."""
    web = d.get("web") or {}
    if web.get("statut") != "ok" or not web.get("consulte"):
        return None, []
    resume = web.get("resume")
    if not (resume and _net(resume.get("texte")) and url_web(resume.get("url"))):
        resume = None
    return resume, [e for e in web.get("elements") or [] if _net(e.get("texte")) and url_web(e.get("url"))]


def _consulte(bloc: dict | None) -> str:
    return date_fr(bloc["consulte"]) if bloc and bloc.get("consulte") else ""


def _debut(d: dict) -> dict:
    """Avis qui ouvre la procédure ; à défaut, le plus ancien connu."""
    creations = [a for a in d["avis"] if a["type"] in CREATIONS]
    if creations:
        return max(creations, key=lambda a: a["jugement"])
    return min(avis_de_transfert(d) or d["avis"], key=lambda a: a["jugement"])


def publie(d: dict) -> str:
    return min(a["publie"] for a in avis_de_transfert(d) or d["avis"])


# --- Temps restant ------------------------------------------------------------

def _reste(d: dict, jour: date, balise: str = "div") -> str:
    """Temps restant, dans la liste, la fiche et l'encart. reprises.js le tient à jour."""
    s = statut(d, jour)
    jauge, attributs = "", f'data-etat="{s.etat}"'
    if s.etat == "en_cours":
        classe = "ifa-rep-soon" if s.jours <= JOURS_PROCHES else ""
        titre = f"Encore {s.jours} jour{'s' if s.jours > 1 else ''}" if s.jours else "Dernier jour"
        sous = f"au {date_fr(jour.isoformat())}, sursis jusqu'au {date_fr(s.echeance)}"
        total = (date.fromisoformat(s.echeance) - date.fromisoformat(_debut(d)["jugement"])).days
        part = max(4, min(100, round(100 * s.jours / total))) if total > 0 else 100
        jauge = f'<span class="ifa-rep-jauge" aria-hidden="true"><i style="width:{part}%"></i></span>'
    elif s.etat == "echeance_depassee":
        classe, titre = "ifa-rep-late", "Échéance dépassée"
        sous = f"depuis le {date_fr(s.echeance)}, à vérifier"
        jauge = '<span class="ifa-rep-jauge" aria-hidden="true"></span>'
    elif s.etat == "echeance_inconnue":
        classe, titre = "ifa-rep-soon", "Échéance à vérifier"
        sous = "La date publiée au Moniteur est illisible ou incohérente. À demander au praticien."
    elif s.etat == "vente_autorisee":
        classe, titre = "ifa-rep-clos", "Vente autorisée"
        sous = f"le {date_fr(qui_comptent(d, 'vente_autorisee')[-1]['jugement'])}"
    else:
        classe, titre = "ifa-rep-clos", "Procédure terminée"
        sous = f"{CAUSES.get(s.fin, FIN_NEUTRE)[0]} du {date_fr(qui_comptent(d, s.fin)[0]['jugement'])}"
    if s.etat in ("en_cours", "echeance_depassee"):
        attributs += (f' data-echeance="{s.echeance}" data-debut="{_debut(d)["jugement"]}"'
                      f' data-jour="{jour.isoformat()}"')
    return (f'<{balise} class="ifa-rep-reste {classe}" {attributs}><b>{titre}</b>{jauge}'
            f"<small>{sous}</small></{balise}>")


# --- Liste --------------------------------------------------------------------

def _colonne(libelle: str, valeur: str, sous: str, suite: str = "") -> str:
    return (f'<div class="ifa-rep-val"><small class="ifa-rep-lab">{libelle}</small><b>{valeur}</b>'
            f"<small>{sous}</small>{suite}</div>")


def _mini(ex: list[Exercice]) -> str:
    marges = [e.marge_brute for e in ex]
    connues = [m for m in marges if m is not None]
    if len(connues) < 2 or min(connues) < 0 or max(connues) == 0:
        return ""
    barres = "".join('<i class="ifa-rep-nd"></i>' if m is None else
                     f'<i style="height:{max(4, round(100 * m / max(connues)))}%"></i>' for m in marges)
    return f'<span class="ifa-rep-mini" aria-hidden="true">{barres}</span>'


def _colonnes(d: dict) -> str:
    ex = exercices(d)
    if not ex:
        attente = (d.get("comptes") or {}).get("statut") == "en_attente"
        vide = ("–", "en attente" if attente else "non communiqué")
        return "".join(_colonne(l, *vide) for l in ("Travailleurs", "Total du bilan", "Marge brute"))
    e = ex[-1]
    inconnu = ("–", "non communiqué")
    duree = f", {e.duree}" if e.duree else ""
    etp = (_arrondi(e.etp) if e.etp >= 1 or e.etp == 0 else nombre(e.etp),
           f"ETP en {e.nom}") if e.etp is not None else inconnu
    bilan = (euros(e.bilan), f"fin {e.nom}") if e.bilan is not None else inconnu
    marge = inconnu
    if e.marge_brute is not None:
        evolution = _evolution_marge(ex)
        sous = f"en {e.nom}{duree}"
        if evolution and evolution[2] is not None and not duree:
            a, _, pct = evolution
            signe = "+" if pct > 0 else "−" if pct < 0 else ""
            sous = f"{signe}{abs(pct)}\u00a0% depuis {a.nom}"
        marge = (euros(e.marge_brute), sous, _mini(ex))
    return (_colonne("Travailleurs", *etp) + _colonne("Total du bilan", *bilan) + _colonne("Marge brute", *marge))


def ligne(d: dict, jour: date, chiffres: bool = True) -> str:
    """« chiffres » : faux tant qu'aucun dossier n'a de comptes, pour ne pas aligner des colonnes vides."""
    nom, province = nom_complet(d), _net((d.get("adresse") or {}).get("province"))
    commune, activite, division = _adresse(d, "commune"), _activite(d), _division(d)
    dernier = _dernier_avis(d)
    donnees = {"publie": publie(d), "province": province, "secteur": _secteur(d)}
    if division:
        donnees |= {"division": division, "libelle": DIVISIONS[division]}
    if ex := exercices(d):
        donnees |= {c: str(v) for c in ("etp", "bilan") if (v := getattr(ex[-1], c)) is not None}
    donnees["texte"] = " ".join(filter(None, (
        nom, _net(d.get("nom")), activite, donnees.get("libelle"), donnees["secteur"],
        *(_net(a["libelle"]) for a in _activites(d)), *map(_net, _registre(d).get("noms") or []), commune, _adresse(d, "cp"),
        province, _net(d["bce"]), _chiffres(d))))
    attributs = " ".join(f'data-{c}="{h(v)}"' for c, v in donnees.items())
    lieu = f"{h(commune)} ({h(province)}). " if commune and province else f"{h(commune)}. " if commune else ""
    parution = f"Publié le {date_fr(publie(d))}"
    if dernier["publie"] != publie(d):
        parution += f", dernier avis le {date_fr(dernier['publie'])}"
    lien = _lien_avis(dernier)
    if lien:
        libelle = "Lire l'avis" if len(d["avis"]) == 1 else "Lire le dernier avis"
        lien = (f'<a class="ifa-rep-mb" href="{lien}" target="_blank" rel="noopener">{libelle} au Moniteur belge'
                f'<span class="ifa-rep-sr"> pour {h(nom)} (nouvel onglet)</span></a>')
    neuf = '<span class="ifa-rep-neuf">Nouveau</span>' if est_nouveau(d, jour) else ""
    return (
        f'<li class="ifa-rep-row" id="d{_chiffres(d)}" {attributs}>\n'
        f'<div><h2><a href="{_dossier_web(d)}">{h(nom)}</a>{neuf}</h2>'
        f'<p class="ifa-rep-act">{h(activite) or "Activité non précisée dans les avis"}</p>'
        f'<p class="ifa-rep-lieu">{lieu}{parution}.</p>{lien}</div>\n'
        f"{_colonnes(d) if chiffres else ''}\n{_reste(d, jour)}\n</li>")


def _lien_avis(a: dict) -> str:
    """Adresse exacte de l'avis ; vide si l'édition ou la page du PDF manque."""
    return lien_avis(a) if type(a["edition"]) is int and type(a["pdf_page"]) is int else ""


def _dernier_avis(d: dict) -> dict:
    return max(d["avis"], key=lambda a: (a["publie"], a["edition"] or 0))


def _recents(dossiers: list[dict]) -> list[dict]:
    return sorted(dossiers, key=lambda d: (publie(d), d["bce"]), reverse=True)


def _ouverts(dossiers: list[dict], jour: date) -> list[dict]:
    return _recents([d for d in dossiers if statut(d, jour).etat == "en_cours"])


def _compte_ouverts(n: int) -> str:
    return f"{n} dossier{'s' if n > 1 else ''} ouvert{'s' if n > 1 else ''}" if n else "Aucun dossier ouvert"


def liste(dossiers: list[dict], jour: date, lu_jusqu_au: str | None) -> str:
    """Contenu de docs/reprises/README.md entre ses marqueurs ; `lu_jusqu_au` : dernier jour lu au Moniteur."""
    if not dossiers:
        return ('<div class="ifa-rep-chapeau">\n<p>Aucun dossier n\'est publié pour le moment. La liste est mise à jour '
                f"chaque semaine.</p>\n</div>\n{FIN_BANDEAU}")
    n = len(_ouverts(dossiers, jour))
    neufs = sum(est_nouveau(d, jour) for d in dossiers)
    dont = f", dont {neufs} publié{'s' if neufs > 1 else ''} dans les sept jours précédents" if neufs else ""
    lu = f" Avis du Moniteur belge lus jusqu'au {date_fr(lu_jusqu_au)}." if lu_jusqu_au else ""
    ordre = sorted(_recents(dossiers), key=lambda d: RANG[statut(d, jour).etat])
    chiffres = any(exercices(d) for d in dossiers)
    rangees = "\n".join(ligne(d, jour, chiffres) for d in ordre)
    officiels = "les données de la Banque-Carrefour des Entreprises" + (", les comptes déposés" if chiffres else "")
    colonnes = "<span>Travailleurs</span><span>Total du bilan</span><span>Marge brute</span>" if chiffres else ""
    return (
        '<div class="ifa-rep-chapeau">\n'
        f"<p>{_compte_ouverts(n)} au {date_fr(jour.isoformat())}{dont}. Ces entreprises cherchent un repreneur dans "
        f"un transfert sous autorité de justice. Chaque fiche réunit les avis officiels, {officiels} et les "
        "points à vérifier avant d'offrir.</p>\n"
        f'<p class="ifa-rep-maj">Mise à jour chaque semaine.{lu}</p>\n</div>\n{FIN_BANDEAU}\n'
        f'<div class="ifa-rep-liste{"" if chiffres else " ifa-rep-liste--courte"}" data-rep-liste>\n'
        f'<div class="ifa-rep-cols" aria-hidden="true"><span>Entreprise</span>{colonnes}'
        "<span>Temps restant</span></div>\n"
        f'<ul class="ifa-rep-rows">\n{rangees}\n</ul>\n</div>')


def encart(dossiers: list[dict], jour: date, lu_jusqu_au: str | None) -> str:
    """Trois derniers dossiers ouverts, pour la page Racheter ; vide s'il n'y en a pas."""
    ouverts = _ouverts(dossiers, jour)
    if not ouverts:
        return ""
    lu = f", avis du Moniteur belge lus jusqu'au {date_fr(lu_jusqu_au)}" if lu_jusqu_au else ""
    elements = "\n".join(
        f'<li><div><a href="../../reprises/{_dossier_web(d)}">{h(nom_complet(d))}</a>'
        f"<small>{h(_activite(d)) or 'Activité non précisée dans les avis'}</small>"
        f"<small>{h(_adresse(d, 'commune'))}</small></div>{_reste(d, jour)}</li>" for d in ouverts[:3])
    return (
        '<aside class="ifa-rep-encart" aria-labelledby="ifa-rep-encart">\n'
        '<h2 id="ifa-rep-encart">Transferts sous autorité de justice en cours</h2>\n'
        f'<p class="ifa-rep-muted">{_compte_ouverts(len(ouverts))} au {date_fr(jour.isoformat())}{lu}</p>'
        f"\n<ul>\n{elements}\n</ul>\n"
        '<a class="ifa-rep-btn" href="../../reprises/">Voir tous les dossiers</a>\n</aside>')


# --- Alerte -------------------------------------------------------------------

def _alphabetique(nom: str) -> str:
    """Clé de tri où un accent ne renvoie pas la lettre après le z."""
    return unicodedata.normalize("NFD", nom).encode("ascii", "ignore").decode()


def alerte(dossiers: list[dict], jour: date, lu_jusqu_au: str | None) -> str:
    """Contenu de docs/reprises/alerte.json, lu par le relais d'alerte : les dossiers en cours.

    Texte brut, sans échappement HTML ; ni praticien, ni adresse électronique. Sans lien vers
    son dernier avis, comme dans la liste, un dossier est écarté.
    """
    elements = [{
        "bce": _net(d["bce"]), "nom": nom_complet(d), "activite": _activite(d) or None,
        "secteur": _secteur(d) or None, "commune": _adresse(d, "commune") or None,
        "province": _net((d.get("adresse") or {}).get("province")) or None, "publie": publie(d),
        "echeance": statut(d, jour).echeance, "fiche": f"{SITE}reprises/{_dossier_web(d)}", "avis": lien,
    } for d in _ouverts(dossiers, jour) if (lien := _lien_avis(_dernier_avis(d)))]
    return json.dumps({
        "version": 1, "construit_le": jour.isoformat(), "lu_jusqu_au": lu_jusqu_au, "secteurs": SECTEURS,
        "provinces": sorted({nom for _, nom in PROVINCES}, key=_alphabetique), "dossiers": elements,
    }, ensure_ascii=False, indent=2) + "\n"


# --- Fiche --------------------------------------------------------------------

def _faits(faits: list[tuple[str, str]]) -> str:
    """Liste de faits ; les valeurs sont déjà du HTML."""
    return ('<dl class="ifa-rep-faits">'
            + "".join(f"<div><dt>{t}</dt><dd>{v}</dd></div>" for t, v in faits if v) + "</dl>")


def _section(titre: str, *contenu: str) -> str:
    return f"<section>\n<h2>{titre}</h2>\n" + "\n".join(filter(None, contenu)) + "\n</section>"


def _lien_web(source: dict, titre: str) -> str:
    return f'<a href="{url_web(source["url"])}" target="_blank" rel="noopener nofollow">{titre}</a>'


def _lien_officiel(adresse: str, d: dict, titre: str) -> str:
    return (f'<a href="{(adresse + _chiffres(d)).replace("&", "&amp;")}" target="_blank" rel="noopener">{titre}'
            '<span class="ifa-rep-sr"> (nouvel onglet)</span></a>')


def _hote(url: str) -> str:
    return h((urlsplit(url).hostname or "").removeprefix("www."))


def _bnb(d: dict, participe: str = "consultée") -> str:
    le = _consulte(d.get("comptes"))
    return "Centrale des bilans de la Banque nationale de Belgique" + (f", {participe} le {le}" if le else "")


def _bce(d: dict) -> str:
    return f"Banque-Carrefour des Entreprises, situation au {date_fr(_registre(d)['situation'])}"


def _essentiel(d: dict) -> str:
    resume, _ = _web(d)
    texte = ""
    if resume:
        texte = (f'<p class="ifa-rep-resume">{h(resume["texte"])}</p>\n<p class="ifa-rep-src ifa-rep-src--web">'
                 "D'après le web, non confirmé par l'entreprise : "
                 f"{_lien_web(resume, _hote(resume['url']))}, consulté le {_consulte(d['web'])}.</p>")
    faits, ex, nace = [], exercices(d), _nace(d)
    if ex and ex[-1].etp is not None:
        faits.append((f"Travailleurs ({ex[-1].nom})", f"{nombre(ex[-1].etp)} équivalents temps plein"))
    if ex and ex[-1].bilan is not None:
        faits.append((f"Total du bilan ({ex[-1].nom})", euros(ex[-1].bilan)))
    faits.append(("Activité selon l'avis", h(d.get("activite"))))
    if activites := _activites(d):
        faits.append(("Activité enregistrée", f"{h(activites[0]['libelle'])} ({_code_nace(nace)})"))
    elif nace:
        code, division = _code_nace(nace), DIVISIONS.get(nace[:2])
        faits.append(("Activité déclarée", f"{h(division)} ({code})" if division else f"{h(secteur(nace))} ({code})"))
    elif _secteur(d):
        faits.append(("Secteur d'après le web", f"{h(_secteur(d))}<small>{_lien_web(resume, _hote(resume['url']))}, "
                                                f"consulté le {_consulte(d['web'])}</small>"))
    else:
        faits.append(("Secteur", "non communiqué"))
    faits += [("Siège", h(_siege(d))),
              ("Numéro d'entreprise", _lien_officiel(FICHE_BCE, d, h(d["bce"]))),
              ("Comptes annuels", _lien_officiel(FICHE_BNB, d, "Consulter à la Banque nationale"))]
    sources = "Moniteur belge" + (f" ; {_bnb(d)}" if ex or (nace and not activites) else "")
    sources += f" ; {_bce(d)}" if activites else ""
    return _section("L'essentiel", texte, _faits(faits), f'<p class="ifa-rep-src">Sources : {sources}.</p>')


def _reference(a: dict) -> str:
    """« Moniteur belge du 6 octobre 2026, p. 53206, réf. 2026/141355 »."""
    morceaux = [f"Moniteur belge du {date_fr(a['publie'])}"]
    if type(a["page"]) is int:
        morceaux.append(f"p. {a['page']}")
    if reference := _net(a["reference"]):
        # Les annonces en prose ne portent qu'un numéro d'ordre, entre parenthèses.
        annonce = re.fullmatch(r"\((\d+)\)", reference)
        morceaux.append(f"annonce {annonce[1]}" if annonce else f"réf. {h(reference)}")
    return ", ".join(morceaux)


def _avis(a: dict, rapportee: bool = False) -> str:
    intitule = AVIS.get(a["type"], "Fin de la procédure" if est_fin(a["type"]) else "Avis au Moniteur belge")
    if rapportee:
        intitule = "Faillite, rapportée par la suite"
    detail = f"Jugement du {date_fr(a['jugement'])}"
    if a["type"] == RETRAIT:
        detail += f", faillite du {date_fr(a['vise'])}"
    if not est_fin(a["type"]) and a["echeance"]:
        detail += f", sursis jusqu'au {date_fr(a['echeance'])}"
    lien = _lien_avis(a)
    if lien:
        lien = (f'<a class="ifa-rep-btn" href="{lien}" target="_blank" rel="noopener">Lire l\'avis au Moniteur belge'
                '<span class="ifa-rep-sr"> (nouvel onglet)</span></a>')
    return f"<li><span><b>{intitule}</b><small>{_reference(a)}</small><small>{detail}</small></span>{lien}</li>"


def _frise(d: dict, jour: date) -> str:
    s, debut = statut(d, jour), _debut(d)
    jugement = {"ouverture": "Jugement d'ouverture", "conversion": "Jugement de conversion"}.get(
        debut["type"], "Premier jugement trouvé")
    offres = {"vente_autorisee": "clôturée pour cette vente", "terminee": "clôturée"}.get(
        s.etat, "date à demander au praticien")
    fin = date_fr(s.echeance) if s.echeance else "à vérifier"
    axe = ""
    if s.jours is not None and s.echeance > debut["jugement"]:
        depart = date.fromisoformat(debut["jugement"])
        total = (date.fromisoformat(s.echeance) - depart).days
        pos = max(0, min(100, round(100 * (jour - depart).days / total)))
        axe = (f'<div class="ifa-rep-axe"><i style="width:{pos}%"></i></div><div class="ifa-rep-auj" '
               f'style="left:{pos}%"><span>Aujourd\'hui</span></div>')
    bord = "" if not axe else " ifa-rep-frise--g" if pos < 15 else " ifa-rep-frise--d" if pos > 85 else ""
    donnees = f' data-debut="{debut["jugement"]}" data-echeance="{s.echeance}"' if axe else ""
    return (f'<div class="ifa-rep-frise{bord}"{donnees}>{axe}<ol><li><b>{jugement}</b>{date_fr(debut["jugement"])}</li>'
            f"<li><b>Remise des offres</b>{offres}</li><li><b>Fin du sursis</b>{fin}</li></ol></div>")


def _procedure(d: dict, jour: date) -> str:
    noms, annulees = _praticiens(d), rapportees(d)
    faits = _faits([
        (f"Praticien{'s' if len(noms) > 1 else ''} de la liquidation",
         "<br>".join(noms) or "non mentionné dans les avis lus"),
        ("Tribunal", h(d.get("tribunal")))])
    return _section("La procédure", _frise(d, jour), faits,
                    '<ul class="ifa-rep-avis">\n' + "\n".join(_avis(a, a in annulees) for a in d["avis"]) + "\n</ul>")


def _plus(total: int, montres: int, un: str, plusieurs: str) -> str:
    reste = total - montres
    return f"<small>et {reste} {plusieurs if reste > 1 else un}</small>" if reste > 0 else ""


def _identite(d: dict) -> str:
    """Ce que la Banque-Carrefour enregistre sur l'entreprise ; rien tant qu'elle n'a pas été lue."""
    r = _registre(d)
    if not r:
        return ""
    activites = _activites(d)

    def activites_html(principales: bool, maximum: int = ACTIVITES_MAX) -> str:
        choix = [a for a in activites if bool(a.get("principale")) is principales]
        return "<br>".join(f"{h(a['libelle'])} ({_code_nace(a['code'])})" for a in choix[:maximum]) + _plus(
            len(choix), maximum, "autre activité", "autres activités")

    sites = "<br>".join(f'<a href="{url_web(s)}" target="_blank" rel="noopener nofollow">{_hote(s)}</a>'
                        for s in r.get("sites") or [] if url_web(s))
    lieux = [e for e in r.get("etablissements") or [] if _net(e.get("rue")) and _net(e.get("commune"))]
    liste = "<br>".join(
        h(", ".join(filter(None, (_net(e.get("nom")), casse(e["rue"], "lieu"),
                                  f"{_net(e.get('cp'))} {casse(e['commune'], 'lieu')}".strip()))))
        for e in lieux[:ETABLISSEMENTS_MAX])
    creation = r.get("creation")
    faits = _faits([
        ("Date de création", date_fr(creation) if creation else "non communiquée"),
        ("Noms commerciaux", h(", ".join(filter(None, map(_net, r.get("noms") or [])))) or "aucun nom enregistré"),
        ("Activité principale", activites_html(True) or "non communiquée"),
        ("Autres activités enregistrées", activites_html(False)),
        ("Site web", sites or "non communiqué"),
        ("Établissements", (liste + _plus(len(lieux), ETABLISSEMENTS_MAX, "autre établissement", "autres établissements"))
         or "aucune adresse enregistrée")])
    return _section("D'après la Banque-Carrefour des Entreprises", faits, f'<p class="ifa-rep-src">Source : {_bce(d)}.</p>')


def _graphe(titre: str, ex: list[Exercice], champ: str, format_) -> str:
    """Barres d'un poste ; rien s'il n'y a pas au moins deux valeurs à comparer."""
    valeurs = [getattr(e, champ) for e in ex]
    connues = [v for v in valeurs if v is not None]
    if len(connues) < 2:
        return ""
    haut, bas = max(0, *connues), min(0, *connues)
    def y(v): return round(18 + 84 * (haut - v) / ((haut - bas) or 1), 1)
    zero, pied, barres = y(0), 102 + (18 if bas < 0 else 4), []
    for i, (e, v) in enumerate(zip(ex, valeurs)):
        cx = 90 + 60 * i - 30 * (len(ex) - 1)
        barres.append(f'<text class="ifa-rep-an" x="{cx}" y="{pied + 14}">{e.nom}</text>')
        if v is None:
            barres.append(f'<text class="ifa-rep-an" x="{cx}" y="{zero - 6}">inconnu</text>')
            continue
        haute = max(2, round(abs(y(v) - zero), 1))
        g, dr, r, sens = cx - 15, cx + 15, min(4, haute), -1 if v >= 0 else 1
        bout = round(zero + sens * haute, 1)
        coin = round(bout - sens * r, 1)
        ancien = "" if i == len(ex) - 1 else " ifa-rep-p"
        barres.append(
            f'<path class="ifa-rep-b{ancien}" d="M{g} {zero}V{coin}Q{g} {bout} {g + r} {bout}H{dr - r}'
            f'Q{dr} {bout} {dr} {coin}V{zero}Z"/><text x="{cx}" y="{round(bout - 5 if v >= 0 else bout + 13, 1)}">'
            f"{format_(v)}</text>")
    lu = " ; ".join(f"{e.nom}, {'inconnu' if v is None else format_(v)}" for e, v in zip(ex, valeurs))
    return (f'<figure><figcaption>{titre}</figcaption><svg viewBox="0 0 180 {pied + 18}" role="img" '
            f'aria-label="{titre} : {lu}">{"".join(barres)}<line x1="4" x2="176" y1="{zero}" y2="{zero}"/></svg></figure>')


def _chiffres_cles(d: dict) -> str:
    ex = exercices(d)
    if not ex:
        return ""
    graphes = "".join((
        _graphe("Marge brute", ex, "marge_brute", euros), _graphe("Résultat", ex, "resultat", euros),
        _graphe("Fonds propres", ex, "fonds_propres", euros), _graphe("Travailleurs (ETP)", ex, "etp", nombre)))

    def rang(titre: str, valeurs: list[float | None], format_=milliers) -> str:
        cases = "".join('<td class="ifa-rep-nd">non communiqué</td>' if v is None else
                        f'<td{" class=\"ifa-rep-neg\"" if v < 0 else ""}>{format_(v)}</td>' for v in valeurs)
        return f'<tr><th scope="row">{titre}</th>{cases}</tr>'

    def tete(e: Exercice) -> str:
        precisions = [] if e.fin.endswith("-12-31") else [f"clos le {date_fr(e.fin)}"]
        notes = "".join(f"<small>{p}</small>" for p in (*precisions, e.duree) if p)
        return f'<th scope="col">{e.nom}{notes}</th>'

    dettes = [None if None in (e.bilan, e.fonds_propres) else e.bilan - e.fonds_propres for e in ex]
    rangs = "\n".join(filter(None, (
        rang("Total du bilan", [e.bilan for e in ex]), rang("Fonds propres", [e.fonds_propres for e in ex]),
        rang("Dettes et provisions", dettes),
        # Absent de la plupart des schémas abrégés : une ligne vide n'apprendrait rien.
        rang("Chiffre d'affaires", [e.ca for e in ex]) if any(e.ca is not None for e in ex) else "",
        rang("Marge brute", [e.marge_brute for e in ex]), rang("Résultat de l'exercice", [e.resultat for e in ex]),
        rang("Travailleurs (ETP)", [e.etp for e in ex], nombre))))
    titre = {1: "Les chiffres du dernier exercice connu", 2: "Les chiffres sur deux exercices",
             3: "Les chiffres sur trois exercices"}.get(len(ex), "Les chiffres")
    return _section(
        titre, f'<div class="ifa-rep-graphes">{graphes}</div>' if graphes else "",
        '<div class="ifa-rep-tabw" tabindex="0" role="region" aria-label="Tableau des comptes"><table class="ifa-rep-table">'
        f'<thead><tr><th scope="col">En milliers d\'euros</th>{"".join(tete(e) for e in ex)}</tr></thead>'
        f"<tbody>\n{rangs}\n</tbody></table></div>",
        f'<p class="ifa-rep-src">Source : comptes annuels déposés à la {_bnb(d, "consultés")}.</p>')


def _recherche_web(d: dict) -> str:
    web, (_, elements) = d.get("web") or {}, _web(d)
    note = ('<p class="ifa-rep-src">Recherche automatisée, non confirmée par l\'entreprise. '
            "À vérifier auprès du praticien.</p>")
    if web.get("statut") == "en_attente":
        return _section("Ce que dit le web", "<p>La recherche est en cours.</p>")
    if not elements:
        return _section("Ce que dit le web", "<p>Aucune autre information publique suffisamment sûre n'a été trouvée.</p>"
                        if _web(d)[0] else "<p>Aucune information publique suffisamment sûre n'a été trouvée.</p>", note)
    def source(e: dict) -> str:
        hote = _hote(e["url"])
        titre = h(e.get("titre")) or hote
        return _lien_web(e, titre) + (f" ({hote})" if titre != hote else "")

    lignes = "\n".join(f"<li>{h(e['texte'])}<small>{source(e)}, consulté le {_consulte(web)}</small></li>"
                       for e in elements)
    return _section("Ce que dit le web", f'<ul class="ifa-rep-web">\n{lignes}\n</ul>', note)


def _a_verifier(d: dict, jour: date, clos: bool) -> str:
    releves = "".join(f"<li>{c}</li>" for c in constats(d, jour))
    releves = f'<ul class="ifa-rep-constats">{releves}</ul>' if releves else ""
    if clos:
        return _section("Ce que montrent les avis et les comptes", releves) if releves else ""
    points = "\n".join(
        f'<li><input type="checkbox" id="ifa-rep-v{i}"><label for="ifa-rep-v{i}"><b>{titre}</b>{texte}</label></li>'
        for i, (titre, texte) in enumerate(VERIFICATIONS))
    suite = ('<p>Pour la suite : <a href="../../comprendre/offre-de-reprise/">rédiger une offre de reprise</a>, '
             'du prix minimum aux travailleurs repris, et <a href="../../comprendre/etre-accompagne/">être accompagné</a>.</p>')
    return _section("À vérifier avant d'offrir", releves, f'<ul class="ifa-rep-verif">\n{points}\n</ul>', suite)


def _bandeau_etat(d: dict, jour: date, lu_jusqu_au: str | None) -> str:
    s = statut(d, jour)
    # Une faillite rapportée ne se dit que si rien d'autre n'a clos la procédure.
    retraits = qui_comptent(d, RETRAIT) if s.etat != "terminee" else []
    retrait = "".join(
        f'<p class="ifa-rep-etat">La faillite déclarée le {date_fr(a["vise"])} a été rapportée, c\'est-à-dire retirée, '
        f"par un jugement du {date_fr(a['jugement'])}. L'avis figure ci-dessous. Interrogez le praticien avant toute "
        "démarche.</p>" for a in retraits[-1:])
    if s.etat == "vente_autorisee":
        vente = date_fr(qui_comptent(d, "vente_autorisee")[-1]["jugement"])
        texte = (f"Le tribunal a autorisé une vente par un jugement du {vente}. Aucune offre n'est plus prise en "
                 "considération pour cette vente (article XX.87, § 5).")
    elif s.etat == "terminee":
        texte = f"{CAUSES.get(s.fin, FIN_NEUTRE)[1]} L'avis figure ci-dessous."
    elif s.etat == "echeance_inconnue":
        texte = ("La date de fin du sursis publiée au Moniteur est illisible ou incohérente. "
                 "Interrogez le praticien avant toute démarche.")
    else:
        # Prêt dès la construction : reprises.js le montre le jour où l'échéance passe.
        cache = " hidden" if s.etat == "en_cours" else ""
        # Le retrait d'une faillite est un avis plus récent : la phrase ne vaut alors plus.
        lu = f" au Moniteur belge, lu jusqu'au {date_fr(lu_jusqu_au)}" if lu_jusqu_au else ""
        silence = "" if retraits else f" et aucun avis plus récent n'a été trouvé{lu}"
        return (f'{retrait}<p class="ifa-rep-etat" data-rep-echue{cache}>Le sursis a pris fin le {date_fr(s.echeance)}'
                f"{silence}. Interrogez le praticien avant toute démarche.</p>")
    return f'{retrait}<p class="ifa-rep-etat">{texte}</p>'


def _aside(d: dict, jour: date, clos: bool) -> str:
    if clos:
        titre, texte = "Ce dossier est clos", "Dites-nous ce que vous cherchez : secteur, taille, région."
        bouton = "Trouver un dossier comparable"
    else:
        titre = "Ce dossier vous intéresse ?"
        texte = ("Un avocat en droit de l'insolvabilité vérifie avec vous le prix plancher, les contrats et le "
                 "personnel, puis prépare votre offre.")
        bouton = "Examiner ce dossier avec un avocat"
    return (
        f'<aside class="ifa-rep-cote" aria-label="Agir sur ce dossier">\n{_reste(d, jour)}\n'
        f'<div class="ifa-rep-cta"><h2>{titre}</h2><p>{texte}</p>'
        f'<a class="ifa-rep-btn" href="#contact-cabinet">{bouton}</a></div>\n'
        '<div class="ifa-rep-outils"><a href="../../alerte-reprises/" data-rep-alerte>Être prévenu des nouveaux dossiers</a>'
        '<button class="ifa-rep-lien" type="button" data-rep-imprimer>Imprimer la fiche'
        '</button><a href="../../comprendre/racheter-une-entreprise-en-difficulte/">Comment se passe un rachat ?</a>'
        "</div>\n</aside>")


def _sources(d: dict) -> str:
    sources = ["Moniteur belge (" + ", ".join(dict.fromkeys(
        date_fr(a["publie"]) for a in sorted(d["avis"], key=lambda a: a["publie"]))) + ")"]
    web = d.get("web") or {}
    if _registre(d):
        sources.append(_bce(d))
    if exercices(d) or (_nace(d) and not _activites(d)):
        sources.append(_bnb(d))
    if web.get("statut") in ("ok", "absent"):
        le = _consulte(web)
        sources.append("recherche automatisée sur le web" + (f" du {le}" if le else ""))
    # Le formulaire envoie aussi l'adresse de la page : le cabinet sait de quelle fiche il s'agit.
    return (
        f'<div class="ifa-rep-pied"><p>Sources : {" ; ".join(sources)}.</p>\n<p>{MENTIONS}</p>\n'
        '<p>Vous représentez cette entreprise, ou une donnée est inexacte ? <a href="#contact-cabinet" '
        f'data-rep-message="{h(f"Je signale une erreur sur la fiche de {nom_complet(d)} ({_net(d["bce"])}) : ")}">'
        "Signaler une erreur</a></p></div>")


def _maj(d: dict) -> str:
    dates = [a["publie"] for a in d["avis"]]
    dates += [b["consulte"] for b in (d.get("comptes"), d.get("web"), _registre(d)) if b and b.get("consulte")]
    return max(date.fromisoformat(x).isoformat() for x in dates)


def fiche(d: dict, jour: date, lu_jusqu_au: str | None, voisins: list[dict] = ()) -> str:
    """Page complète d'une société, front matter compris."""
    clos = statut(d, jour).etat in CLOS
    nom, commune, bce = nom_complet(d), _adresse(d, "commune"), _net(d["bce"])
    a_commune = f", à {commune}" if commune else ""
    contenu = "avis au Moniteur belge, comptes annuels" if exercices(d) else "avis au Moniteur belge"
    message = (f"Je cherche un dossier comparable à {nom} ({bce})." if clos else
               f"Je souhaite examiner la reprise de {nom} ({bce}){a_commune}.")
    entete = {
        "title": sobre(f"{nom} : transfert sous autorité de justice"),
        "description": sobre(f"Transfert sous autorité de justice de {nom}{a_commune} : {contenu} et points à vérifier."),
        "fiche": True, "clos": clos, "message": sobre(message), "updated": _maj(d), "hide": ["navigation", "toc"],
    }
    if clos:
        entete["robots"] = "noindex"
    siege = ""
    if voisins:
        siege = _section(
            "Autres procédures au même siège", '<ul class="ifa-rep-voisins">' + "".join(
                f'<li><a href="../{_dossier_web(v)}">{h(nom_complet(v))}</a>{_reste(v, jour)}</li>' for v in voisins)
            + "</ul>")
    absents = "".join(f"<li>{m}</li>" for m in manques(d))
    absents = _section(
        "Ce que nous n'avons pas trouvé", '<div class="ifa-rep-manque"><p>Ces éléments manquent à cette fiche :</p>'
        f"<ul>{absents}</ul></div>") if absents else ""
    activite = h(_activite(d)) or "Transfert sous autorité de justice"
    corps = "\n".join(filter(None, (
        f"<h1>{h(nom)}</h1>", f'<div class="ifa-rep-chapeau"><p>{activite}{h(a_commune)}</p></div>', FIN_BANDEAU,
        '<a class="ifa-rep-retour" href="../" data-rep-retour>Retour à la liste</a>',
        '<div class="ifa-rep-fiche">\n<div class="ifa-rep-corps">', _bandeau_etat(d, jour, lu_jusqu_au), _essentiel(d),
        _procedure(d, jour), siege, _identite(d), _chiffres_cles(d), _recherche_web(d), _a_verifier(d, jour, clos), absents,
        FORMULAIRE, _sources(d), "</div>", _aside(d, jour, clos), "</div>")))
    return f"---\n{yaml.safe_dump(entete, allow_unicode=True, sort_keys=False, width=1000)}---\n{corps}\n"
