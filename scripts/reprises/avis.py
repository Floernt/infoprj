# -*- coding: utf-8 -*-
"""Lit les avis de transfert et les faillites d'un numéro du Moniteur belge.

Entrée : le texte produit par « pdftotext -raw » (pages séparées par \\f).
Ce qui sort d'ici est publié sans relecture : au moindre doute, un avis devient
un Ecart, jamais un Avis. Les adresses électroniques et les juges délégués ne
sont jamais conservés, ni quoi que ce soit d'une personne physique.
"""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date


@dataclass
class Avis:
    type: str
    publie: str
    edition: int
    pdf_page: int
    page: int | None
    reference: str
    tribunal: str | None
    nom: str | None
    forme: str | None
    bce: str
    rue: str | None = None
    cp: str | None = None
    commune: str | None = None
    activite: str | None = None
    praticiens: list[dict] = field(default_factory=list)
    jugement: str | None = None
    echeance: str | None = None
    procedure: str | None = None


@dataclass
class Ecart:
    reference: str
    # personne_physique, sans_numero, numero_invalide, forme_inconnue, intitule_inconnu, date_incoherente
    motif: str
    bce: str | None
    avis: Avis | None = None  # forme_inconnue seulement : avis complet, sans nom ni forme


# Formes d'avant 2019 comprises : des sociétés les portent toujours.
FORMES = (
    r"COMM[. ]VA|COMMVA|CommVA|SCRIS|SCRI|CVOA|CVOH|SPRLU|EBVBA|GCV(?![\s(]+COMM)|SCOOP|COMM[. ]V|SCOMM|SComm|COMMV|CommV|SCS|AISBL|CVBA|SCRL|BVBA|SPRL|IVZW|ASBL|SARL|SRL|SNC|SCA|VOF|VZW|BV|SA|NV|SC|CV"
)

# Ordre significatif : le premier qui convient l'emporte.
INTITULES = [
    ("fin_faillite",
     r"Fin transfert sous l'autorité judiciaire et ouverture de la faillite de"
     r"|Einde overdracht onder gerechtelijk gezag en opening van het faillissement van"),
    ("fin_dissolution", r"Fin transfert sous l'autorité judiciaire et dissolution judiciaire de"),
    ("rejet_prorogation", r"Rejet de la demande de Prorogation du sursis de la réorganisation judiciaire de"),
    ("ouverture",
     r"Ouverture du transfert sous autorité judiciaire de|Opening overdracht onder gerechtelijk gezag van"),
    ("conversion",
     r"Modification de l'objectif de la réorganisation judiciaire de"
     r"|Wijziging doel van de gerechtelijke reorganisatie van"),
    ("prorogation",
     r"Prorogation du sursis de la réorganisation judiciaire de"
     r"|Verlenging van de procedure van de gerechtelijke reorganisatie van"),
    # Intertitre commun à d'autres avis : seule la clôture du transfert, dite dans le corps, nous concerne.
    ("fin_cloture",
     r"Réorganisation judiciaire de"
     r"(?=\s*:.*Clôture anticipative de la procédure en transfert sous autorité judiciaire)"),
]
# Ces trois types existent aussi pour les autres objectifs de la réorganisation.
SELON_OBJECTIF = {"conversion", "prorogation", "rejet_prorogation"}


def _motif(expression: str) -> str:
    """Accepte les deux apostrophes, les majuscules sans accent et les espaces multiples."""
    return expression.replace("'", "[’']").replace("é", "[ée]").replace(" ", r"\s+")


INTITULE = re.compile(
    "(?:" + "|".join(f"(?P<{type_}>{_motif(e)})" for type_, e in INTITULES) + r")\s*:\s*",
    re.IGNORECASE,
)
TRANSFERT = re.compile(
    _motif(r"transfert sous (?:l')?autorité (?:de justice|judiciaire)|overdracht onder gerechtelijk gezag"),
    re.IGNORECASE,
)
OBJECTIF = re.compile(
    r"(?:Nouvel objectif de la proc[ée]dure|Objectif de la proc[ée]dure"
    r"|Onderwerp van de procedure|Nieuwe doel van de procedure)\s*:\s*"
    r"(.*?)(?=Juge |Gedelegeerd |Date |Einddatum|Gerechtsmandatar|Mandataire|$)"
)
TRIBUNAL = re.compile(r"Tribunal de l[’']entreprise|Ondernemingsrechtbank|Unternehmensgericht")

# L'ordre des deux titres change d'une année à l'autre (2025 : français d'abord ; 2026 : néerlandais).
ENTETE = re.compile(
    r"^(?:[ \t]*(\d+)[ \t]*\n)?[ \t]*(?:(\d+)[ \t]+)?"
    r"(?:BELGISCH STAATSBLAD\b[^\n]*?MONITEUR BELGE|MONITEUR BELGE\b[^\n]*?BELGISCH STAATSBLAD)"
    r"(?:[ \t]*\n?[ \t]*(\d+)(?=[ \t]*$))?[ \t]*$",
    re.MULTILINE,
)
FIN_AVIS = re.compile(r"\s*(\d{4}/\d{6})\s*")
NUMERO = re.compile(r"(?:Num[ée]ro d[’']entreprise|Ondernemingsnummer)\s*:\s*(?:BE\s?)?(\d[\d. ]*\d)?")
NAISSANCE = re.compile(r"\bn[ée]e?(?:\(e\))?\s+le\b|\bgeboren\b", re.IGNORECASE)
# Premier libellé qui suit le nom et l'adresse.
APRES_ADRESSE = re.compile(
    r"Activit[ée] commerciale|Handelsactiviteit|Handelsbenaming|D[ée]nomination commerciale"
    r"|Si[èe]ge |Maatschappelijke zetel|Uitbatingszetel|Num[ée]ro d[’']entreprise|Ondernemingsnummer"
    r"|Date d[eu]|Datum |R[ée]f[ée]rence|Referentie|Objectif de la|Onderwerp van|Nieuwe doel"
    r"|Juge |Gedelegeerd |Rechter|Curateurs? ?:|Curators? ?:|Liquidateurs? ?:|,?\s*n[ée]e?\(e\)|geboren"
)
FORME = re.compile(rf"^(.+?)(?:\s*\(\s*({FORMES})\s*\)|(?<=[\s,])({FORMES})(?=[\s,.\-)]|$))")
CODE_POSTAL = re.compile(r"^(.*)(?<!\d)(\d{4})\s*[.\-]?\s+(\D+?)(?:\s+\d{1,2})?[\s.,]*$")
ACTIVITE = re.compile(
    r"(?:Activit[ée] commerciale|Handelsactiviteit)\s*:\s*(.*?)\s*"
    r"(?=Num[ée]ro d|Ondernemingsnummer|Si[èe]ge |Handelsbenaming|D[ée]nomination|Maatschappelijke"
    r"|Uitbatingszetel|Date d|Datum |R[ée]f[ée]rence|Referentie|$)"
)
# Un mot commence par une majuscule ; les mots sont séparés par des espaces (pas de retour arrière).
MOT_DE_NOM = r"(?:[A-ZÀ-ÖØ-Þ][\w’'\-.]*|de|van|der|den|du|le|la)"
PRATICIEN = re.compile(
    rf"(?<![\w’'\-.])({MOT_DE_NOM}(?:\s+{MOT_DE_NOM})*)\s*,?\s+(?:avocate? à|advocaat te)"
    r"(?:\s*(\d{4})\s+([^,(\d]+))?"
)
# Faillites ordinaires : majuscule initiale, ce qui écarte les « Fin transfert … et ouverture de ».
FAILLITE = re.compile(
    r"(?:Ouverture de la faillite(?:, après fin anticipée de la procédure en réorganisation judiciaire,)? de"
    r"|Opening\s*van\s*het\s*faillissement(?:(?: op aangifte|,? na )[^:]{0,100}?)?\s*van)\s*:\s*"
)
# La forme peut aussi précéder le nom (« SRL LES GAUCHERS RUE… »).
FORME_EN_TETE = re.compile(rf"^({FORMES})\.?(?=\s)")
# Annonces en prose, closes par « (2584) » : la forme précède le nom.
FIN_ANNONCE = re.compile(r"\s*(\(\d{3,6}\))\s*")
ANNONCE = re.compile(
    r"(Tribunal de l[’']entreprise[^.]*?)\s+(?:Par jugement (?:prononcé le|du) (\d{1,2}(?:er)? [^\W\d]+ \d{4})"
    r"|(?=Autorisation de transfert sous autorité judiciaire))"
)
# Une annonce est courte : au-delà, le bloc a ramassé des textes sans rapport.
LONGUEUR_ANNONCE = 6000
PROROGE = re.compile(r"a prorogé jusqu[’']au (\d{1,2}(?:er)? [^\W\d]+ \d{4}),? le sursis")
AUTORISE = re.compile(r"a autorisé (?:les praticiens|le praticien) de la liquidation\b.*?"
                      r"à procéder à l[’']exécution du transfert")
# La société débitrice seulement : le nom d'un acquéreur n'est jamais lu.
SOCIETE = re.compile(
    rf"(?:de la liquidation de la|à\s?:)\s+({FORMES})\s+"
    r"((?:(?!dont le siège|au profit|B\.?C\.?E).)+?),\s*B\.?C\.?E\.?\s*(?:n°\s*)?(\d[\d. ]*\d),"
    r"\s*dont le siège est établi à (\d{4}) ([^,]+), (.+?)(?=, désigné|\.? Juge |\.$|$)"
)
OUVERTE = re.compile(r"[Dd]éclaré ouverte la procédure de transfert sous autorité judiciaire")
MODIFIE = re.compile(r"modification de l[’']objectif de la procédure de réorganisation judiciaire"
                     r".*?a autorisé le transfert sous autorité judiciaire")
PROLONGE = re.compile(r"transfert sous autorité judiciaire\s*[–-]\s*prolongation sursis\s*:")
_NOM = r"((?:(?!dont le siège|au profit|B\.?C\.?E).)+?)"
# « de la SA X, dont le siège est … , inscrite à la B.C.E. sous le numéro … »
SOCIETE_AU_SIEGE = re.compile(
    rf"(?:judiciaire[^:]{{0,160}}? de la|introduite par la)\s+({FORMES})\s+{_NOM}(?:, en abrégé\s*:\s*«[^»]*»)?,?"
    r"\s+dont le siège(?: social)? est (?:établi|situé|sis)\s+(.+?),?\s+(?:inscrite à la )?B\.C\.E\.\s*"
    r"(?:sous le )?(?:n°|numéro)\s*(\d[\d. ]*\d)"
)
# « prolongation sursis : SA X, 5101 LOYERS, rue … Numéro d'entreprise : … »
SOCIETE_PROLONGEE = re.compile(
    rf"prolongation sursis\s*:\s*({FORMES})\s+{_NOM}, (\d{{4}}) ([^,]+), (.+?)\.?"
    r"\s+Numéro d[’']entreprise\s*:\s*(\d[\d. ]*\d)"
)
DEBITEUR_NOMME = re.compile(rf"judiciaire[^:]{{0,160}}? de la ({FORMES}) \w")
PRATICIENS_EN_PROSE = re.compile(r"Praticiens? de la liquidation\s*:\s*(.*?)(?=Pour extrait|$)")
# Annonce du tribunal de Gand : vente autorisée.
ANNONCE_NL = re.compile(
    r"(Ondernemingsrechtbank[^:]*?)\s+Procedure gerechtelijke reorganisatie onder gerechtelijk gezag van\s*:\s*"
)
SOCIETE_NL = re.compile(
    rf"({FORMES})\s+((?:(?!met zetel).)+?)\s+met zetel te (\d{{4}}) ([^,]+), (.+?)\.?\s+Referentie\s*:\s*([\w/]+)"
)
VENTE_NL = re.compile(r"Datum vonnis dat de verkoop toestaat\s*:\s*")
MARQUES_NL = re.compile(
    r"gerechtelijke reorganisatie onder gerechtelijk gezag|verkoop toestaat", re.IGNORECASE
)
# Un nom qui contient un mot de rue a avalé une partie de l'adresse (« PLACE » reste un nom possible).
MOT_DE_RUE = re.compile(
    r"\b(?:rue|avenue|chauss[ée]e|boulevard|chemin)\b|(?:straat|laan|weg|plein|steenweg|dreef)\b",
    re.IGNORECASE,
)
# Une adresse qui commence par sa propre rue.
ADRESSE_AVEC_RUE = re.compile(
    r"^[\s,.\-)]*(?:BCE\s*[\d. ]*\d)?[\s,.\-]*(?:(?:rue|avenue|chauss[ée]e|boulevard|chemin)\b"
    r"|\S*(?:straat|laan|weg|plein|steenweg|dreef)\b)",
    re.IGNORECASE,
)
# Quand la forme précède le nom, seul un de ces mots dit sûrement où commence l'adresse : une rue
# néerlandaise, elle, peut s'écrire en plusieurs mots (« ANTOON VAN DER PLUYMSTRAAT »).
COUPURE_DE_RUE = re.compile(r"(?<![\w’'\-])(?:rue|avenue|chauss[ée]e|boulevard)(?![\w’'\-])", re.IGNORECASE)
# Mots qui, avant « rue » ou « avenue », font partie de la rue ou annoncent une autre adresse.
AVANT_LA_RUE = re.compile(
    r"\b(?:petite?|grande?|vieille|vieux|nouvelle|haute|basse|longue|courte|ancienne)$"
    r"|\b(?:place|chemin|quai|dr[èe]ve|square|route|clos|all[ée]e|impasse|parc|galerie|zoning|cit[ée]|parvis)\b",
    re.IGNORECASE,
)
# Une forme juridique isolée, où qu'elle soit.
FORME_ISOLEE = re.compile(rf"(?<![\w.’'\-])({FORMES})(?![\w’'\-])")
COURRIEL = re.compile(r"\S+@\S+")
MOIS = {
    mois: rang
    for noms in (
        "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
        "januari februari maart april mei juni juli augustus september oktober november december",
    )
    for rang, mois in enumerate(noms.split(), 1)
}
# Débuts de mots composés dont le trait d'union tombant en fin de ligne est à garder.
PREFIXES = {"SINT", "SAINT", "SAINTE", "ST", "STE", "BAS", "JEAN", "MARIE", "MARC", "PIERRE", "PHILIPPE", "ANNE"}


def cle_valide(bce: str) -> bool:
    """Contrôle modulo 97 d'un numéro d'entreprise."""
    chiffres = re.sub(r"[.\s]", "", bce)
    return (
        re.fullmatch(r"[01]\d{9}", chiffres) is not None
        and 97 - int(chiffres[:8]) % 97 == int(chiffres[8:])
    )


def _assembler(lignes: list[str]) -> tuple[str, list[int]]:
    """Recolle les lignes et donne la position de chacune dans le texte obtenu."""
    morceaux, debuts, longueur = [], [], 0
    for ligne in lignes:
        ligne = ligne.strip()
        if ligne and morceaux:
            dernier = morceaux[-1].rsplit(maxsplit=1)[-1]
            if len(dernier) > 1 and dernier[-1] == "-" and dernier[-2].isalnum():
                mot = dernier[:-1]
                if "-" not in mot and mot.upper() not in PREFIXES:
                    morceaux[-1] = morceaux[-1][:-1]
                    longueur -= 1
            else:
                morceaux.append(" ")
                longueur += 1
        debuts.append(longueur)
        if ligne:
            morceaux.append(ligne)
            longueur += len(ligne)
    return "".join(morceaux), debuts


def recoller(lignes: list[str]) -> str:
    return _assembler(lignes)[0]


def normaliser(nom: str) -> str:
    """Majuscules, sans accents, ponctuation ni forme juridique."""
    sans_accents = "".join(
        c for c in unicodedata.normalize("NFD", nom.upper()) if not unicodedata.combining(c)
    )
    mots = re.sub(r"[\W_]+", " ", sans_accents.replace(".", "")).replace("COMM VA ", "COMMVA ").replace("COMM V ", "COMMV ").split()
    formes = set(FORMES.upper().split("|"))
    return " ".join(m for m in mots if m not in formes)


def _iso(texte: str) -> str | None:
    """Date ISO d'un texte qui commence par « 18/08/2026 » ou « 22 octobre 2026 »."""
    m = re.match(r"(\d{1,2})(?:er)?(?:/(\d\d)/|\s+([^\W\d]+)\s+)(\d{4})", texte)
    if not m:
        return None
    mois = int(m[2]) if m[2] else MOIS.get(m[3].lower())
    try:
        return date(int(m[4]), mois or 0, int(m[1])).isoformat()
    except ValueError:
        return None


def _date(texte: str, libelles: str) -> str | None:
    """Date qui suit un libellé ; None sans libellé, chaîne vide si la date est illisible."""
    m = re.search(rf"(?:{libelles})\s*:\s*", texte)
    return (_iso(texte[m.end():]) or "") if m else None


def _bce(brut: str | None) -> str | None:
    """Numéro d'entreprise au format 0000.000.000, ou None si la clé est fausse."""
    chiffres = re.sub(r"\D", "", brut or "")
    return f"{chiffres[:4]}.{chiffres[4:7]}.{chiffres[7:]}" if cle_valide(chiffres) else None


def _lignes(texte: str) -> tuple[list[tuple[str, int]], dict[int, int]]:
    """Lignes du numéro avec leur page PDF, sans les en-têtes ; pages imprimées."""
    texte = texte.replace("\r", "").replace("ﬁ", "fi").replace("ﬂ", "fl")
    lignes, imprimees = [], {}
    for pdf_page, page in enumerate(texte.split("\f"), 1):
        for m in ENTETE.finditer(page):
            numero = m[2] or m[3] or m[1]
            if numero:
                imprimees[pdf_page] = int(numero)

        def retirer(m: re.Match) -> str:
            # Un nombre isolé avant un en-tête qui porte déjà le sien n'est pas une page.
            return m[1] if m[1] and (m[2] or m[3]) else ""

        lignes += [(ligne, pdf_page) for ligne in ENTETE.sub(retirer, page).split("\n") if ligne.strip()]
    return lignes, imprimees


def _identite(entete: str) -> tuple[str | None, str | None, str]:
    """Sépare « NOM FORME ADRESSE » ou « FORME NOM ADRESSE » ; au moindre doute, (None, None, entete)."""
    doute = None, None, entete
    if en_tete := FORME_EN_TETE.match(entete):
        return _forme_avant_le_nom(entete, en_tete)
    m = FORME.match(entete)
    if not m:
        return doute
    nom, forme, reste = m[1].strip(" ,(-"), m[2] or m[3], entete[m.end():]
    # Un mot de rue peut appartenir au nom (« 4TH AVENUE ») si l'adresse a le sien.
    if not nom or (MOT_DE_RUE.search(nom) and not ADRESSE_AVEC_RUE.match(reste)):
        return doute
    # Une seconde forme, différente, avant le code postal : on ne sait pas où finit le nom.
    adresse = CODE_POSTAL.match(reste)
    autres = FORME_ISOLEE.findall(nom) + FORME_ISOLEE.findall(adresse[1] if adresse else reste)
    # « GCV COMMV » dit deux fois la même forme.
    memes = {normaliser_forme(forme)}
    if normaliser_forme(forme).startswith("COMM"):
        memes.add(normaliser_forme("GCV"))
    if any(normaliser_forme(autre) not in memes for autre in autres):
        return doute
    return nom, forme, reste


def _forme_avant_le_nom(entete: str, en_tete: re.Match) -> tuple[str | None, str | None, str]:
    """« SPRL CEMRE AVENUE … » : le nom n'est gardé que si un seul mot de rue le sépare de l'adresse."""
    doute = None, None, entete
    forme, suite = en_tete[1], entete[en_tete.end():].lstrip(" .")
    adresse = CODE_POSTAL.match(suite)
    coupures = list(COUPURE_DE_RUE.finditer(adresse[1])) if adresse else []
    if len(coupures) != 1:
        return doute
    nom, reste = suite[: coupures[0].start()].strip(" ,(-"), suite[coupures[0].start():]
    if (not nom or "," in nom or AVANT_LA_RUE.search(nom) or MOT_DE_RUE.search(nom)
            or FORME_ISOLEE.search(nom) or not re.search(r"\d", adresse[1][coupures[0].start():])):
        return doute
    return nom, forme, reste


def normaliser_forme(forme: str) -> str:
    """« COMM.V », « COMM V » et « CommV » sont la même forme."""
    return re.sub(r"[. ]", "", forme).upper()


def _adresse(reste: str, avec_rue: bool) -> tuple[str | None, str | None, str | None]:
    reste = re.sub(r"^[\s,.\-)]*(?:BCE\s*[\d. ]*\d)?[\s,.\-]*", "", reste)
    m = CODE_POSTAL.match(reste)
    if not m:
        return None, None, None
    # Sans forme juridique, rien ne sépare le nom de la rue : la rue n'est pas gardée.
    rue = m[1].strip(" ,-") if avec_rue else None
    return rue or None, m[2], m[3].strip(" -")


def _praticiens(texte: str) -> list[dict]:
    return [
        {"nom": m[1].strip(" ,."), "ville": m[3].strip(" .-") if m[3] else None}
        for m in PRATICIEN.finditer(COURRIEL.sub("§", texte))
    ]


def _lire_avis(
    lignes: list[tuple[str, int]], imprimees: dict[int, int], reference: str,
    publie: str, edition: int,
) -> Avis | Ecart | None:
    """Un bloc terminé par sa référence : un Avis, un Ecart, ou rien s'il ne nous concerne pas."""
    texte, debuts = _assembler([ligne for ligne, _ in lignes])
    intitules = list(INTITULE.finditer(texte))
    numero = NUMERO.search(texte)

    def ecarter(motif: str, suite: str, bce: str | None, avis: Avis | None = None) -> Ecart:
        if NAISSANCE.search(suite):
            bce = None
        return Ecart(reference, motif, bce, avis)

    if not intitules:
        if not (numero and TRANSFERT.search(texte)):
            return None
        # Le numéro n'est retenu que si le transfert est mentionné dans le même avis que lui :
        # une annonce sans référence peut précéder l'avis d'une autre société.
        cours = list(TRIBUNAL.finditer(texte[: numero.start()]))
        propre = texte[cours[-1].start() if cours else 0 :]
        return ecarter("intitule_inconnu", texte, _bce(numero[1]) if TRANSFERT.search(propre) else None)

    intitule = intitules[-1]
    type_ = intitule.lastgroup
    suite = texte[intitule.end():]
    # Deux avis dans le même bloc (référence manquante) : rien n'est sûr.
    numeros = {re.sub(r"\D", "", m[1]) for m in NUMERO.finditer(suite) if m[1]}
    if len(intitules) > 1 or len(numeros) > 1:
        return ecarter("intitule_inconnu", texte, None) if TRANSFERT.search(texte) else None
    if type_ in SELON_OBJECTIF:
        objectif = OBJECTIF.search(suite)
        lu = objectif[1].strip() if objectif else ""
        if not TRANSFERT.search(lu):
            # Silence seulement pour un autre objectif clairement lu.
            evoque = re.search("transfert|overdracht", lu, re.IGNORECASE)
            if evoque or (not lu and TRANSFERT.search(texte)):
                trouve = NUMERO.search(suite)
                return ecarter("intitule_inconnu", suite, _bce(trouve[1]) if trouve else None)
            return None

    numero = NUMERO.search(suite)
    personne = NAISSANCE.search(suite) is not None
    coupure = APRES_ADRESSE.search(suite)
    entete = suite[: coupure.start()] if coupure else suite
    nom, forme, reste = _identite(entete)
    # Une date de naissance l'emporte sur tout : « X (VENNOOT VAN VOF Y), … geboren » est une personne.
    if personne:
        nom = forme = None

    if not numero or not numero[1]:
        return ecarter("sans_numero", suite, None)
    bce = _bce(numero[1])
    dans_le_nom = re.search(r"\bBCE\s*([\d. ]*\d)", entete)
    if not bce or (dans_le_nom and re.sub(r"\D", "", dans_le_nom[1]) != re.sub(r"\D", "", bce)):
        return ecarter("numero_invalide", suite, bce)
    if not nom and personne:
        return ecarter("personne_physique", suite, None)

    avis = _remplir(
        type_, texte, debuts, lignes, imprimees, intitule, reference, publie, edition,
        nom, forme, reste, bce, praticiens=_praticiens(suite),
    )
    if not avis.jugement:
        return ecarter("date_incoherente", suite, bce)
    if not nom:
        return ecarter("forme_inconnue", suite, bce, avis)
    return avis


def _remplir(
    type_: str, texte: str, debuts: list[int], lignes: list[tuple[str, int]], imprimees: dict[int, int],
    intitule: re.Match, reference: str, publie: str, edition: int,
    nom: str | None, forme: str | None, reste: str, bce: str, praticiens: list[dict],
) -> Avis:
    """Les champs communs à un avis à référence, qu'il s'agisse d'un transfert ou d'une faillite."""
    suite = texte[intitule.end():]
    avant = texte[: intitule.start()]
    cours = list(TRIBUNAL.finditer(avant))
    tribunal = avant[cours[-1].start():].split(".")[0].strip() if cours else None
    pdf_page = lignes[bisect_right(debuts, intitule.start()) - 1][1]
    rue, cp, commune = _adresse(reste, avec_rue=nom is not None)
    activite = ACTIVITE.search(suite)
    procedure = re.search(r"(?:R[ée]f[ée]rence|Referentie)\s*:\s*([\w\-/]+)", suite)
    return Avis(
        type=type_, publie=publie, edition=edition, pdf_page=pdf_page,
        page=imprimees.get(pdf_page), reference=reference, tribunal=tribunal,
        nom=nom, forme=forme, bce=bce, rue=rue, cp=cp, commune=commune,
        activite=(activite[1].strip(" .") or None) if activite else None,
        praticiens=praticiens,
        jugement=_date(suite, "Date du jugement|Datum uitspraak|Date de la faillite|Datum faillissement"
                      "|Datum opening en sluiting faillissement|Date d[’']ouverture et de clôture de la faillite"),
        echeance=_date(suite, "Date d[’']échéance du sursis|Einddatum van de opschorting|Einddatum"),
        procedure=procedure[1] if procedure else None,
    )


def _siege(adresse: str) -> tuple[str | None, str | None, str | None]:
    """(rue, code postal, commune) de « à 4607 Dalhem, rue … » ou de « rue …, à 1310 La Hulpe »."""
    adresse = adresse.strip(" ,.")
    if m := re.match(r"(?:à )?(\d{4}) ([^,]+), (.+)$", adresse):
        return m[3], m[1], m[2].strip()
    if m := re.match(r"(.+?), à (\d{4}) ([^,]+)$", adresse):
        return m[1], m[2], m[3].strip()
    return None, None, None


def _praticiens_designes(annonce: str) -> list[dict]:
    """Praticiens d'un jugement raconté ; la ville n'est gardée que pour une adresse d'avocat."""
    debut = re.search(r"[Pp]raticiens? de la liquidation", annonce)
    if not debut:
        return []
    section = re.split(r"Pour extrait|\(Signé\)", COURRIEL.sub("§", annonce[debut.start():]))[0]
    noms = list(re.finditer(
        rf"(?:\bMe |\bMaître |\bMadame |\bMonsieur |\bM\. |liquidation : )"
        rf"({MOT_DE_NOM}(?:\s+{MOT_DE_NOM})*)", section,
    ))
    praticiens = {}
    for rang, m in enumerate(noms):
        suite = section[m.end(): noms[rang + 1].start() if rang + 1 < len(noms) else None]
        ville = None
        if re.match(r",?\s*avocate?\b", suite):
            ville = re.search(r"\b\d{4} ([^\W\d_][^,\d().§]*)", suite)
        nom = m[1].strip(" ,.")
        praticiens.setdefault(nom, {"nom": nom, "ville": ville[1].strip() if ville else None})
    return list(praticiens.values())


def _lire_annonce(
    lignes: list[tuple[str, int]], imprimees: dict[int, int], reference: str,
    publie: str, edition: int,
) -> Avis | Ecart | None:
    """Une annonce en prose : un jugement de transfert raconté, sans référence du Moniteur."""
    longueur, premiere = 0, len(lignes)
    while premiere and longueur + len(lignes[premiere - 1][0]) <= LONGUEUR_ANNONCE:
        premiere -= 1
        longueur += len(lignes[premiere][0]) + 1
    lignes = lignes[premiere:]
    texte, debuts = _assembler([ligne for ligne, _ in lignes])
    inconnu = Ecart(reference, "intitule_inconnu", None)
    neerlandaise = None
    for neerlandaise in ANNONCE_NL.finditer(texte):
        pass
    if neerlandaise:
        return _lire_vente_nl(
            texte, debuts, neerlandaise, lignes, imprimees, reference, publie, edition
        ) or inconnu
    if not TRANSFERT.search(texte):
        # Seulement la fin du bloc : un long texte de loi peut citer ces mots.
        return inconnu if MARQUES_NL.search(texte[-1500:]) else None
    debut = None
    # La dernière annonce du bloc : ce qui précède peut être tout autre chose.
    for debut in ANNONCE.finditer(texte):
        pass
    if not debut:
        return inconnu
    annonce = texte[debut.start():]
    proroge, prolonge = PROROGE.search(annonce), PROLONGE.search(annonce)
    reconnus = [type_ for type_, lu in (
        ("prorogation", proroge or prolonge), ("vente_autorisee", AUTORISE.search(annonce)),
        ("conversion", MODIFIE.search(annonce)), ("ouverture", OUVERTE.search(annonce)),
    ) if lu]
    if len(reconnus) != 1 or not TRANSFERT.search(annonce):
        return inconnu
    type_ = reconnus[0]
    if societe := SOCIETE.search(annonce):
        forme, nom, numero, cp, commune, rue = societe.groups()
    elif societe := SOCIETE_AU_SIEGE.search(annonce):
        forme, nom, adresse, numero = societe.groups()
        rue, cp, commune = _siege(adresse)
    elif societe := SOCIETE_PROLONGEE.search(annonce):
        forme, nom, cp, commune, rue, numero = societe.groups()
    else:
        sans_numero = DEBITEUR_NOMME.search(annonce) and not re.search(r"B\.?C\.?E|Numéro d[’']entreprise", annonce)
        return Ecart(reference, "sans_numero", None) if sans_numero else inconnu
    # Le zéro de tête est parfois omis ; la clé reste exigée.
    chiffres = re.sub(r"\D", "", numero)
    bce = _bce("0" + chiffres if len(chiffres) == 9 and chiffres[0] != "0" else chiffres)
    if not bce:
        return Ecart(reference, "numero_invalide", None)
    jugement = _iso(debut[2]) if debut[2] else _date(annonce, "Date du jugement")
    if not jugement:
        return Ecart(reference, "date_incoherente", bce)
    if proroge:
        echeance = _iso(proroge[1]) or ""
    elif prolonge:
        echeance = _date(annonce, "Date d[’']échéance du sursis")
    else:
        fixee = re.search(r"pour se terminer le ", annonce)
        echeance = (_iso(annonce[fixee.end():]) or "") if fixee else None
    praticiens = []
    mandat = PRATICIENS_EN_PROSE.search(annonce)
    if mandat and (proroge or type_ == "vente_autorisee"):
        ville = re.search(r"à (\d{4}) ([^,\d.]+)", mandat[1])
        praticiens = [
            {"nom": m, "ville": ville[2].strip() if ville else None}
            for m in re.findall(r"\bMe ([^,]+?)(?= et Me |,)", mandat[1])
        ]
    else:
        praticiens = _praticiens_designes(annonce)
    procedure = re.search(r"Référence\s*:\s*([\w\-/]+)", annonce)
    pdf_page = lignes[bisect_right(debuts, debut.start()) - 1][1]
    return Avis(
        type=type_, publie=publie, edition=edition, pdf_page=pdf_page, page=imprimees.get(pdf_page),
        reference=reference, tribunal=debut[1], nom=nom.strip(), forme=forme, bce=bce,
        rue=rue.strip(" .") if rue else None, cp=cp, commune=commune.strip() if commune else None,
        praticiens=praticiens, jugement=jugement, echeance=echeance,
        procedure=procedure[1] if procedure else None,
    )


def _lire_vente_nl(
    texte: str, debuts: list[int], debut: re.Match, lignes: list[tuple[str, int]],
    imprimees: dict[int, int], reference: str, publie: str, edition: int,
) -> Avis | Ecart | None:
    """Annonce de Gand ; None si elle n'est pas comprise."""
    annonce = texte[debut.start():]
    societe, vente, numero = SOCIETE_NL.search(annonce), VENTE_NL.search(annonce), NUMERO.search(annonce)
    if not societe or not vente or not numero:
        return None
    bce = _bce(numero[1])
    if not bce:
        return Ecart(reference, "numero_invalide", None)
    jugement = _iso(annonce[vente.end():])
    if not jugement:
        return Ecart(reference, "date_incoherente", bce)
    praticiens = [
        {"nom": m[1].strip(), "ville": m[2].strip(" .")}
        for m in re.finditer(r"\bMeester ([^,]+), [^,]+, \d{4} ([^,\d]+?)\s*,", annonce)
    ]
    pdf_page = lignes[bisect_right(debuts, debut.start()) - 1][1]
    return Avis(
        type="vente_autorisee", publie=publie, edition=edition, pdf_page=pdf_page,
        page=imprimees.get(pdf_page), reference=reference, tribunal=debut[1],
        nom=societe[2].strip(), forme=societe[1], bce=bce, rue=societe[5].strip(" ."),
        cp=societe[3], commune=societe[4].strip(), praticiens=praticiens, jugement=jugement,
        procedure=societe[6],
    )


SIGNATURE = re.compile(r"Pour extrait|Voor eensluidend|\(Signé\)|\(Get\.\)")


def _blocs(lignes: list[tuple[str, int]]):
    """Découpe en (lignes, référence, est une annonce en prose)."""
    debut = 0
    for i, (ligne, _) in enumerate(lignes):
        fin = FIN_AVIS.fullmatch(ligne)
        annonce = None if fin else FIN_ANNONCE.fullmatch(ligne)
        if annonce:
            avant = recoller([l for l, _ in lignes[debut:i]])
            # Un « (1000) » au milieu d'un avis à référence ne le coupe pas.
            # Sauf si ce qui précède est signé : c'est alors une annonce, un erratum par exemple.
            signe = SIGNATURE.search(avant) and not (i + 1 < len(lignes) and FIN_AVIS.fullmatch(lignes[i + 1][0]))
            if not signe and not ANNONCE.search(avant) and (INTITULE.search(avant) or FAILLITE.search(avant)):
                continue
        if fin or annonce:
            yield lignes[debut:i], (fin or annonce)[1], annonce is not None
            debut = i + 1


def lire_numero(texte: str, publie: str, edition: int) -> tuple[list[Avis], list[Ecart], int]:
    """Avis de transfert, avis écartés, nombre de blocs d'insolvabilité vus (tous types)."""
    lignes, imprimees = _lignes(texte)
    avis, ecarts, vus = [], [], 0
    for bloc, reference, en_prose in _blocs(lignes):
        if en_prose:
            lu = _lire_annonce(bloc, imprimees, reference, publie, edition)
        else:
            numero = NUMERO.search(recoller([l for l, _ in bloc]))
            vus += bool(numero and numero[1])
            lu = _lire_avis(bloc, imprimees, reference, publie, edition)
        if isinstance(lu, Avis):
            avis.append(lu)
        elif lu is not None:
            ecarts.append(lu)
        lu = lu.avis if isinstance(lu, Ecart) else lu
        # Échéance illisible (« "" ») ou antérieure au jugement : elle n'est pas publiée.
        if lu and lu.echeance is not None and lu.echeance < lu.jugement:
            lu.echeance = None
            ecarts.append(Ecart(reference, "date_incoherente", lu.bce))
    return avis, ecarts, vus


def _lire_faillite(
    lignes: list[tuple[str, int]], imprimees: dict[int, int], reference: str,
    publie: str, edition: int,
) -> Avis | None:
    """Une faillite ; None pour une personne physique ou au moindre doute.

    Sans nom séparable de la rue, l'un et l'autre restent vides ; sans aucune forme, rien
    ne prouve qu'il s'agit d'une société : seuls le numéro et le jugement restent.
    """
    texte, debuts = _assembler([ligne for ligne, _ in lignes])
    intitules = list(FAILLITE.finditer(texte))
    if len(intitules) != 1:
        return None
    suite = texte[intitules[0].end():]
    numeros = {re.sub(r"\D", "", m[1]) for m in NUMERO.finditer(suite) if m[1]}
    bce = _bce(next(iter(numeros))) if len(numeros) == 1 else None
    coupure = APRES_ADRESSE.search(suite)
    entete = suite[: coupure.start()] if coupure else suite
    dans_le_nom = re.search(r"\bBCE\s*([\d. ]*\d)", entete)
    if not bce or NAISSANCE.search(suite) or (dans_le_nom and _bce(dans_le_nom[1]) != bce):
        return None
    # Forme en tête : pour les faillites, on ne coupe pas le nom de la rue, seule la forme est retenue.
    if en_tete := FORME_EN_TETE.match(entete):
        nom, forme, reste = None, en_tete[1], entete
    else:
        nom, forme, reste = _identite(entete)
    avis = _remplir(
        "fin_faillite", texte, debuts, lignes, imprimees, intitules[0], reference, publie, edition,
        nom, forme, reste, bce, praticiens=[],
    )
    avis.echeance = None
    if not forme:
        avis.cp = avis.commune = avis.activite = None
    return avis if avis.jugement else None


def faillites(texte: str, publie: str, edition: int) -> list[Avis]:
    """Faillites de sociétés, avec ou sans lien connu avec un transfert."""
    lignes, imprimees = _lignes(texte)
    lues = (
        _lire_faillite(bloc, imprimees, reference, publie, edition)
        for bloc, reference, en_prose in _blocs(lignes)
        if not en_prose
    )
    return [avis for avis in lues if avis]
