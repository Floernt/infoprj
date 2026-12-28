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
    assert essai["timeout-minutes"] == maj["timeout-minutes"] == 60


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
