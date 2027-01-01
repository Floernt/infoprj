# -*- coding: utf-8 -*-
import html
import json
import re
import tomllib
from copy import deepcopy
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml

from scripts import build_reprises, build_sitemap
from scripts.build_actualites import zensical_problems
from scripts.reprises import pages
from scripts.reprises.bnb import SECTEURS
from scripts.reprises.dossiers import enregistrer, lien_avis, statut
from scripts.reprises.pages import adresse_fiche, casse, constats, manques
from tests.reprises.test_dossiers import dossiers_des_44_avis

JOUR = date(2026, 12, 28)
DELIBARN, CNL = "0404.057.854", "0680.595.649"
FBOE, CEULEMANS, LEPLANG = "0726.950.068", "0554.830.003", "0407.704.262"
FICTIF = "0999.000.101"
RACHETER = "docs/comprendre/racheter-une-entreprise-en-difficulte.md"
DEBUT, FIN = "<!-- reprises:auto:start -->", "<!-- reprises:auto:end -->"
HOSTILE = '<script>alert(1)</script> | {{ 7*7 }} {% raw %} [x](javascript:alert(1)) "\' ``` \n--8<-- "a"\x02'


def exercice(fin="2025-12-31", mois=12, **valeurs):
    base = {"bilan": 3_720_000, "fonds_propres": -94_000, "ca": None, "marge_brute": 1_730_000,
            "resultat": -435_000, "etp": 24.6}
    return {"fin": fin, "mois": mois, **base, **valeurs}


def fictif(**champs):
    """Société inventée, avec comptes et recherche web."""
    d = {
        "bce": FICTIF, "nom": "IMPRIMERIE VERRIER", "forme": "SA", "activite": None,
        "tribunal": "Tribunal de l’entreprise de Liège, division Liège",
        "adresse": {"rue": "RUE DE L'ESSAI 1", "cp": "4040", "commune": "HERSTAL", "province": "Liège"},
        "praticiens": [{"nom": "PRATICIEN EXEMPLE", "ville": "LIEGE"}],
        "avis": [{"type": "ouverture", "publie": "2026-12-22", "edition": 1, "pdf_page": 12, "page": 70001,
                  "reference": "2026/150001", "jugement": "2026-12-14", "echeance": "2027-04-14",
                  "procedure": "20260001"}],
        "comptes": {"statut": "ok", "consulte": "2026-12-27", "nace": "18120", "exercices": [
            exercice(),
            exercice("2024-12-31", marge_brute=1_985_000, resultat=-271_000, fonds_propres=341_000, etp=26.1),
            exercice("2023-12-31", marge_brute=2_140_000, resultat=38_000, fonds_propres=612_000, etp=27.4)]},
        "web": {"statut": "ok", "consulte": "2026-12-26", "secteur": None,
                "resume": {"texte": "Imprimeur d’étiquettes.", "url": "https://exemple.be/a-propos"},
                "elements": [{"texte": "Une presse huit couleurs.", "url": "https://exemple.be/machines",
                              "titre": "Nos machines"}]},
    }
    d.update(champs)
    return d


@pytest.fixture
def depot(tmp_path):
    """Dépôt minimal : les pages que le script modifie, sans dossier de données."""
    for rel, texte in {
        "docs/reprises/README.md": f"---\ntitle: Liste\n---\n# Liste\n\n{DEBUT}\n{FIN}\n",
        RACHETER: f"# Racheter\n\nIntroduction.\n\n{DEBUT}\n{FIN}\n\n## Suite\n",
        "zensical.toml": '[project]\nsite_url = "https://example.be/"\n',
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(texte, encoding="utf-8")
    return tmp_path


def construire(depot, dossiers, jour="2026-12-28", *options):
    rep = depot / "data" / "reprises"
    for ancien in rep.glob("*.json"):
        ancien.unlink()
    enregistrer(rep, {d["bce"]: d for d in dossiers},
                {"dernier_jour_lu": "2026-12-27", "mis_a_jour": "2026-12-28"})
    return build_reprises.main(["--today", jour, *options], repo_root=depot)


def fiches(depot):
    return {p.name: p.read_text(encoding="utf-8")
            for p in (depot / "docs" / "reprises").glob("*.md") if p.name != "README.md"}


def fiche(depot, d, jour="2026-12-28"):
    assert construire(depot, [d], jour) == 0
    (texte,) = fiches(depot).values()
    return texte


def liste(depot):
    return (depot / "docs/reprises/README.md").read_text(encoding="utf-8")


def meta(texte):
    return yaml.safe_load(texte.split("---\n")[1])


def bloc(texte, titre):
    """Section d'une fiche, du titre à la fin de la section."""
    return texte.split(f"<h2>{titre}</h2>")[1].split("</section>")[0]


@pytest.fixture
def stock(depot):
    assert construire(depot, dossiers_des_44_avis().values()) == 0
    return depot


# --- Stock réel ---------------------------------------------------------------

def test_stock_reel_31_fiches(stock):
    noms = fiches(stock)
    assert len(noms) == 31
    assert not [n for n in noms if CNL.replace(".", "") in n]
    assert "delibarn-wommelgem-0404057854.md" in noms
    assert "15 dossiers ouverts au 28 décembre 2026" in liste(stock)
    assert liste(stock).count('<li class="ifa-rep-row"') == 31


def test_aucune_ligne_echue_en_cours(stock):
    dossiers = dossiers_des_44_avis()
    etats = dict(re.findall(r'<li class="ifa-rep-row" id="d(\d{10})".*?data-etat="(\w+)"', liste(stock), re.S))
    assert len(etats) == 31
    for bce, d in dossiers.items():
        if bce != CNL:
            assert etats[bce.replace(".", "")] == statut(d, JOUR).etat
    assert liste(stock).count("Encore ") == 15


def test_chaque_fiche_porte_ses_avis(stock):
    noms = fiches(stock)
    for bce, d in dossiers_des_44_avis().items():
        if bce == CNL:
            continue
        texte = noms[adresse_fiche(d).removeprefix("reprises/")]
        for a in d["avis"]:
            assert f'href="{lien_avis(a)}"' in texte
    delibarn = noms["delibarn-wommelgem-0404057854.md"]
    assert 'href="https://www.ejustice.just.fgov.be/mopdf/2026/10/06_1.pdf#page=184"' in delibarn
    assert "Moniteur belge du 6 octobre 2026, p. 53206, réf. 2026/141355" in delibarn


def test_front_matter_accepte_par_zensical(stock):
    for nom, texte in fiches(stock).items():
        m = meta(texte)
        assert zensical_problems(m) == [], nom
        assert m["fiche"] is True and m["title"] and m["description"]


def test_dossier_clos_hors_index_et_sans_appel_a_offrir(stock):
    clos = {bce for bce, d in dossiers_des_44_avis().items()
            if statut(d, JOUR).etat in ("terminee", "vente_autorisee")} - {CNL}
    plan = build_sitemap.render_sitemap(stock, "2026-12-28", reprises=True)
    for bce, d in dossiers_des_44_avis().items():
        if bce == CNL:
            continue
        nom = adresse_fiche(d).removeprefix("reprises/")
        texte = fiches(stock)[nom]
        assert (meta(texte).get("robots") == "noindex") == (bce in clos)
        assert (nom.removesuffix(".md") in plan) == (bce not in clos)
        assert ("À vérifier avant d'offrir" in texte) == (bce not in clos)
        assert ('href="../../comprendre/offre-de-reprise/"' in texte) == (bce not in clos)
        assert ("prépare votre offre" in texte) == (bce not in clos)


def test_cause_de_la_fin_et_vente(stock):
    noms = fiches(stock)
    terminee = next(t for n, t in noms.items() if FBOE.replace(".", "") in n)
    assert "Procédure terminée" in terminee and "faillite" in terminee
    vente = next(t for n, t in noms.items() if CEULEMANS.replace(".", "") in n)
    assert "Vente autorisée" in vente and "XX.87, § 5" in vente


def test_meme_siege_limite_aux_dossiers_qui_ont_une_fiche(depot):
    a = fictif()
    b = fictif(bce="0999.000.202", nom="VOISINE")
    sans_fiche = fictif(bce="0999.000.303", nom="SANS FICHE")
    sans_fiche["avis"][0]["pdf_page"] = None
    assert construire(depot, [a, b, sans_fiche]) == 0
    texte = fiches(depot)["imprimerie-verrier-0999000101.md"]
    section = bloc(texte, "Autres procédures au même siège")
    assert 'href="../voisine-0999000202/"' in section
    assert "Sans Fiche" not in texte
    assert "au même siège" not in fiche(depot, a)


# --- États --------------------------------------------------------------------

def test_dernier_jour_puis_echeance_depassee(depot):
    assert "Dernier jour" in fiche(depot, fictif(), "2027-04-14")
    assert "Encore 1 jour<" in fiche(depot, fictif(), "2027-04-13")
    echue = fiche(depot, fictif(), "2027-04-15")
    assert "Échéance dépassée" in echue and "Encore" not in echue
    assert "Aucun dossier ouvert au" in liste(depot)


def test_jours_restants_dates_sans_javascript(depot):
    """Une page construite en retard ou lue sans JavaScript reste vraie."""
    texte = fiche(depot, fictif())
    assert "Encore 107 jours" in texte
    assert "au 28 décembre 2026, sursis jusqu'au 14 avril 2027" in texte
    assert 'data-echeance="2027-04-14"' in texte and 'data-jour="2026-12-28"' in texte


def test_echeance_inconnue(depot):
    d = fictif()
    d["avis"][0]["echeance"] = None
    texte = fiche(depot, d)
    assert "Échéance à vérifier" in texte
    assert ("La date publiée au Moniteur est illisible ou incohérente. À demander au praticien." in texte)
    assert "Aucun dossier ouvert au" in liste(depot)
    assert "Nouveau" not in liste(depot) and "None" not in texte + liste(depot)


# --- Constats et manques ------------------------------------------------------

def test_constats_des_comptes():
    c = " ".join(constats(fictif(), JOUR)).replace("\u00a0", " ")
    assert "Les fonds propres sont négatifs au 31 décembre 2025 (−94 k€)" in c
    assert "La marge brute a reculé de 19 % entre 2023 et 2025" in c
    assert "L'exercice 2025 se clôture sur une perte de 435 k€" in c
    assert "dix-huit mois" not in c and "prorogation" not in c


def test_constats_un_seul_exercice():
    d = fictif()
    d["comptes"]["exercices"] = [exercice(resultat=12_000)]
    c = " ".join(constats(d, JOUR))
    assert "marge brute" not in c and "bénéfice" in c


def test_constats_durees_differentes():
    d = fictif()
    d["comptes"]["exercices"] = [exercice(mois=18), exercice("2024-06-30", marge_brute=1)]
    c = " ".join(constats(d, JOUR))
    assert "marge brute" not in c.lower()
    assert "exercice de 18 mois" in c
    d["comptes"]["exercices"][0]["mois"] = None
    assert "marge brute" in " ".join(constats(d, JOUR)).lower()


@pytest.mark.parametrize("depart", [0, -50_000])
def test_constats_marge_de_depart_nulle_ou_negative(depart):
    d = fictif()
    d["comptes"]["exercices"] = [exercice(), exercice("2024-12-31", marge_brute=depart)]
    c = " ".join(constats(d, JOUR))
    assert "%" not in c and "La marge brute est passée de" in c


def test_constats_comptes_anciens():
    d = fictif()
    d["comptes"]["exercices"] = [exercice("2025-06-28")]
    assert "dix-huit mois" not in " ".join(constats(d, JOUR))
    d["comptes"]["exercices"] = [exercice("2025-06-27")]
    assert "dix-huit mois" in " ".join(constats(d, JOUR))


def test_constats_prorogation_refusee():
    d = fictif(comptes={"statut": "absent"})
    d["avis"].append({**d["avis"][0], "type": "rejet_prorogation", "jugement": "2026-12-20", "echeance": None})
    (c,) = constats(d, JOUR)
    assert "prorogation" in c and "refusée" in c and "20 décembre 2026" in c


def test_exercice_de_18_mois_affiche(depot):
    d = fictif()
    d["comptes"]["exercices"][0]["mois"] = 18
    assert "exercice de 18 mois" in fiche(depot, d)


@pytest.mark.parametrize("etat, attendu", [("en_attente", "pas encore repris sur ce site"), ("absent", "non communiqué")])
def test_fiche_sans_comptes(depot, etat, attendu):
    d = fictif(comptes={"statut": etat})
    assert any(re.search(f"comptes annuels.*{attendu}", m, re.I) for m in manques(d))
    texte = fiche(depot, d)
    assert "<svg" not in texte and "<table" not in texte
    section = bloc(texte, "Ce que nous n'avons pas trouvé")
    assert re.search(f"comptes annuels.*{attendu}", section, re.I)
    assert "Centrale des bilans de la Banque nationale" not in texte.split("Sources")[-1]


def test_valeurs_nulles_pas_de_graphique_vide(depot):
    d = fictif()
    for e in d["comptes"]["exercices"]:
        e.update(etp=None, resultat=None, fonds_propres=None)
    texte = fiche(depot, d)
    assert texte.count("<svg") == 1
    assert "non communiqué" in texte and "None" not in texte


def test_petits_montants_jamais_arrondis_a_zero(depot):
    d = fictif()
    d["comptes"]["exercices"] = [exercice(resultat=-400, bilan=999_600)]
    texte = html.unescape(fiche(depot, d)).replace("\u00a0", " ")
    assert "une perte de 400 €" in texte and ">−0,4<" in texte and "1,0 M€" in texte


def test_dossier_plein_de_nuls(depot):
    d = {"bce": FICTIF, "nom": None, "forme": None, "tribunal": None, "activite": None, "adresse":
         {"rue": None, "cp": None, "commune": None, "province": None}, "praticiens": None,
         "avis": [{**fictif()["avis"][0], "echeance": None, "procedure": None}],
         "comptes": {"statut": "ok", "exercices": [
             {"fin": "2025-12-31", "mois": None, "bilan": None, "fonds_propres": None, "ca": None,
              "marge_brute": None, "resultat": None, "etp": None}]},
         "web": {"statut": "ok", "resume": None}}
    texte = fiche(depot, d)
    assert "None" not in texte + liste(depot) and zensical_problems(meta(texte)) == []
    d["adresse"] = None
    assert "None" not in fiche(depot, d)


# --- Textes hostiles ----------------------------------------------------------

class Lecteur(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.balises, self.liens, self.attributs, self.pile = set(), [], [], []

    def handle_starttag(self, balise, attrs):
        self.balises.add(balise)
        self.attributs += [nom for nom, _ in attrs]
        if balise == "a":
            self.liens.append(dict(attrs)["href"])
        if balise not in ("input", "path", "line", "br"):
            self.pile.append(balise)

    def handle_endtag(self, balise):
        if balise not in ("path", "line"):
            assert self.pile.pop() == balise


def lire(texte):
    lecteur = Lecteur()
    lecteur.feed(texte)
    assert lecteur.pile == []
    return lecteur


def corps(texte):
    return texte.split("---\n", 2)[2]


def hostile():
    d = fictif(nom="ACME " + HOSTILE, forme=HOSTILE, tribunal=HOSTILE, activite=HOSTILE,
               adresse={"rue": HOSTILE, "cp": HOSTILE, "commune": HOSTILE, "province": HOSTILE},
               praticiens=[{"nom": HOSTILE, "ville": HOSTILE, "courriel": HOSTILE}])
    d["avis"][0].update(reference=HOSTILE, page=HOSTILE)
    d["comptes"].update(nace=HOSTILE)
    d["web"]["secteur"] = HOSTILE
    d["web"]["resume"]["texte"] = HOSTILE
    d["web"]["elements"][0].update(texte=HOSTILE, titre=HOSTILE)
    return d


def test_textes_hostiles_echappes_partout(depot):
    texte = fiche(depot, hostile())
    racheter = (depot / RACHETER).read_text(encoding="utf-8")
    for page in (corps(texte), corps(liste(depot)), racheter):
        for interdit in ("<script", "{{", "{%", "](", "```", "--8<", "\x02", "|"):
            assert interdit not in page
        lecteur = lire(page)
        assert "script" not in lecteur.balises
        assert not [a for a in lecteur.attributs if a.startswith("on") or not re.fullmatch(r"[a-zA-Z0-9:-]+", a)]
        assert all(re.match(r"https://|\.\./|#|[a-z0-9-]+/$", lien) for lien in lecteur.liens)
    m = meta(texte)
    assert not re.search(r'[<>"{}\[\]|`]', m["title"] + m["description"] + m["message"])
    assert "alert(1)" in html.unescape(corps(texte)), "le texte reste lisible"
    assert re.fullmatch(r"[a-z0-9-]+\.md", next(iter(fiches(depot))))


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "//exemple.be", "/chemin", "", None,
    "https://", "java\nscript:alert(1)", "https://exemple.be:port/"])
def test_seuls_les_liens_http_sont_rendus(depot, url):
    d = fictif()
    d["web"]["elements"][0]["url"] = url
    d["web"]["resume"]["url"] = url
    texte = fiche(depot, d)
    assert "Une presse huit couleurs" not in texte and "Imprimeur d’étiquettes" not in texte


def test_lien_web_hostile_reste_dans_son_attribut(depot):
    d = fictif()
    d["web"]["elements"][0]["url"] = 'https://exemple.be/a?b=1&c="><script>{{x}}|[y](z)'
    texte = corps(fiche(depot, d))
    lien = next(l for l in lire(texte).liens if "a?b=1" in l)
    assert lien.startswith("https://exemple.be/a?b=1&c=%22") and "{" not in lien
    assert "http://exemple.be/x" in corps(fiche(depot, fictif(web={
        "statut": "ok", "consulte": "2026-12-26", "elements": [
            {"texte": "a", "url": "http://exemple.be/x", "titre": "t"}]})))


def test_web_distingue_et_source_du_resume(depot):
    texte = fiche(depot, fictif())
    resume = bloc(texte, "L'essentiel")
    assert "https://exemple.be/a-propos" in resume and "26 décembre 2026" in resume
    web = bloc(texte, "Ce que dit le web")
    assert "Nos machines" in web and "non confirmée par l'entreprise" in web


def test_chiffres_sources_et_dates(depot):
    texte = html.unescape(fiche(depot, fictif()))
    source = "Centrale des bilans de la Banque nationale de Belgique, consultée le 27 décembre 2026"
    essentiel = bloc(texte, "L'essentiel")
    assert source in essentiel and "Moniteur belge" in essentiel
    assert source.replace("consultée", "consultés") in bloc(texte, "Les chiffres sur trois exercices")
    sans = html.unescape(fiche(depot, fictif(comptes={"statut": "absent"})))
    assert "Centrale des bilans" not in bloc(sans, "L'essentiel")


def test_secteur_du_web_lie_a_la_page_du_resume(depot):
    d = fictif(comptes={"statut": "absent"})
    d["web"]["secteur"] = "Commerce"
    faits = bloc(fiche(depot, d), "L'essentiel").split("Secteur d'après le web")[1]
    assert "Commerce" in faits
    assert "https://exemple.be/a-propos" in faits and "consulté le 26 décembre 2026" in faits
    assert 'data-secteur="Commerce"' in liste(depot)


def test_secteur_du_web_sans_resume_non_communique(depot):
    # Aucun extrait n'appuie le secteur : la page d'un autre élément n'en est pas la source.
    d = fictif(comptes={"statut": "absent"})
    d["web"].update(secteur="Commerce", resume=None)
    faits = bloc(fiche(depot, d), "L'essentiel")
    assert "<dt>Secteur</dt><dd>non communiqué</dd>" in faits
    assert "Commerce" not in faits and "exemple.be" not in faits
    assert "Commerce" not in liste(depot)


def test_web_sans_date_de_consultation_non_publie(depot):
    d = fictif(comptes={"statut": "absent"})
    d["web"].update(secteur="Commerce", consulte=None)
    texte = fiche(depot, d)
    assert "exemple.be" not in texte and "Secteur d'après le web" not in texte and "étiquettes" not in texte
    assert "Commerce" not in liste(depot)


# --- Liste --------------------------------------------------------------------

def test_division_sans_libelle_seul_le_secteur_au_filtre(depot):
    d = fictif()
    d["comptes"]["nace"] = "45201"
    fiche(depot, d)
    assert 'data-secteur="Commerce"' in liste(depot) and "data-division" not in liste(depot)
    fiche(depot, fictif())
    assert 'data-division="18"' in liste(depot)


def test_nouveau_et_tri_sans_javascript(depot):
    echue = fictif(bce="0999.000.202", nom="ECHUE")
    echue["avis"][0].update(publie="2026-12-24", jugement="2026-09-01", echeance="2026-12-23")
    assert construire(depot, [echue, fictif()]) == 0
    lignes = liste(depot).split("<li ")[1:]
    assert "Imprimerie Verrier" in lignes[0] and "Nouveau" in lignes[0]
    assert "Echue" in lignes[1] and "Nouveau" not in lignes[1]


def test_fraicheur_selon_le_dernier_jour_lu(depot):
    """Le script peut tourner sans que le Moniteur ait été lu : seule la lecture compte."""
    d = fictif()
    d["avis"][0]["echeance"] = "2026-12-26"
    assert construire(depot, [d, fictif(bce="0999.000.202", nom="OUVERTE")]) == 0  # exécution du 28, lu jusqu'au 27
    lus = "lus jusqu'au 27 décembre 2026"
    assert f"Avis du Moniteur belge {lus}." in liste(depot) and "Dernière mise à jour" not in liste(depot)
    assert f"avis du Moniteur belge {lus}</p>" in (depot / RACHETER).read_text(encoding="utf-8")
    echue = fiches(depot)["imprimerie-verrier-0999000101.md"]
    assert ("et aucun avis plus récent n'a été trouvé au Moniteur belge, lu jusqu'au 27 décembre 2026. "
            "Interrogez") in echue
    (depot / "data/reprises/etat.json").unlink()
    assert build_reprises.main(["--today", "2026-12-28"], repo_root=depot) == 0
    textes = [liste(depot), (depot / RACHETER).read_text(encoding="utf-8"), *fiches(depot).values()]
    assert not [t for t in textes if "jusqu'au 27" in t or "Dernière mise à jour" in t]
    assert "n'a été trouvé. Interrogez" in fiches(depot)["imprimerie-verrier-0999000101.md"]


# --- Faillite rapportée ---------------------------------------------------------

def avec_retrait(echeance="2027-04-14", *autres):
    d = fictif()
    base = d["avis"][0] = {**d["avis"][0], "jugement": "2026-10-01", "publie": "2026-10-08", "echeance": echeance}
    d["avis"] += [
        {**base, "type": "fin_faillite", "jugement": "2026-11-05", "publie": "2026-11-12", "echeance": None,
         "reference": "2026/150002", "pdf_page": 20},
        {**base, "type": "retrait_faillite", "jugement": "2026-12-10", "publie": "2026-12-17", "echeance": None,
         "reference": "2026/150003", "pdf_page": 30, "vise": "2026-11-05"}, *autres]
    return d


def test_faillite_rapportee_dite_sur_la_fiche(depot):
    texte = fiche(depot, avec_retrait())
    assert ("La faillite déclarée le 5 novembre 2026 a été rapportée, c'est-à-dire retirée, par un jugement du "
            "10 décembre 2026.") in texte
    assert "déclarée en faillite" not in texte and "Procédure terminée" not in texte and "Encore 107 jours" in texte
    assert "robots" not in meta(texte)
    procedure = bloc(texte, "La procédure")
    assert "<b>Faillite, rapportée par la suite</b>" in procedure and "Fin de la procédure" not in procedure
    assert "<b>Faillite rapportée</b>" in procedure
    assert "Jugement du 10 décembre 2026, faillite du 5 novembre 2026" in procedure
    assert "2026/12/17_1.pdf#page=30" in procedure


def test_faillite_rapportee_apres_l_echeance(depot):
    texte = fiche(depot, avec_retrait("2026-12-01"))
    assert "a été rapportée" in texte and "aucun avis plus récent" not in texte
    assert "Le sursis a pris fin le 1er décembre 2026. Interrogez" in texte


def test_nouvelle_faillite_apres_le_retrait(depot):
    d = avec_retrait()
    d["avis"].append({**d["avis"][1], "jugement": "2026-12-21", "publie": "2026-12-24", "reference": "2026/150004"})
    texte = fiche(depot, d)
    assert "La procédure a pris fin : l'entreprise a été déclarée en faillite." in texte
    assert "c'est-à-dire retirée" not in texte and "faillite du 21 décembre 2026" in texte
    assert texte.count("Faillite, rapportée par la suite") == 1


def test_faillite_et_retrait_anterieurs_au_transfert(depot):
    d = avec_retrait()
    d["avis"].append({**d["avis"][0], "jugement": "2026-12-18", "publie": "2026-12-24", "reference": "2026/150005"})
    d["avis"] = d["avis"][1:]
    texte = fiche(depot, d)
    assert "c'est-à-dire retirée" not in texte and "Encore 107 jours" in texte
    assert "Publié le 24 décembre 2026" in liste(depot) and "Nouveau" in liste(depot)


# --- Écriture -----------------------------------------------------------------

def test_dossier_disparu_supprime(depot):
    autre = fictif(bce="0999.000.202", nom="AUTRE")
    construire(depot, [fictif(), autre])
    assert len(fiches(depot)) == 2
    construire(depot, [autre])
    assert list(fiches(depot)) == ["autre-0999000202.md"]


def test_dossier_ancien_retire(depot):
    construire(depot, [fictif(), fictif(bce="0999.000.202", nom="AUTRE")], "2028-04-15")
    assert fiches(depot) == {}


def test_page_racheter_inchangee_hors_marqueurs(depot):
    page = depot / RACHETER
    page.write_bytes(page.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    avant = page.read_bytes().decode()
    dossiers = []
    for i in range(1, 5):
        d = fictif(bce=f"0999.000.10{i}", nom=f"SOCIETE {i}")
        d["avis"][0]["publie"] = f"2026-12-2{i}"
        dossiers.append(d)
    assert construire(depot, dossiers) == 0
    apres = page.read_bytes().decode()
    assert apres.split(DEBUT)[0] == avant.split(DEBUT)[0] and apres.split(FIN)[1] == avant.split(FIN)[1]
    assert "\n" not in apres.replace("\r\n", "")
    encart = apres.split(DEBUT)[1].split(FIN)[0]
    assert re.findall(r"Societe (\d)", encart) == ["4", "3", "2"]
    assert "4 dossiers ouverts" in encart and 'href="../../reprises/societe-4-0999000104/"' in encart


def test_donnees_absentes_rien_ne_change(depot, capsys):
    ancienne = depot / "docs/reprises/ancienne-0999000101.md"
    ancienne.write_text("x", encoding="utf-8")
    avant = {p: p.read_bytes() for p in depot.rglob("*") if p.is_file()}
    assert build_reprises.main([], repo_root=depot) == 2
    (depot / "data/reprises").mkdir(parents=True)
    assert build_reprises.main([], repo_root=depot) == 2
    assert avant == {p: p.read_bytes() for p in depot.rglob("*") if p.is_file()}
    assert "Traceback" not in capsys.readouterr().err


def test_marqueurs_absents_rien_ne_change(depot):
    (depot / RACHETER).write_text("# Racheter\n", encoding="utf-8")
    assert construire(depot, [fictif()]) == 2
    assert fiches(depot) == {}


def test_vider_rend_les_pages_commitees(depot):
    rel = ("docs/reprises/README.md", RACHETER)
    for page in rel:  # les vraies pages, telles qu'elles sont commitées
        (depot / page).write_bytes((Path(__file__).resolve().parents[2] / page).read_bytes())
    avant = [(depot / page).read_bytes() for page in rel]
    assert construire(depot, [fictif()]) == 0
    assert fiches(depot) and [(depot / page).read_bytes() for page in rel] != avant
    assert build_reprises.main(["--vider", "--check"], repo_root=depot) == 1
    assert build_reprises.main(["--vider"], repo_root=depot) == 0
    assert fiches(depot) == {} and [(depot / page).read_bytes() for page in rel] == avant
    assert build_reprises.main(["--vider", "--check"], repo_root=depot) == 0


def test_check_n_ecrit_rien(depot):
    assert construire(depot, [fictif()], "2026-12-28", "--check") == 1
    assert fiches(depot) == {}
    construire(depot, [fictif()])
    assert construire(depot, [fictif()], "2026-12-28", "--check") == 0


def test_dossier_mal_forme_ignore(depot, capsys):
    casse_ = fictif(bce="0999.000.202", nom="CASSEE")
    casse_["avis"][0]["publie"] = "pas une date"
    assert construire(depot, [fictif(), casse_]) == 0
    assert list(fiches(depot)) == ["imprimerie-verrier-0999000101.md"]
    assert "Cassee" not in liste(depot)
    erreurs = capsys.readouterr().err
    assert "0999000202" in erreurs and "CASSEE" not in erreurs


@pytest.mark.parametrize("champ, valeur", [("etp", 1e30), ("etp", 10**400), ("bilan", 10**400), ("bilan", 1e300)],
                         ids=["etp-1e30", "etp-entier", "bilan-entier", "bilan-1e300"])
def test_nombre_demesure_ecarte_le_seul_dossier(depot, champ, valeur):
    casse_ = fictif(bce="0999.000.202", nom="CASSEE")
    casse_["comptes"]["exercices"][0][champ] = valeur
    assert construire(depot, [fictif(), casse_]) == 0
    assert list(fiches(depot)) == ["imprimerie-verrier-0999000101.md"]


@pytest.mark.parametrize("date_", ["20261201", "2026-W49-2"])
@pytest.mark.parametrize("chemin", [
    ("avis", 0, "publie"), ("avis", 0, "jugement"), ("avis", 0, "echeance"),
    ("comptes", "consulte"), ("comptes", "exercices", 0, "fin"), ("web", "consulte")])
def test_date_iso_non_canonique_ecarte_le_dossier(depot, chemin, date_):
    # Python la lit, le navigateur non : la durée ne serait plus jamais recalculée.
    casse_ = fictif(bce="0999.000.202", nom="CASSEE")
    cible = casse_
    for cle in chemin[:-1]:
        cible = cible[cle]
    cible[chemin[-1]] = date_
    assert construire(depot, [fictif(), casse_]) == 0
    assert list(fiches(depot)) == ["imprimerie-verrier-0999000101.md"]


def test_ne_modifie_pas_les_dossiers():
    d = fictif()
    avant = deepcopy(d)
    constats(d, JOUR), manques(d), adresse_fiche(d)
    assert json.dumps(d) == json.dumps(avant)


# --- Présentation -------------------------------------------------------------

@pytest.mark.parametrize("texte, genre, attendu", [
    ("DELIBARN WOMMELGEM", "societe", "Delibarn Wommelgem"),
    ("GPS GLOBAL PROPERTIES SERVICES", "societe", "GPS Global Properties Services"),
    ("FBOE", "societe", "FBOE"),
    ("LE JARDIN DE BELLECOURT", "societe", "Le Jardin de Bellecourt"),
    ("Cabinet d’Etude & Partners", "societe", "Cabinet d’Etude & Partners"),
    ("ALLE-SUR-SEMOIS", "lieu", "Alle-sur-Semois"),
    ("LA HULPE", "lieu", "La Hulpe"),
    ("ANTOON VAN DER PLUYMSTRAAT 1", "lieu", "Antoon van der Pluymstraat 1"),
    ("RUE DU CHARNOIS 15/A", "lieu", "Rue du Charnois 15/A"),
    ("RUE DE SEDAN,92", "lieu", "Rue de Sedan, 92"),
    ("BERNARD DE MEYER", "personne", "Bernard De Meyer"),
    ("Matthias GESQUIERE", "personne", "Matthias Gesquiere"),
    ("PIERRE-EMMANUEL CORNIL", "personne", "Pierre-Emmanuel Cornil"),
])
def test_casse(texte, genre, attendu):
    assert casse(texte, genre) == attendu


@pytest.mark.parametrize("fin, intitule, cause, phrase", [
    ("fin_faillite", "Fin de la procédure : faillite", "faillite du 24 décembre 2026", "déclarée en faillite"),
    ("fin_dissolution", "Fin de la procédure : dissolution", "dissolution du 24 décembre 2026", "par la dissolution"),
    ("fin_cloture", "Clôture anticipée de la procédure", "clôture anticipée du 24 décembre 2026",
     "La procédure a été clôturée avant son terme. L'avis ne dit pas ce que devient la société."),
    ("fin_inedite", "Fin de la procédure", "jugement du 24 décembre 2026", "La procédure a pris fin."),
])
def test_chaque_fin_a_sa_phrase(fin, intitule, cause, phrase):
    d = fictif()
    d["avis"].append({**d["avis"][0], "type": fin, "publie": "2026-12-27", "page": 70002, "reference": "2026/150002",
                      "jugement": "2026-12-24", "echeance": None})
    texte = pages.fiche(d, JOUR, None)
    assert all(attendu in texte for attendu in (f"<b>{intitule}</b>", f"<small>{cause}</small>", phrase))
    assert "Procédure terminée" in texte
    assert "Le délai fixé par le praticien" not in texte
    for autre in {"faillite", "dissolution"} - {fin.removeprefix("fin_")}:
        assert autre not in texte


# --- Banque-Carrefour -----------------------------------------------------------

def registre(**champs):
    return {"statut": "ok", "consulte": "2026-12-27", "situation": "2026-12-26", "creation": "1999-03-01",
            "version": "2025", "noms": ["PRESSE VERTE"], "sites": ["http://www.exemple.be", "https://atelier.example/"],
            "activites": [{"code": "43320", "libelle": "Travaux de menuiserie", "principale": True},
                          {"code": "46731", "libelle": "Commerce de gros de bois", "principale": False}],
            "etablissements": [{"nom": "Atelier", "rue": "Rue Neuve 5", "cp": "4000", "commune": "Liège"}], **champs}


DECLARE = "D'après la Banque-Carrefour des Entreprises"


def test_registre_affiche_avec_sa_source_et_sa_date(depot):
    d = fictif(registre=registre())
    texte = fiche(depot, d)
    section = html.unescape(bloc(texte, DECLARE))
    for attendu in ("1er mars 1999", "PRESSE VERTE", "Travaux de menuiserie (NACE\u00a043.320)", "Commerce de gros de bois",
                    "Atelier, Rue Neuve 5, 4000 Liège", 'href="http://www.exemple.be"', ">atelier.example</a>",
                    "Source : Banque-Carrefour des Entreprises, situation au 26 décembre 2026"):
        assert attendu in section, attendu
    assert "Banque-Carrefour" in texte.split('class="ifa-rep-pied"')[1]
    # Le code de la BCE l'emporte sur celui des comptes (18120, imprimerie).
    page = liste(depot)
    assert 'data-secteur="Construction"' in page and 'data-division="43"' in page
    assert "PRESSE VERTE" in page.split('data-texte="')[1].split('"')[0]
    assert "Travaux de menuiserie" in page.split('class="ifa-rep-act">')[1].split("</p>")[0]


@pytest.mark.parametrize("valeur", [None, {"statut": "absent", "consulte": "2026-12-27"},
                                    registre(situation=None)])
def test_registre_non_lu_rien_affiche(depot, valeur):
    texte = fiche(depot, fictif(registre=valeur))
    assert DECLARE not in texte and "Banque-Carrefour" not in texte
    assert 'data-division="18"' in liste(depot)


def test_registre_vide_dit_ce_qui_manque(depot):
    d = fictif(registre=registre(creation=None, version=None, noms=[], sites=[], activites=[], etablissements=[]))
    section = bloc(fiche(depot, d), DECLARE)
    assert section.count("non communiqué") == 3 and "aucun nom enregistré" in section
    assert "aucune adresse enregistrée" in section and "Autres activités" not in section


def test_registre_nomenclature_2008_sans_division(depot):
    fiche(depot, fictif(registre=registre(version="2008")))
    assert 'data-secteur="Construction"' in liste(depot) and "data-division" not in liste(depot)


def test_registre_longues_listes_comptees(depot):
    activites = [{"code": f"43{i:03}", "libelle": f"Travail {i}", "principale": i == 0} for i in range(12)]
    lieux = [{"nom": None, "rue": f"Rue {i}", "cp": "4000", "commune": "Liège"} for i in range(11)]
    section = bloc(fiche(depot, fictif(registre=registre(activites=activites, etablissements=lieux))), DECLARE)
    assert "et 3 autres activités" in section and "et 1 autre établissement<" in section


def test_registre_hostile(depot):
    d = fictif(registre=registre(noms=[HOSTILE], sites=["javascript:alert(1)"], etablissements=[
        {"nom": HOSTILE, "rue": HOSTILE, "cp": HOSTILE, "commune": HOSTILE}], activites=[
        {"code": "43320", "libelle": HOSTILE, "principale": True}, {"code": HOSTILE, "libelle": "x", "principale": True}]))
    texte = fiche(depot, d) + liste(depot)
    assert "<script>alert" not in texte and "{{" not in texte and "javascript:" not in texte.replace("&#58;", "§")


def test_registre_date_mal_formee_ecarte_la_fiche(depot):
    assert construire(depot, [fictif(registre=registre(creation="19990301")), fictif(bce="0999.000.002")]) == 0
    assert len(fiches(depot)) == 1


def test_liens_officiels_du_numero_et_des_comptes(depot):
    section = html.unescape(bloc(fiche(depot, fictif()), "L'essentiel"))
    bce = "https://kbopub.economie.fgov.be/kbopub/toonondernemingps.html?lang=fr&ondernemingsnummer=0999000101"
    assert f'<a href="{bce}" target="_blank" rel="noopener">0999.000.101<' in section
    assert ('<dt>Comptes annuels</dt><dd><a href="https://consult.cbso.nbb.be/consult-enterprise/0999000101"'
            in section)


def test_nom_du_praticien_ouvre_un_courriel(depot):
    d = fictif(praticiens=[{"nom": "UN EXEMPLE", "ville": "LIEGE", "courriel": "un@cabinet-x.example"},
                           {"nom": "DEUX", "ville": None}, {"nom": "TROIS", "ville": None, "courriel": "x@y z"}])
    section = html.unescape(bloc(fiche(depot, d), "La procédure"))
    assert "@" not in section  # encodé, contre la collecte
    assert 'data-u="dW4=" data-d="Y2FiaW5ldC14LmV4YW1wbGU="' in section
    assert 'data-objet="Reprise de Imprimerie Verrier SA (0999.000.101)"' in section
    assert ">Un Exemple</a>, à Liege<br>Deux<br>Trois<" in section and section.count("data-ifa-mail") == 1


def test_titre_de_l_encart(depot):
    fiche(depot, fictif())
    assert ">Transferts sous autorité de justice en cours</h2>" in (depot / RACHETER).read_text(encoding="utf-8")


# --- Fichier de données pour l'alerte -----------------------------------------

def alerte(depot):
    return (depot / "docs/reprises/alerte.json").read_text(encoding="utf-8")


def test_alerte_ne_liste_que_les_dossiers_en_cours(stock):
    donnees = json.loads(alerte(stock))
    dossiers = dossiers_des_44_avis()
    ouverts = {bce for bce, d in dossiers.items() if statut(d, JOUR).etat == "en_cours"}
    assert {d["bce"] for d in donnees["dossiers"]} == ouverts and len(ouverts) == 15
    assert (donnees["version"], donnees["construit_le"], donnees["lu_jusqu_au"]) == (1, "2026-12-28", "2026-12-27")
    assert donnees["secteurs"] == list(SECTEURS)
    assert donnees["provinces"] == [
        "Anvers", "Brabant flamand", "Brabant wallon", "Bruxelles", "Flandre occidentale", "Flandre orientale",
        "Hainaut", "Liège", "Limbourg", "Luxembourg", "Namur"]


def test_alerte_dit_la_meme_chose_que_le_site(depot):
    assert construire(depot, [fictif()]) == 0
    (d,) = json.loads(alerte(depot))["dossiers"]
    site = tomllib.loads((Path(__file__).resolve().parents[2] / "zensical.toml").read_text(encoding="utf-8"))
    assert d == {
        "bce": FICTIF, "nom": "Imprimerie Verrier SA", "activite": "Imprimerie et reproduction d’enregistrements",
        "secteur": "Industrie et énergie", "commune": "Herstal", "province": "Liège", "publie": "2026-12-22",
        "echeance": "2027-04-14",
        "fiche": site["project"]["site_url"] + "reprises/imprimerie-verrier-0999000101/",
        "avis": "https://www.ejustice.just.fgov.be/mopdf/2026/12/22_1.pdf#page=12"}
    texte = fiches(depot)["imprimerie-verrier-0999000101.md"]
    assert f"<p>{d['activite']}, à {d['commune']}</p>" in texte
    assert f'data-secteur="{pages.h(d["secteur"])}"' in liste(depot)


def test_alerte_sans_donnee_personnelle(depot):
    d = fictif()
    d["praticiens"][0]["courriel"] = "praticien@exemple.be"
    assert construire(depot, [d]) == 0
    texte = alerte(depot)
    assert "@" not in texte and "praticien" not in texte.lower()


def test_alerte_texte_brut(depot):
    assert construire(depot, [fictif(nom="DUPONT & FILS", activite="Pose de châssis <PVC> & bois")]) == 0
    texte = alerte(depot)
    (d,) = json.loads(texte)["dossiers"]
    assert d["nom"] == "Dupont & Fils SA" and d["activite"] == "Pose de châssis <PVC> & bois"
    assert "&amp;" not in texte and "&#" not in texte and "\\u" not in texte and "châssis" in texte


def test_alerte_champ_inconnu_nul(depot):
    d = fictif(comptes={"statut": "absent"}, web={"statut": "absent"}, activite=None,
               adresse={"rue": None, "cp": None, "commune": None, "province": None})
    enregistrer(depot / "data" / "reprises", {d["bce"]: d}, {})
    assert build_reprises.main(["--today", "2026-12-28"], repo_root=depot) == 0
    donnees = json.loads(alerte(depot))
    assert donnees["lu_jusqu_au"] is None
    assert [donnees["dossiers"][0][c] for c in ("activite", "secteur", "commune", "province")] == [None] * 4


def test_alerte_sans_lien_d_avis_ecartee(depot):
    d = fictif()
    d["avis"][0]["pdf_page"] = None
    donnees = json.loads(pages.alerte([d, fictif(bce="0999.000.202")], JOUR, None))
    assert [x["bce"] for x in donnees["dossiers"]] == ["0999.000.202"]


def test_vider_supprime_alerte_json(depot):
    assert construire(depot, [fictif()]) == 0
    assert build_reprises.main(["--vider"], repo_root=depot) == 0
    assert not (depot / "docs/reprises/alerte.json").exists()
    assert build_reprises.main(["--vider", "--check"], repo_root=depot) == 0


def test_check_signale_alerte_json_perimee(depot, capsys):
    assert construire(depot, [fictif()]) == 0
    fichier = depot / "docs/reprises/alerte.json"
    fichier.write_text("{}\n", encoding="utf-8")
    assert construire(depot, [fictif()], "2026-12-28", "--check") == 1
    assert "1 page(s) à régénérer" in capsys.readouterr().out and alerte(depot) == "{}\n"
    assert build_reprises.main(["--vider"], repo_root=depot) == 0
    fichier.write_text("{}\n", encoding="utf-8")
    assert build_reprises.main(["--vider", "--check"], repo_root=depot) == 1


@pytest.mark.parametrize("close", [False, True])
def test_fiche_renvoie_vers_l_alerte(depot, close):
    d = fictif()
    if close:
        d["avis"].append({**d["avis"][0], "type": "fin_cloture", "publie": "2026-12-24", "jugement": "2026-12-20",
                          "echeance": None})
    assert construire(depot, [d]) == 0
    texte = fiches(depot)["imprimerie-verrier-0999000101.md"]
    assert f"clos: {str(close).lower()}" in texte
    assert '<a href="../../alerte-reprises/" data-rep-alerte>Être prévenu des nouveaux dossiers</a>' in texte
