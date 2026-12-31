"""The release workflow never publishes a package before the packages that it needs."""

import re
import tomllib
from itertools import pairwise

from repo_files import ROOT

WORKFLOW = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
# Text, not YAML: the project has no YAML reader, and this form is easy to keep.
JOBS = dict(re.findall(r"^  (\w+):\n(.*?)(?=^  \w+:\n|\Z)", WORKFLOW, re.MULTILINE | re.DOTALL))
STAGES = {
    job: re.split(r",\s*", found[1])
    for job, text in JOBS.items()
    if (found := re.search(r"^ +package: \[(.*)\]$", text, re.MULTILINE))
}
NEEDS = {
    project["name"]: {re.split(r"[^\w-]", line)[0] for line in project["dependencies"]}
    for path in (ROOT / "packages").glob("*/pyproject.toml")
    for project in [tomllib.loads(path.read_text(encoding="utf-8"))["project"]]
}


def test_every_package_is_published_once():
    published = [package for stage in STAGES.values() for package in stage]
    assert sorted(published) == sorted(NEEDS)


def test_build_waits_for_native_wheels_from_both_runners():
    assert "\n    needs: native\n" in f"\n{JOBS['build']}"
    assert "\n        os: [ubuntu-latest, ubuntu-24.04-arm]\n" in JOBS["native"]
    assert "\n    runs-on: ${{ matrix.os }}\n" in JOBS["native"]
    assert "\n    permissions: {}\n" in JOBS["native"]
    assert "id-token" not in JOBS["native"]


def test_each_stage_waits_for_the_one_before():
    chain = ["build", *STAGES]
    for before, job in pairwise(chain):
        assert f"\n    needs: {before}\n" in f"\n{JOBS[job]}"


def test_a_package_comes_after_everything_that_it_needs():
    done: set[str] = set()
    for stage in STAGES.values():
        for package in stage:
            assert {name for name in NEEDS[package] if name in NEEDS} <= done, package
        done.update(stage)


def test_only_the_upload_jobs_can_prove_who_they_are_and_each_waits_for_approval():
    assert {job for job, text in JOBS.items() if "id-token: write" in text} == set(STAGES)
    for job in STAGES:
        assert "\n      name: pypi-${{ matrix.package }}\n" in JOBS[job]
        assert "\n      - run:" not in JOBS[job]
