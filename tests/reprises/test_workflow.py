# -*- coding: utf-8 -*-
"""Exécution sur GitHub : ce qui peut se vérifier à la lecture des deux workflows."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

DOSSIER = Path(__file__).resolve().parents[2] / ".github" / "workflows"


# Sous Windows, le « bash » du PATH peut être celui de WSL, sans distribution : celui de Git sert d'abord.
GIT_BASH = Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe"
BASH = str(GIT_BASH) if os.name == "nt" and GIT_BASH.is_file() else shutil.which("bash")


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
    assert on["schedule"] == [{"cron": "0 14 * * 6"}]
    assert set(on["workflow_dispatch"]["inputs"]) == {"du", "passer", "max_recherches"}
    assert not any(i.get("required") for i in on["workflow_dispatch"]["inputs"].values())
    assert "push" not in on


def executer(run, faux, **env):
    """Lance le script d'une étape comme GitHub (« bash -e »), les programmes étant remplacés par `faux`."""
    if not BASH:
        pytest.skip("bash absent")
    return subprocess.run([BASH, "-e", "-c", faux + "\n" + run], capture_output=True, encoding="utf-8",
                          env={**os.environ, **env})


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
    assert set(avec[0]["env"]) >= {"MONITEUR_JETON", "BNB_CLE", "BCE_UTILISATEUR", "BCE_MOT_DE_PASSE", "ANTHROPIC_API_KEY", "LETTERMINT_TOKEN",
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
    [commande] = [ligne for ligne in run.splitlines() if "pytest" in ligne]
    assert commande.split() == ('python -m pytest tests/reprises "${options[@]}" -q --tb=no -rN '
                                "--show-capture=no -p no:warnings").split()


@pytest.mark.parametrize("evenement, attendu", [
    ("schedule", "--ignore=tests/reprises/test_pages.py --ignore=tests/reprises/test_workflow.py"),
    ("push", ""), ("workflow_dispatch", "")])
def test_le_samedi_seuls_les_tests_de_la_collecte(evenement, attendu):
    """Un essai de mise en page ou de workflow en échec ne doit pas arrêter la collecte."""
    sortie = executer(etape(charger("reprises.yml"), "essai", "Tests")["run"],
                      'python() { echo "$@"; }', GITHUB_EVENT_NAME=evenement)
    assert sortie.returncode == 0
    assert sortie.stdout.split() == ("-m pytest tests/reprises " + attendu + " -q --tb=no -rN --show-capture=no "
                                     "-p no:warnings").split()


@pytest.mark.parametrize("passer, options", [
    ("", []), ("2026-05-07", ["--passer=2026-05-07"]),
    ("2026-05-07, 2026-05-08", ["--passer=2026-05-07", "--passer=2026-05-08"]), ("* $(id)", ["--passer=*", "--passer=$(id)"])])
def test_jours_a_passer_transmis_un_par_un(passer, options, tmp_path):
    sortie_github = tmp_path / "sortie"
    sortie = executer(etape(charger("reprises.yml"), "maj", "Mettre à jour les dossiers")["run"],
                      'python() { printf "%s\\n" "$@"; return 3; }',
                      DU="", MAX_RECHERCHES="", PASSER=passer, GITHUB_OUTPUT=sortie_github.as_posix())
    assert sortie.returncode == 0 and sortie.stdout.split("\n")[1:-1] == options
    assert sortie_github.read_text(encoding="utf-8") == "code=3\n"


def test_la_construction_n_imprime_aucune_adresse(tmp_path):
    run = etape(charger("deploy.yml"), "build", "Build site")["run"]
    bavard = ("echo '/reprises/exemple-0999000101/'; echo 'docs/reprises/exemple.md: souci'; "
              "echo 'numéro 0999.000.101'; echo 'erreur ordinaire' >&2; ")
    reussite = executer(run, f"zensical() {{ {bavard} }}", RUNNER_TEMP=tmp_path.as_posix())
    assert (reussite.returncode, reussite.stdout, reussite.stderr) == (0, "", "")
    echec = executer(run, f"zensical() {{ {bavard} return 7; }}", RUNNER_TEMP=tmp_path.as_posix())
    assert echec.returncode == 7 and "erreur ordinaire" in echec.stdout and "::error::" in echec.stdout
    assert "exemple" not in echec.stdout + echec.stderr and "0999" not in echec.stdout + echec.stderr
    muet = executer(run, "zensical() { echo reprises/exemple; return 1; }", RUNNER_TEMP=tmp_path.as_posix())
    assert muet.returncode == 1 and "exemple" not in muet.stdout


def test_l_archive_du_site_n_enumere_pas_ses_fichiers(tmp_path):
    flux = charger("deploy.yml")
    # upload-pages-artifact liste chaque fichier (tar -v) : l'archive est faite ici, puis déposée sous le même nom.
    assert not any("upload-pages-artifact" in e.get("uses", "") for e in etapes(flux))
    depot = next(e for e in etapes(flux) if e.get("uses", "").startswith("actions/upload-artifact@"))
    assert depot["with"] == {"name": "github-pages", "path": "${{ runner.temp }}/artifact.tar",
                             "retention-days": 1, "if-no-files-found": "error"}
    archive = etape(flux, "build", "Archiver le site")["run"]
    assert re.search(r"-cf \"\$RUNNER_TEMP/artifact.tar\"", archive) and "v" not in re.findall(r" -(\w+) ", archive)[0]


def test_controle_de_lecture_hors_horaire():
    lecture = etape(charger("reprises.yml"), "essai", "Lire le Moniteur du 13/10/2026")
    assert lecture["if"] == "github.event_name != 'schedule'"
    # Un PDF tronqué est un accès en échec, retenté, et non une lecture différente.
    boucle, suite = lecture["run"].split("if refus:")
    assert "moniteur._verifier_pdf(contenu)" in boucle and "except ValueError" in boucle
    assert "_verifier_pdf" not in suite
    # Un refus d'accès avertit sans bloquer : la mise à jour a le relais.
    refus = suite.split("try:")[0]
    assert "::warning::ACCÈS REFUSÉ" in refus and "sys.exit(0)" in refus and "echec(" not in refus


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
    assert commandes.index("build_reprises.py") < commandes.index("build_sitemap.py --reprises")
    recherches = etape(flux, "build", "Lire les recherches web")
    assert build.index(recherches) == 2 and "data/recherches" in recherches["run"]
    assert "continue-on-error" not in (DOSSIER / "deploy.yml").read_text(encoding="utf-8")


def test_styles_numerotes_entre_construction_et_archive():
    commandes = "\n".join(scripts(charger("deploy.yml")))
    assert commandes.index("zensical build") < commandes.index("scripts/versionner.py") < commandes.index("tar --deref")


def test_le_fichier_de_l_alerte_reste_hors_du_depot():
    # Il porte des noms de sociétés et le dépôt est public.
    racine = Path(__file__).resolve().parents[2]
    assert subprocess.run(["git", "check-ignore", "-q", "docs/reprises/alerte.json"], cwd=racine).returncode == 0
