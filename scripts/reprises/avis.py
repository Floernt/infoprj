# -*- coding: utf-8 -*-
"""Lit les avis de transfert et les faillites d'un numéro du Moniteur belge.

Entrée : le texte produit par « pdftotext -raw » (pages séparées par \\f).
Ce qui sort d'ici est publié sans relecture : au moindre doute, un avis devient
un Ecart, jamais un Avis. Des adresses électroniques, seule celle qui suit le nom du
praticien de la liquidation est gardée ; jamais celle du juge délégué, ni quoi que ce
soit d'une personne physique.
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
    vise: str | None = None  # retrait_faillite seulement : date de la faillite rapportée


@dataclass
class Ecart:
    reference: str
    # personne_physique, sans_numero, numero_invalide, forme_inconnue, intitule_inconnu, date_incoherente,
    # retrait_inconnu
    motif: str
    bce: str | None
    avis: Avis | None = None  # forme_inconnue seulement : avis complet, sans nom ni forme
    entete: str | None = None  # avec « avis » : texte brut où l'avis écrit le nom, suivi ou non de l'adresse


# Formes d'avant 2019 comprises : des sociétés les portent toujours. L'ordre compte : la plus
# longue d'abord.
LISTE_FORMES = (
    "COMM.VA", "COMM VA", "COMMVA", "CommVA", "SCRIS", "SCRI", "CVOA", "CVOH", "SPRLU", "EBVBA", "GCV",
    "SCOOP", "COMM.V", "COMM V", "SCOMM", "SComm", "COMMV", "CommV", "SCS", "AISBL", "CVBA", "SCRL", "BVBA",
    "SPRL", "IVZW", "ASBL", "SARL", "SRL", "SNC", "SCA", "VOF", "VZW", "BV", "SA", "NV", "SC", "CV",
)
# « GCV COMMV » : la forme est alors COMMV.
FORMES = "|".join(re.escape(f) for f in LISTE_FORMES).replace("|GCV|", r"|GCV(?![\s(]+COMM)|")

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
# Faillite rapportée : la formule entière, du titre à la décision, ou rien.
FAILLITE_VISEE = re.compile(r"\b(?:Faillite de|Faillissement van)\s*:\s*")
RAPPORTEE = re.compile(
    r"(?:déclarée le (?P<vise_fr>[^.]+)\.\s*Référence\s*:\s*[\w\-/]+\.\s*Date du jugement\s*:\s*(?P<jugement_fr>[^.]+)\."
    r"\s*Numéro d[’']entreprise\s*:\s*\d[\d. ]*\d\s+est rapportée\b"
    r"|Geopend op (?P<vise_nl>[^.]+)\.\s*Referentie\s*:\s*[\w\-/]+\.\s*Datum vonnis\s*:\s*(?P<jugement_nl>[^.]+)\."
    r"\s*Ondernemingsnummer\s*:\s*\d[\d. ]*\d\s+Het faillissement werd ingetrokken\b)"
)
# Autres rédactions (arrêts, annonces en prose) : signalées, jamais lues.
FAILLITE_EN_CAUSE = re.compile(
    r"\brapport(?:e|ée?|er)\b|ingetrokken|intrekk|\btrekt\b|rétract|réform|vernietig|teniet|néant|annul|hervorm",
    re.IGNORECASE,
)
MOT_FAILLITE = re.compile(r"faillite|faillissement", re.IGNORECASE)
NUMERO_ISOLE = re.compile(r"(?<![\d.])(?:[01]\d{3}|\d{3})[. ]?\d{3}[. ]?\d{3}(?!\.?\d)")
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
# Annonces en prose : la proposition principale du jugement daté doit suivre l'un de ces gabarits,
# d'un seul tenant. Tout le reste, s'il parle de transfert, est un écart.
_FIN_DE_PHRASE = r"(?<=\w{2})\. (?=[A-ZÉ])"
_SUITE = rf"(?:(?!{_FIN_DE_PHRASE})[^;:])"  # ni fin de phrase, ni point-virgule, ni deux-points
_NOM = rf"(?:(?!dont le siège|au profit|B\.?C\.?E|{_FIN_DE_PHRASE})[^;:])+?"
_BCE_N = r"B\.?C\.?E\.?\s*(?:sous le )?(?:(?:n°|numéro)\s*)?(?P<numero>\d[\d. ]*\d)"
_SIEGE = r"dont le siège(?: social)? est (?:établi|situé|sis) "
_DATE = r"\d{1,2}(?:er)? [^\W\d]+ \d{4}"
_TRANSFERT = r"transfert sous autorité judiciaire"
_NOMME = (rf"(?P<forme>{FORMES}) (?P<nom>{_NOM})(?:, en abrégé\s*:\s*«[^»]*»)?,?")
# Les deux ordres rencontrés : numéro puis siège, siège puis numéro.
DEBITEURS = (
    rf"{_NOMME} {_BCE_N},? {_SIEGE}(?P<adresse>{_SUITE}+?)",
    rf"{_NOMME} {_SIEGE}(?P<adresse>{_SUITE}+?),? (?:inscrite à la )?{_BCE_N}",
)
_PRATICIENS = r"(?:le praticien|les praticiens) de la liquidation"
# Ce qui sépare la date du jugement de son verbe : le tribunal, nommé en entier, et rien d'autre.
SUJET = (
    r"(?:\s*\(R\.?G\.?[^)]*\))?,? (?:le|la \w+ [Cc]hambre du) tribunal de l[’']entreprise"
    r"(?: francophone| néerlandophone)? (?:du Hainaut|du Brabant wallon|de Liège|de Bruxelles|d[’']Eupen)"
    r"(?:, division(?: de)? [A-ZÉ][\w\-]+)?,?(?: a,)? "
)
# (type, ce qui précède le débiteur, ce qui le suit)
GABARITS = [
    (type_, re.compile(SUJET + avant + debiteur + apres))
    for type_, avant, apres in (
        ("conversion",
         r"a autorisé la modification de l[’']objectif de la procédure de réorganisation judiciaire"
         r" introduite par la ",
         rf"\.? Le tribunal a autorisé le {_TRANSFERT}"),
        ("ouverture",
         rf"a déclaré ouverte la procédure de {_TRANSFERT}(?:, conformément aux articles XX\.\d+"
         r"(?: et suivants)? du Code de droit économique,?)? de la ",
         r"(?= et lui a |\.(?: |$))"),
        ("ouverture",
         r"dans le cadre de la procédure de réorganisation judiciaire de la ",
         rf",? ouverte le {_DATE} ?: - Déclaré ouverte la procédure de {_TRANSFERT}"),
        ("vente_autorisee",
         rf"a autorisé {_PRATICIENS} de la ",
         rf",? désignée?s? par jugement du [\d./]+[^,.;:]*? dans le cadre d[’']une procédure de {_TRANSFERT},"
         r" à procéder à l[’']exécution du transfert"),
        ("prorogation",
         rf"a prorogé jusqu[’']au (?P<echeance>{_DATE}),? le sursis accordé, dans le cadre de la procédure de "
         rf"{_TRANSFERT}(?: ouverte,? par jugement du {_DATE},?)?,? à ?: ",
         r"(?=\.(?: |$)| Juge )"),
    )
    for debiteur in DEBITEURS
]
# Avis à rubriques, sans phrase de jugement.
RUBRIQUES = re.compile(
    rf"\s*Autorisation de {_TRANSFERT}\s*[–-]\s*prolongation sursis\s*:\s*(?P<forme>{FORMES}) (?P<nom>{_NOM}),"
    rf" (?P<adresse>\d{{4}} {_SUITE}+?)\.? Numéro d[’']entreprise\s*:\s*(?P<numero>\d[\d. ]*\d)\.?"
    r" Date du jugement\s*:"
)
# Fin, refus, faillite, clôture, rétractation, recours, accord : l'annonce entière est écartée.
VETO = re.compile(
    r"\b(?:fin anticipée|mis fin|met fin|fin (?:à|de|du)\b|faillite|liquidation judiciaire|dissolution"
    r"|clôtur|n[’']y avoir lieu|rejet|refus|débout|irrecevable|non fondée|retir|rétract|tierce opposition"
    r"|appel\b|réform[ée]e?\b|annul|révo|infirm|néant|un terme|accord (?:amiable|collectif))",
    re.IGNORECASE,
)
MARQUES_PROSE = (
    re.compile(r"a prorogé jusqu[’']au"),
    re.compile(rf"a autorisé {_PRATICIENS}\b.*?à procéder à l[’']exécution du transfert"),
    re.compile(r"modification de l[’']objectif de la procédure de réorganisation judiciaire"
               rf".*?a autorisé le {_TRANSFERT}"),
    re.compile(rf"[Dd]éclaré ouverte la procédure de {_TRANSFERT}"),
)
CREATIONS_EN_PROSE = ("ouverture", "conversion")
# Le nom d'un acquéreur et son numéro ne comptent pas : ils ne sont jamais lus.
ACQUEREUR = re.compile(r"au profit d(?:e|u|[’']).*?(?=conformément au projet|Juge |$)")
# Débiteur nommé sans siège ni numéro.
DEBITEUR_NOMME = re.compile(rf"judiciaire[^:]{{0,160}}? de la (?:{FORMES}) \w")
PRATICIENS_EN_PROSE = re.compile(r"Praticiens? de la liquidation\s*:\s*")
DESIGNATION = re.compile(
    r"praticiens? de la liquidation(?: \([^)]*\))?(?: chargés? d[’']organiser et de réaliser le transfert"
    r"(?: au nom et pour (?:le )?compte de la débitrice(?: de l[’']ensemble des actifs et activités ou,"
    r" le cas échéant, de seulement une partie de ceux-ci)?)?)?, (?=(?:Me|Maître|Madame|Monsieur|M\.) )"
)
# La proposition qui désigne s'arrête à la phrase, à l'élément de liste ou à la rubrique suivante.
FIN_DE_DESIGNATION = re.compile(rf"{_FIN_DE_PHRASE}| - |l[’']objet|Juge |Pour extrait|\(Signé\)")
TITRE = r"(?:Me|Maître|Madame|Monsieur|M\.) "
# Une phrase qui nomme aussi un juge, un greffier ou un dirigeant ne livre que son premier praticien.
AUTRE_QUALITE = re.compile(r"\b(?:juge|magistrat|greffi|gérant|dirigeant|administrat)|\ben qualité d", re.IGNORECASE)
PHRASE_DE_DESIGNATION = re.compile(
    rf"{_FIN_DE_PHRASE}| - |l[’']objet|Juge (?:délégué|commissaire)\s*:|Pour extrait|\(Signé\)"
)
# Un nom ou une rue qui contient un de ces mots a avalé autre chose. « J. MARICHAL » reste un nom.
TEXTE_AVALE = re.compile(
    r"\b(?:Me|Maître|Mme|Monsieur|Madame|Mr|Mter)\b|(?<![\w.])M\.\s*[A-ZÉ][a-zé]"
    r"|(?i:représent|vertegenwoordig|\bde heer\b|\bmevrouw\b|\bayant pour\b|\banciennement\b|\bdont\b|\bsiège\b"
    r"|\bpar\b|\ben la personne\b|\bgérante?\b|\ben liquidation\b)"
)
# Intertitre complet, sur une ligne ou deux.
INTERTITRE = re.compile(
    r"(?:(?:Nederlandstalige|Franstalige|Nederlandse|Franse|Duitstalige)\s+)?"
    r"(?:Tribunal de l[’']entreprise|Ondernemingsrechtbank|Unternehmensgericht)"
    r"(?:\s+[^,;:()\d.]{1,40}?)?(?:,\s*(?:division(?: de)?|afdeling)\s+[^,;:()\d.]{1,30})?\.?",
    re.IGNORECASE,
)
# Annonce du tribunal de Gand : vente autorisée.
ANNONCE_NL = re.compile(
    r"(Ondernemingsrechtbank[^:]*?)\s+Procedure gerechtelijke reorganisatie onder gerechtelijk gezag van\s*:\s*"
)
SOCIETE_NL = re.compile(
    rf"(?P<forme>{FORMES})\s+(?P<nom>(?:(?!met zetel|{_FIN_DE_PHRASE})[^;:])+?)\s+met zetel te "
    r"(?P<cp>\d{4}) (?P<commune>[^,.;:]+), (?P<rue>[^;:]+?)\.?\s+Referentie\s*:\s*(?P<procedure>[\w/]+)\.?"
    r"\s+Datum vonnis dat de verkoop toestaat\s*:\s*(?P<jugement>[\d/]+)\.?"
    r"\s+Ondernemingsnummer\s*:\s*(?P<numero>\d[\d. ]*\d)"
)
VETO_NL = re.compile(
    r"faillissement|vereffening van|verwerp|geweigerd|herroep|hoger beroep|derdenverzet|afsluit|beëindig|intrek",
    re.IGNORECASE,
)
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
# Un nom qui finit par un de ces mots a été coupé en plein milieu.
MOT_DE_LIAISON = re.compile(
    r"(?:\b(?:de|du|des|la|le|les|au|aux|à|en|et|ou|sur|sous|chez|pour|par|avec|the|of|van|der|den|het)|&|\b[ld][’'])$",
    re.IGNORECASE,
)
# Un second mot de voie après la coupure : on ne sait pas où commence la rue.
AUTRE_VOIE = re.compile(
    r"\b(?:rue|avenue|chauss[ée]e|boulevard|chemin|place|square|quai|dr[èe]ve|route|clos|all[ée]e|impasse|parc|galerie"
    r"|parvis|sentier|voie)\b|(?:straat|laan|weg|plein|steenweg|dreef)\b",
    re.IGNORECASE,
)
# Une forme juridique isolée, où qu'elle soit.
FORME_ISOLEE = re.compile(rf"(?<![\w.’'\-])({FORMES})(?![\w’'\-])")
COURRIEL = re.compile(r"\S+@\S+")
ADRESSE_COURRIEL = r"[A-Za-z0-9][\w.+\-]*@(?:[A-Za-z0-9\-]+\.)+[A-Za-z]{2,}"
# L'adresse vient juste après celle du cabinet, derrière son libellé ou entre parenthèses. Un point suivi
# d'une minuscule : une adresse coupée par la fin de ligne.
COURRIEL_DU_PRATICIEN = re.compile(
    r"[^@:§]{0,150}?(?:[-−–] (?:met e-mailadres|adresse électronique est)\s*:\s*"
    rf"|\((?:adresse électronique\s*:\s*)?)({ADRESSE_COURRIEL})(?![\w@\-]|\.\s?[a-z])"
)
# Une adresse privée, ou celle de quelqu'un d'autre.
PAS_LE_CABINET = re.compile(r"domicili|\bjuge\b|\brechter\b|greffi", re.IGNORECASE)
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
    mots = re.sub(r"[\W_]+", " ", sans_accents.replace(".", "")).split()
    mots = re.sub(r"\bCOMM (VA|V)\b", r"COMM\1", " ".join(mots)).split()
    formes = {f.upper().replace(".", "").replace(" ", "") for f in LISTE_FORMES}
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
    if normaliser_forme("GCV") in memes:
        nom = re.sub(r"[\s,]+GCV$", "", nom)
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
            or FORME_ISOLEE.search(nom) or MOT_DE_LIAISON.search(nom)
            or AUTRE_VOIE.search(adresse[1], coupures[0].end())
            or not re.search(r"\d", adresse[1][coupures[0].start():])):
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


def _masquer(texte: str) -> str:
    """Les adresses électroniques remplacées, sans rien déplacer."""
    return COURRIEL.sub(lambda m: "§" * len(m[0]), texte)


def _adresses(lignes: list[tuple[str, int]]) -> dict[str, str]:
    """Adresses électroniques sûres de l'avis : celle du texte recollé, puis celle à retenir.

    Coupée à un trait d'union en fin de ligne, une adresse peut l'avoir perdu au recollage : elle n'est
    gardée que si une autre adresse du même avis, lue d'un seul tenant, a le même domaine.
    """
    brutes = [ligne.strip() for ligne, _ in lignes]
    entieres = {a for ligne in brutes for a in re.findall(rf"{ADRESSE_COURRIEL}(?![\w@\-])", ligne)}
    domaines = {a.split("@")[1].lower() for a in entieres}
    sures = {a: a.lower() for a in entieres}
    for ligne, suivante in zip(brutes, brutes[1:]):
        fin = re.search(r"[\w.+\-]+@[\w.\-]*-$", ligne)
        debut = re.match(r"[\w.\-]+", suivante)
        if fin and debut:
            avec = fin[0] + debut[0].rstrip(".")
            sans = fin[0][:-1] + debut[0].rstrip(".")
            retenues = [a for a in (avec, sans) if a.split("@")[1].lower() in domaines]
            for lue in (avec, sans):
                sures.pop(lue, None)
                if len(retenues) == 1:
                    sures[lue] = retenues[0].lower()
    return sures


def _praticien(nom: str, ville: str | None, suite: str, sures: dict[str, str]) -> dict:
    """`suite` : ce que l'avis dit de lui, jusqu'au praticien suivant."""
    praticien = {"nom": nom, "ville": ville.strip(" .-") if ville else None}
    lu = COURRIEL_DU_PRATICIEN.match(suite)
    if lu and lu[1] in sures and not PAS_LE_CABINET.search(lu[0]):
        praticien["courriel"] = sures[lu[1]]
    return praticien


def _praticiens(texte: str, sures: dict[str, str]) -> list[dict]:
    noms = list(PRATICIEN.finditer(_masquer(texte)))
    fins = [m.start() for m in noms[1:]] + [len(texte)]
    return [_praticien(m[1].strip(" ,."), m[3], texte[m.end():fin], sures) for m, fin in zip(noms, fins)]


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
        return Ecart(reference, motif, bce, avis, entete if avis else None)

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
        nom, forme, reste, bce, praticiens=_praticiens(suite, _adresses(lignes)),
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


def _praticiens_designes(annonce: str, sures: dict[str, str]) -> list[dict]:
    """Seulement les noms qui suivent la désignation, dans sa proposition."""
    texte, annonce = annonce, _masquer(annonce)
    rubrique = PRATICIENS_EN_PROSE.search(annonce)
    designations = [rubrique] if rubrique else list(DESIGNATION.finditer(annonce))
    designations += re.finditer(r"co-praticien de la liquidation, ", annonce)
    praticiens = {}
    for designation in designations:
        proposition = FIN_DE_DESIGNATION.split(annonce[designation.end():])[0]
        premier = re.match(rf"(?:{TITRE})?({MOT_DE_NOM}(?:\s+{MOT_DE_NOM})*)", proposition)
        if not premier:
            continue
        noms = [premier, *re.compile(rf"\bet {TITRE}({MOT_DE_NOM}(?:\s+{MOT_DE_NOM})*)").finditer(
            proposition, premier.end())]
        phrase = PHRASE_DE_DESIGNATION.split(annonce[designation.end():])[0]
        if autre := AUTRE_QUALITE.search(phrase, premier.end()):
            suivant = re.compile(rf"\bet {TITRE}").search(phrase, premier.end())
            # La qualité suit le premier nom lui-même : on ne garde personne.
            if not suivant or autre.start() < suivant.start():
                continue
            noms = noms[:1]
        # Sous la rubrique, l'adresse « à 4000 Liège » vaut pour tous les noms.
        commune = rubrique and re.search(r"à (\d{4}) ([^,\d.§()]+)", proposition)
        for rang, m in enumerate(noms):
            suite = proposition[m.end(): noms[rang + 1].start() if rang + 1 < len(noms) else None]
            ville = commune[2] if commune else None
            if not ville and re.match(r",?\s*avocate?s?\b", suite):
                adresse = re.search(r"\b\d{4} ([^\W\d_][^,\d().§]*)", suite)
                ville = adresse[1] if adresse else None
            nom = m[1].strip(" ,.")
            debut = designation.end() + m.end()
            praticiens.setdefault(nom, _praticien(nom, ville, texte[debut: debut + len(suite)], sures))
    return list(praticiens.values())


def _intertitres(lignes: list[str], debuts: list[int]) -> list[int]:
    """Positions des lignes, seules ou par deux, réduites au nom d'un tribunal."""
    return [
        debuts[i] for i, ligne in enumerate(lignes)
        if (TRIBUNAL.match(ligne) and len(ligne) <= 90 and not ligne.endswith((",", ";", ":")))
        or INTERTITRE.fullmatch(ligne)
        or (i + 1 < len(lignes) and not TRIBUNAL.match(lignes[i + 1])
            and INTERTITRE.fullmatch(f"{ligne} {lignes[i + 1]}"))
    ]


def _lire_annonce(
    lignes: list[tuple[str, int]], imprimees: dict[int, int], reference: str,
    publie: str, edition: int,
) -> Avis | Ecart | None:
    """Une annonce en prose : un jugement de transfert raconté, sans référence du Moniteur."""
    texte, debuts = _assembler([ligne for ligne, _ in lignes])
    inconnu = Ecart(reference, "intitule_inconnu", None)
    mentions = [m.start() for m in TRANSFERT.finditer(texte)]
    neerlandaise = None
    for neerlandaise in ANNONCE_NL.finditer(texte):
        pass
    debut = None
    # La dernière annonce du bloc : ce qui précède peut être tout autre chose.
    for debut in ANNONCE.finditer(texte):
        pass
    if neerlandaise and debut and debut.start() > neerlandaise.start():
        neerlandaise = None
    tete = neerlandaise or debut
    # Intertitres : une ligne réduite au nom d'un tribunal. Un texte de loi en cite au fil de ses phrases.
    cours = _intertitres([ligne.strip() for ligne, _ in lignes], debuts)

    def sous_un_tribunal(position: int) -> bool:
        return any(position - LONGUEUR_ANNONCE <= cour < position for cour in cours)

    if not tete:
        # La fin du bloc, ou un avis placé sous le nom d'un tribunal ; pas un texte de loi.
        proches = any(p >= len(texte) - LONGUEUR_ANNONCE or sous_un_tribunal(p) for p in mentions)
        return inconnu if proches or MARQUES_NL.search(texte[-1500:]) else None
    # Un transfert évoqué avant l'annonce lue : un autre avis que l'on ne sait pas lire.
    if any(p < tete.start() and sous_un_tribunal(p) for p in mentions):
        return inconnu
    annonce = texte[tete.start():]
    if neerlandaise:
        if not MARQUES_NL.search(annonce):
            return inconnu if mentions else None
    elif not TRANSFERT.search(annonce):
        return None
    if len(annonce) > LONGUEUR_ANNONCE or any(cour > tete.start() for cour in cours):
        return inconnu
    if neerlandaise:
        return _lire_vente_nl(
            texte, debuts, neerlandaise, lignes, imprimees, reference, publie, edition
        ) or inconnu

    sans_acquereur = ACQUEREUR.sub("", annonce)
    numeros = {re.sub(r"\D", "", n).zfill(10)
               for n in re.findall(rf"(?:B\.?C\.?E\.?|Numéro d[’']entreprise)\D{{0,20}}?(\d[\d. ]*\d)", sans_acquereur)}
    societes = {
        normaliser(m[1]) for m in re.finditer(
            rf"\b(?:{FORMES}) ((?:(?!\b(?:{FORMES}) |dont le siège)[^;:])+?)(?:, en abrégé\s*:\s*«[^»]*»)?"
            rf"(?:,? B\.?C\.?E\.?[^,]*)?,? dont le siège", sans_acquereur)
    }
    if (len(numeros) > 1 or len(societes) > 1 or annonce.count("Par jugement") > 1 or VETO.search(annonce)
            or sum(bool(marque.search(annonce)) for marque in MARQUES_PROSE) > 1):
        return inconnu
    rubriques = RUBRIQUES.match(texte, debut.end())
    if rubriques:
        type_, lu = "prorogation", rubriques
    else:
        type_, lu = next(
            ((type_, m) for type_, gabarit in GABARITS if (m := gabarit.match(texte, debut.end()))),
            (None, None),
        )
    if not lu:
        sans_numero = (DEBITEUR_NOMME.search(annonce) and MARQUES_PROSE[3].search(annonce)
                       and not re.search(r"B\.?C\.?E|Numéro d[’']entreprise", annonce))
        return Ecart(reference, "sans_numero", None) if sans_numero else inconnu
    forme, nom, numero = lu["forme"], lu["nom"], lu["numero"]
    rue, cp, commune = _siege(lu["adresse"])
    if not cp or FORME_ISOLEE.search(nom) or TEXTE_AVALE.search(nom) or TEXTE_AVALE.search(lu["adresse"]):
        return inconnu
    # Le zéro de tête est parfois omis ; la clé reste exigée.
    chiffres = re.sub(r"\D", "", numero)
    bce = _bce("0" + chiffres if len(chiffres) == 9 and chiffres[0] != "0" else chiffres)
    if not bce:
        return Ecart(reference, "numero_invalide", None)
    jugement = _iso(debut[2]) if debut[2] else _date(annonce, "Date du jugement")
    if not jugement:
        return Ecart(reference, "date_incoherente", bce)
    echeance = None
    if rubriques:
        echeance = _date(annonce, "Date d[’']échéance du sursis") or ""
    elif type_ == "prorogation":
        echeance = _iso(lu["echeance"]) or ""
    elif type_ in CREATIONS_EN_PROSE:
        # Une rédaction non reconnue donne "" : signalée, jamais publiée. Une conversion peut n'en fixer aucune.
        if fixee := re.search(r"pour se terminer le ", annonce):
            echeance = _iso(annonce[fixee.end():]) or ""
        elif type_ == "ouverture" or re.search(r"sursis|échéance|se terminer|expir|jusqu[’']au", annonce):
            echeance = ""
    procedure = re.search(r"Référence\s*:\s*([\w\-/]+)", annonce)
    pdf_page = lignes[bisect_right(debuts, debut.start()) - 1][1]
    return Avis(
        type=type_, publie=publie, edition=edition, pdf_page=pdf_page, page=imprimees.get(pdf_page),
        reference=reference, tribunal=debut[1], nom=nom.strip(), forme=forme, bce=bce,
        rue=rue.strip(" .") if rue else None, cp=cp, commune=commune.strip() if commune else None,
        praticiens=_praticiens_designes(annonce, _adresses(lignes)), jugement=jugement, echeance=echeance,
        procedure=procedure[1] if procedure else None,
    )


def _lire_vente_nl(
    texte: str, debuts: list[int], debut: re.Match, lignes: list[tuple[str, int]],
    imprimees: dict[int, int], reference: str, publie: str, edition: int,
) -> Avis | Ecart | None:
    """Annonce de Gand ; None si elle ne suit pas le gabarit."""
    annonce = texte[debut.start():]
    societe = SOCIETE_NL.match(texte, debut.end())
    if societe and any(TEXTE_AVALE.search(societe[champ]) for champ in ("nom", "rue", "commune")):
        return None
    numeros = {re.sub(r"\D", "", m[1]) for m in NUMERO.finditer(annonce) if m[1]}
    if not societe or len(numeros) > 1 or VETO_NL.search(annonce) or FORME_ISOLEE.search(societe["nom"]):
        return None
    bce = _bce(societe["numero"])
    if not bce:
        return Ecart(reference, "numero_invalide", None)
    jugement = _iso(societe["jugement"])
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
        nom=societe["nom"].strip(), forme=societe["forme"], bce=bce, rue=societe["rue"].strip(" ."),
        cp=societe["cp"], commune=societe["commune"].strip(), praticiens=praticiens, jugement=jugement,
        procedure=societe["procedure"],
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


def _lire_retrait(
    lignes: list[tuple[str, int]], imprimees: dict[int, int], reference: str,
    publie: str, edition: int,
) -> Avis | list[Ecart]:
    """Une faillite rapportée ; à défaut, un écart par société d'un avis qui semble en rapporter une."""
    texte, debuts = _assembler([ligne for ligne, _ in lignes])
    if not (MOT_FAILLITE.search(texte) and FAILLITE_EN_CAUSE.search(texte)) or NAISSANCE.search(texte):
        return []
    titres = list(FAILLITE_VISEE.finditer(texte))
    numeros = {re.sub(r"\D", "", m[1]) for m in NUMERO.finditer(texte) if m[1]}
    # Un seul titre et un seul numéro : celui d'un autre avis collé à celui-ci ne peut pas servir.
    if len(titres) == len(numeros) == 1 and not FAILLITE.search(texte):
        formule = RAPPORTEE.search(texte, titres[0].end())
        bce = _bce(next(iter(numeros)))
        if formule and bce:
            vise = _iso(formule["vise_fr"] or formule["vise_nl"])
            jugement = _iso(formule["jugement_fr"] or formule["jugement_nl"])
            if vise and jugement and vise < jugement <= publie:
                avis = _remplir(
                    "retrait_faillite", texte, debuts, lignes, imprimees, titres[0], reference, publie, edition,
                    None, None, "", bce, praticiens=[],
                )
                avis.jugement, avis.vise, avis.echeance = jugement, vise, None
                return avis
    # Le zéro de tête est parfois omis.
    chiffres = (re.sub(r"\D", "", n).zfill(10) for n in NUMERO_ISOLE.findall(texte))
    return [Ecart(reference, "retrait_inconnu", bce) for bce in sorted({_bce(n) for n in chiffres} - {None})]


def retraits(texte: str, publie: str, edition: int) -> tuple[list[Avis], list[Ecart]]:
    """Faillites rapportées de sociétés, et avis qui en rapportent peut-être une.

    Ces écarts portent tout numéro cité, créanciers compris : ils ne valent que pour un dossier suivi.
    """
    lignes, imprimees = _lignes(texte)
    lus, doutes = [], []
    for bloc, reference, _ in _blocs(lignes):
        lu = _lire_retrait(bloc, imprimees, reference, publie, edition)
        if isinstance(lu, Avis):
            lus.append(lu)
        else:
            doutes += lu
    return lus, doutes
