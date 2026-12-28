# -*- coding: utf-8 -*-
"""Exécution sur GitHub : ce qui peut se vérifier à la lecture des deux workflows."""
import re
from pathlib import Path

import yaml

DOSSIER = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def charger(nom):
    flux = yaml.safe_load((DOSSIER / nom).read_text(encoding="utf-8"))
    flux["on"] = flux.pop(True)  # PyYAML lit la clé « on » comme un booléen
    return flux


def etapes(flux):
    return [e for job in flux["jobs"].values() for e in job["steps"]]


def scripts(flux):
    return [e["run"] for e in etapes(flux) if "run" in e]


def test_declencheurs():
    on = charger("reprises.yml")["on"]
    assert on["schedule"] == [{"cron": "0 2 * * 1"}]
    assert set(on["workflow_dispatch"]["inputs"]) == {"du", "max_recherches"}
    assert not any(i.get("required") for i in on["workflow_dispatch"]["inputs"].values())
    assert on["push"]["branches"] == ["reprises"]
    assert set(on["push"]["paths"]) == {
        "scripts/reprises/**", "scripts/maj_reprises.py", ".github/workflows/reprises.yml"}


def test_un_essai_par_push_ne_peut_rien_ecrire():
    flux = charger("reprises.yml")
    assert flux["permissions"] == {"contents": "read"}
    essai, maj = flux["jobs"]["essai"], flux["jobs"]["maj"]
    assert "permissions" not in essai and "if" not in essai
    assert maj["permissions"] == {"contents": "write"}
    assert maj["if"] == "github.event_name != 'push'"
    assert maj["needs"] == "essai"
    assert maj["concurrency"] == {"group": "reprises", "cancel-in-progress": False}
    assert essai["timeout-minutes"] == 60 and maj["timeout-minutes"] == 180


def test_un_seul_push_vers_la_branche_des_donnees():
    pousses = [ligne for s in scripts(charger("reprises.yml"))
               for ligne in s.replace("\\\n", " ").splitlines() if re.search(r"\bgit\b.* push ", ligne)]
    assert len(pousses) == 1
    assert "HEAD:refs/heads/donnees-reprises" in pousses[0]
    assert '--force-with-lease="refs/heads/donnees-reprises:$LU"' in pousses[0]
    assert not re.search(r"\s(--force|-f)\s", pousses[0])


def test_secrets_reserves_a_la_mise_a_jour():
    flux = charger("reprises.yml")
    avec = [e for e in etapes(flux) if "secrets." in str(e)]
    assert len(avec) == 1 and "scripts/maj_reprises.py" in avec[0]["run"]
    assert set(avec[0]["env"]) >= {"BNB_CLE", "ANTHROPIC_API_KEY", "LETTERMINT_TOKEN",
                                   "RECAP_DE", "RECAP_A", "REPRISES_EXCLUSIONS"}
    assert "secrets." not in str({k: v for k, v in flux.items() if k != "jobs"})
    assert all("env" not in job for job in flux["jobs"].values())
    # Le jeton du job ne va qu'à l'étape qui pousse.
    jeton = [e for e in etapes(flux) if "github.token" in str(e)]
    assert len(jeton) == 1 and " push " in jeton[0]["run"]


def test_journaux_et_saisies():
    flux = charger("reprises.yml")
    assert not any("${{" in s for s in scripts(flux))
    assert not any("--recap" in s for s in scripts(flux))
    assert not any("upload" in e.get("uses", "") or "GITHUB_STEP_SUMMARY" in str(e) for e in etapes(flux))
    checkouts = [e for e in etapes(flux) if e.get("uses", "").startswith("actions/checkout")]
    assert checkouts and all(e["with"]["persist-credentials"] is False for e in checkouts)
    assert "continue-on-error" not in (DOSSIER / "reprises.yml").read_text(encoding="utf-8")


def etape(flux, job, nom):
    return next(e for e in flux["jobs"][job]["steps"] if e.get("name") == nom)


def test_les_tests_n_affichent_aucun_nom():
    run = etape(charger("reprises.yml"), "essai", "Tests")["run"]
    assert run.split() == ("python -m pytest tests/reprises -q --tb=no -rN --show-capture=no "
                           "-p no:warnings").split()


def test_controle_de_lecture_hors_horaire():
    lecture = etape(charger("reprises.yml"), "essai", "Lire le Moniteur du 13/10/2026")
    assert lecture["if"] == "github.event_name != 'schedule'"
    # Un PDF tronqué est un accès en échec, retenté, et non une lecture différente.
    boucle, suite = lecture["run"].split("if refus:")
    assert "moniteur._verifier_pdf(contenu)" in boucle and "except ValueError" in boucle
    assert "_verifier_pdf" not in suite


def test_le_commit_remplace_n_est_jamais_affiche():
    flux = charger("reprises.yml")
    for e in etapes(flux):
        assert "LU" not in e.get("env", {}) and "steps.donnees" not in str(e)
    lecture = etape(flux, "maj", "Lire la branche des données")["run"]
    assert 'printf \'%s\' "$lu" > "$RUNNER_TEMP/lu"' in lecture and "GITHUB_OUTPUT" not in lecture
    publication = etape(flux, "maj", "Publier les données")["run"]
    # Fichier absent : échec, jamais pris pour une branche absente (fichier vide).
    assert publication.index('if [ ! -f "$RUNNER_TEMP/lu" ]') < publication.index(" push ")
    assert "> \"$journal\" 2>&1" in publication and "[0-9a-f]{7,}" in publication
    assert "récapitulatif déjà envoyé ne s’applique pas" in publication


def test_seuls_les_codes_0_et_3_publient():
    flux = charger("reprises.yml")
    pas = flux["jobs"]["maj"]["steps"]
    maj = etape(flux, "maj", "Mettre à jour les dossiers")
    publication = etape(flux, "maj", "Publier les données")
    signal = pas[-1]
    assert 'if [ "$code" != 0 ] && [ "$code" != 3 ]; then' in maj["run"]
    assert maj["run"].rstrip().endswith("exit 1\nfi")
    # Sans « if », l'étape ne s'exécute que si les précédentes ont réussi.
    assert "if" not in publication and pas.index(maj) < pas.index(publication) < pas.index(signal)
    assert signal["if"] == "steps.maj.outputs.code == '3'"
    assert signal["run"].rstrip().endswith("exit 1")


def test_le_site_est_construit_avec_les_donnees():
    flux = charger("deploy.yml")
    build = flux["jobs"]["build"]["steps"]
    donnees = [e for e in build if e.get("with", {}).get("ref") == "donnees-reprises"]
    assert [e["with"]["path"] for e in donnees] == ["data/reprises"]
    # Le premier checkout nettoie l'espace de travail : les données viennent après.
    assert build.index(donnees[0]) == 1
    commandes = "\n".join(scripts(flux))
    assert commandes.index("build_reprises.py") < commandes.index("build_sitemap.py")
    assert "continue-on-error" not in (DOSSIER / "deploy.yml").read_text(encoding="utf-8")
