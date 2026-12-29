# -*- coding: utf-8 -*-
"""Page d'inscription à l'alerte : critères identiques à ceux des dossiers, consentement, accès et adresse du relais."""
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from scripts.reprises.bnb import SECTEURS
from scripts.reprises.dossiers import PROVINCES
from tests.reprises.test_workflow import charger, etapes, executer, scripts
from tests.test_nav import _config, _nav_files

DOCS = Path(__file__).resolve().parent.parent / "docs"


def lire(chemin: str) -> str:
    return (DOCS / chemin).read_text(encoding="utf-8")


class Formulaire(HTMLParser):
    """Champs et boutons du formulaire, avec leurs attributs."""

    def __init__(self, texte: str) -> None:
        super().__init__()
        self.champs, self.boutons = [], []
        self.feed(texte)

    def handle_starttag(self, balise, attributs):
        if balise == "input":
            self.champs.append(dict(attributs))
        elif balise == "button":
            self.boutons.append(dict(attributs))

    def nommes(self, nom: str) -> list[dict]:
        return [c for c in self.champs if c.get("name") == nom]


def formulaire() -> Formulaire:
    return Formulaire(lire("alerte-reprises.md"))


def test_les_cases_sont_les_secteurs_et_les_provinces_des_dossiers():
    f = formulaire()
    provinces = {nom for _, nom in PROVINCES}
    assert [c["value"] for c in f.nommes("secteur")] == list(SECTEURS)
    valeurs = [c["value"] for c in f.nommes("province")]
    assert len(valeurs) == len(provinces) == 11 and set(valeurs) == provinces


def test_chaque_case_affiche_sa_valeur():
    cases = re.findall(r'name="(?:secteur|province)" value="([^"]*)"><span>([^<]*)</span>', lire("alerte-reprises.md"))
    assert len(cases) == len(SECTEURS) + 11
    assert all(valeur == texte for valeur, texte in cases)


def test_aucune_case_cochee_d_avance():
    f = formulaire()
    (accord,) = f.nommes("consentement")
    assert accord["type"] == "checkbox" and "required" in accord
    assert not any("checked" in c for c in f.champs)
    assert "<span>J'accepte de recevoir cette lettre par courriel.</span></label>" in lire("alerte-reprises.md")
    assert 'href="../a-propos/#alerte"' in lire("alerte-reprises.md")


def test_sans_javascript_rien_ne_part():
    """Un envoi sans script mettrait l'adresse électronique dans celle de la page."""
    (bouton,) = formulaire().boutons
    assert "disabled" in bouton and "<noscript>" in lire("alerte-reprises.md")


def test_champ_piege_vide_et_hors_du_clavier():
    (piege,) = formulaire().nommes("website")
    assert piege["tabindex"] == "-1" and piege["aria-hidden"] == "true" and not piege.get("value")


def test_hors_menu():
    assert "alerte-reprises.md" not in _nav_files(_config()["project"]["nav"])


def test_lien_sous_la_liste():
    apres = lire("reprises/README.md").split("<!-- reprises:auto:end -->")[1]
    assert "Recevoir les nouveaux dossiers" in apres
    assert re.search(r'<a [^>]*href="\.\./alerte-reprises/"[^>]*data-rep-alerte', apres)


def test_exemple_sans_lien_et_annonce_fictif():
    exemple = lire("alerte-reprises.md").split('class="ifa-rep-mail"')[1].split("<!-- fin de l'exemple -->")[0]
    assert "<a " not in exemple and "fictives" in lire("alerte-reprises.md")


def test_adresse_du_relais_non_detournable():
    script = lire("javascripts/alerte.js")
    assert '"https://alerte.infoprj.be"' in script
    assert re.search(r"localhost\|127", script) and "location.search" not in script and "innerHTML" not in script


def test_altcha_servi_par_le_site_et_seulement_ici():
    altcha = DOCS / "assets" / "altcha"
    assert "altcha 2.3.0" in (altcha / "altcha.min.js").read_text(encoding="utf-8")[:200]
    assert "MIT License" in (altcha / "LICENSE.txt").read_text(encoding="utf-8")
    scripts = _config()["project"]["extra_javascript"]
    assert "javascripts/alerte.js" in scripts and not any("altcha" in s for s in scripts)


def test_vie_privee_dans_la_section_du_lien_du_formulaire():
    section = lire("a-propos.md").split("{ #alerte }")[1].split("\n## ")[0]
    assert "@" not in section and "personne d'autre" not in section
    for mot in ("LF AVOCATS SRL", "les alertes qui vous ont été envoyées", "30 jours", "celles de l'hébergeur comprises, après **30 jours**", "14 jours",
                "Lettermint", "adresses bloquées", "Hostinger", "messagerie d'Avroy Avocats"):
        assert mot in section, mot


def test_vie_privee_preuve_du_consentement_et_denomination():
    section = lire("a-propos.md").split("{ #alerte }")[1].split("\n## ")[0]
    assert "LF AVOCATS SRL, dont la dénomination commerciale est Avroy Avocats" in section
    assert "cabinet Avroy" not in section
    for mot in ("**3 mois**", "empreinte de votre adresse", "pas une donnée anonyme", "la version du texte",
                "le motif de la fin", "jamais confirmée", "article 7, § 1er", "article 6, § 1er, f", "article XII.13"):
        assert mot in section, mot


def test_pied_de_l_exemple_identique_au_vrai_courriel():
    pied = lire("alerte-reprises.md").split('class="ifa-rep-mail__p"')[1].split("<!-- fin de l'exemple -->")[0]
    assert ("LF AVOCATS SRL (dénomination commerciale : Avroy Avocats), avenue Constantin de Gerlache 41, 4000 Liège. Vous recevez ce courriel parce que vous "
            "vous êtes inscrit à l'alerte d'infoprj.be.") in pied


def test_chapeau_renvoie_au_transfert_sous_autorite_de_justice():
    chapeau = lire("alerte-reprises.md").split('class="ifa-rep-chapeau">')[1].split("</div>")[0]
    assert ('seulement si une nouvelle entreprise en <a href="../comprendre/racheter-une-entreprise-en-difficulte/">'
            "transfert sous autorité de justice</a> correspond à vos critères.") in chapeau
    assert (DOCS / "comprendre" / "racheter-une-entreprise-en-difficulte.md").is_file()


def test_message_de_succes_le_meme_pour_tous():
    message = lire("alerte-reprises.md").split('class="ifa-contact__ok"')[1].split(">", 1)[1].split("</p>")[0].replace("&nbsp;", " ")
    assert ("Regardez votre boîte de réception, et vos indésirables : un courriel vous demande de confirmer votre "
            "inscription. Vous ne recevez rien ? Vous êtes peut-être déjà inscrit avec ces critères. Sinon, "
            "réessayez demain.") in " ".join(message.split())


def test_exemple_presente_comme_le_vrai_courriel():
    exemple = lire("alerte-reprises.md").split('class="ifa-rep-mail"')[1].split("<!-- fin de l'exemple -->")[0]
    texte = [" ".join(t.split()) for t in re.sub(r"<[^>]+>", "\n", exemple).replace("&nbsp;", " ").split("\n")]
    texte = [t for t in texte if t]
    debut = texte.index("Menuiserie Exemple SRL")
    assert texte[debut - 2] == "Bonjour,"
    assert texte[debut + 1:debut + 6] == [
        "Fabrication de portes et de fenêtres en bois", "Herstal (Liège)", "Sursis jusqu'au 15 avril 2027",
        "Voir la fiche", "Lire l'avis au Moniteur belge"]
    assert "<b>" not in exemple.split('class="ifa-rep-mail__c"')[1]
    pied = exemple.split('class="ifa-rep-mail__p"')[1]
    reperes = ["Modifier mes critères", "Me désinscrire", "Seul le texte publié au Moniteur belge fait foi.",
               "LF AVOCATS SRL (dénomination commerciale : Avroy Avocats),", "Numéro d'entreprise : 0745.693.438. Contact :",
               "Vos droits et l'usage de votre adresse :", "https://infoprj.be/a-propos/#alerte"]
    positions = [pied.index(r) for r in reperes]
    assert positions == sorted(positions)
    assert "info@avroy" not in exemple  # pas d'adresse à moissonner dans la page


def test_controle_du_relais_horaires_permissions_et_adresse():
    flux = charger("alerte-etat.yml")
    assert flux["name"] == "Contrôle de l'alerte par courriel"
    assert flux["on"]["schedule"] == [{"cron": "0 12 * * 1,2"}]
    assert set(flux["on"]) == {"schedule", "workflow_dispatch"}
    assert flux["permissions"] == {}
    assert set(flux["jobs"]) == {"etat", "verdict"} and flux["jobs"]["verdict"]["needs"] == "etat"
    for job in flux["jobs"].values():
        assert "permissions" not in job and job["timeout-minutes"] <= 10
    releve = flux["jobs"]["etat"]
    assert releve["strategy"]["fail-fast"] is False
    assert releve["outputs"] == {f"m{n}": f"${{{{ steps.releve.outputs.m{n} }}}}" for n in releve["strategy"]["matrix"]["machine"]}
    assert not any("uses" in e for e in etapes(flux))
    texte = str(flux)
    assert "https://alerte.infoprj.be/etat" in texte and "secrets" not in texte and "--max-time" in texte


@pytest.mark.parametrize("reponses, reussi", [("200", True), ("000 503 200", True), ("503 503 503", False),
                                              ("301 204 000", False)])
def test_controle_du_relais_note_un_200_seulement(reponses, reussi, tmp_path):
    releve, _ = scripts(charger("alerte-etat.yml"))
    liste, sortie = tmp_path / "codes", tmp_path / "sortie"
    liste.write_text("\n".join(reponses.split()) + "\n", encoding="utf-8", newline="\n")
    sortie.write_text("", encoding="utf-8")
    faux = ("curl() { code=$(head -n 1 \"$CODES\"); sed -i 1d \"$CODES\"; printf '%s' \"$code\"; "
            "[ \"$code\" != 000 ]; }\nsleep() { :; }")
    r = executer(releve, faux, CODES=liste.as_posix(), GITHUB_OUTPUT=sortie.as_posix(), MACHINE="2")
    assert r.returncode == 0, r.stdout + r.stderr  # une machine seule ne déclare jamais la panne
    assert sortie.read_text(encoding="utf-8").strip() == ("m2=oui" if reussi else "")
    assert not r.stderr and not any(code in r.stdout for code in reponses.split())


@pytest.mark.parametrize("reponses, reussi", [("oui oui oui oui", True), ("  oui ", True), ("   ", False), ("", False)])
def test_controle_du_relais_echoue_si_aucune_machine_n_a_de_reponse(reponses, reussi):
    _, verdict = scripts(charger("alerte-etat.yml"))
    r = executer(verdict, "", REPONSES=reponses)
    assert (r.returncode == 0) is reussi, r.stdout + r.stderr
    assert ("::error::" in r.stdout) is not reussi
