"""Static checks for the GitHub Actions workflows and Terraform settings.

They guard the rules that matter if someone edits a workflow later: prod only
after dev, a person approves every deploy, no stored AWS keys, apply runs only
a reviewed plan, and every Docker image is built in CI.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows"
TF = ROOT / "infra" / "terraform"


def load(name: str) -> dict:
    data = yaml.safe_load((WF / name).read_text())
    # PyYAML reads the key "on" as True.
    data["on"] = data.pop(True, data.get("on"))
    return data


def test_deploy_goes_dev_then_prod_through_environments():
    jobs = load("deploy.yml")["jobs"]
    assert jobs["deploy-dev"]["with"]["environment"] == "dev"
    assert jobs["deploy-prod"]["with"]["environment"] == "prod"
    assert jobs["deploy-prod"]["needs"] == "deploy-dev"
    assert jobs["deploy-dev"]["needs"] == "package"
    for job in ("deploy-dev", "deploy-prod"):
        assert jobs[job]["uses"] == "./.github/workflows/terraform-apply.yml"


def test_deploy_only_runs_after_ci_passed_on_main():
    wf = load("deploy.yml")
    assert wf["on"]["workflow_run"] == {
        "workflows": ["ci"],
        "types": ["completed"],
        "branches": ["main"],
    }
    assert "conclusion == 'success'" in wf["jobs"]["package"]["if"]
    assert wf["concurrency"]["cancel-in-progress"] is False


def test_apply_job_waits_for_environment_approval_and_uses_oidc():
    job = load("terraform-apply.yml")["jobs"]["apply"]
    # The environment is what holds the required reviewers.
    assert job["environment"] == "${{ inputs.environment }}"
    assert job["permissions"]["id-token"] == "write"
    creds = next(s for s in job["steps"] if "configure-aws-credentials" in s.get("uses", ""))
    assert set(creds["with"]) == {"role-to-assume", "aws-region"}


def test_apply_runs_only_the_saved_plan():
    steps = load("terraform-apply.yml")["jobs"]["apply"]["steps"]
    runs = "\n".join(s.get("run", "") for s in steps)
    assert '-out="$ENV.tfplan"' in runs
    assert 'terraform apply -input=false -no-color "$ENV.tfplan"' in runs
    assert "-auto-approve" not in runs


def test_no_static_cloud_keys_in_workflows():
    for path in WF.glob("*.yml"):
        text = path.read_text()
        assert "aws-access-key-id" not in text, path.name
        assert not re.search(r"secrets\.AWS_", text), path.name


def test_ci_builds_every_image_in_compose():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    services = compose["services"]
    # Several services share one image (the three Airflow services), so compare images.
    images = {svc["image"] for svc in services.values() if "build" in svc}
    matrix = load("ci.yml")["jobs"]["images"]["strategy"]["matrix"]["service"]
    assert {services[name]["image"] for name in matrix} == images
    assert len(matrix) == len(images)  # no image built twice


def test_ci_checks_terraform_and_scans_it():
    runs = "\n".join(s.get("run", "") for s in load("ci.yml")["jobs"]["terraform"]["steps"])
    assert "make tf-check" in runs and "make tf-scan" in runs and "make lambda-zip" in runs


def test_terraform_version_is_the_same_everywhere():
    versions = set(
        re.findall(r"terraform_version: ([\d.]+)", "".join(p.read_text() for p in WF.glob("*.yml")))
    )
    assert versions == {"1.17.2"}


def test_dev_and_prod_set_the_same_variables():
    def keys(env: str) -> set[str]:
        text = (TF / "envs" / f"{env}.tfvars").read_text()
        return set(re.findall(r"^(\w+)\s*=", text, flags=re.MULTILINE))

    assert keys("dev") == keys("prod")
    declared = set(re.findall(r'variable "(\w+)"', (TF / "variables.tf").read_text()))
    assert keys("prod") <= declared


def test_backend_files_use_separate_state_and_locking():
    for env in ("dev", "prod"):
        text = (TF / "envs" / f"{env}.backend.hcl").read_text()
        assert f'key          = "spendguard/{env}/terraform.tfstate"' in text
        assert "use_lockfile = true" in text and "encrypt      = true" in text


def test_accepted_scan_findings_have_reasons():
    for path in TF.rglob("*.tf"):
        for line in path.read_text().splitlines():
            if "checkov:skip=" in line:
                reason = line.split("checkov:skip=", 1)[1].split(":", 1)
                assert len(reason) == 2 and len(reason[1].strip()) > 20, f"{path}: {line}"
