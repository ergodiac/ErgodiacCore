"""The release workflow never publishes a package before the packages that it needs."""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from itertools import pairwise
from pathlib import Path
from textwrap import dedent

import pytest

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


def _pypi_check() -> str:
    steps = re.split(r"^      - ", JOBS["build"], flags=re.MULTILINE)
    position = next(
        index
        for index, step in enumerate(steps)
        if step.startswith("name: Check that this commit has the version that was typed\n")
    )
    step = steps[position + 1]
    assert step.startswith("name: Check that the version is free on PyPI\n")
    assert "          VERSION: ${{ inputs.version }}\n" in step
    return dedent(step.split("        run: |\n", 1)[1])


def test_build_checks_the_version_on_pypi_for_every_package():
    script = _pypi_check()
    packages = re.search(r"^for package in (.*?); do$", script, re.MULTILINE | re.DOTALL)
    assert packages is not None
    assert sorted(shlex.split(packages[1].replace("\\\n", ""))) == sorted(NEEDS)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Runs Bash with an executable curl stub in PATH"
)
@pytest.mark.parametrize(
    ("status", "packages", "message"),
    [
        pytest.param("404", (), "", id="all-free"),
        pytest.param("200", ("ergodiac-core",), "already exists on PyPI", id="first-exists"),
        pytest.param("500", ("ergodiac-core",), "PyPI could not be asked", id="server-error"),
        pytest.param("offline", ("ergodiac-core",), "PyPI could not be asked", id="no-connection"),
        pytest.param("200", ("ergodiac",), "already exists on PyPI", id="last-exists"),
        pytest.param(
            "200", ("ergodiac-core", "ergodiac"), "already exists on PyPI", id="both-exist"
        ),
    ],
)
def test_pypi_check_responses(tmp_path: Path, status: str, packages: tuple[str, ...], message: str):
    curl = tmp_path / "curl"
    curl.write_text(
        dedent("""\
            #!/bin/sh
            for url do :; done
            printf '%s\\n' "$url" >> "$CURL_CALLS"
            for package in $CURL_PACKAGES; do
                if [ "$url" = "https://pypi.org/pypi/$package/$VERSION/json" ]; then
                    if [ "$CURL_STATUS" = offline ]; then
                        printf '000'
                        exit 7
                    fi
                    printf '%s' "$CURL_STATUS"
                    exit
                fi
            done
            printf '404'
            """),
        encoding="utf-8",
    )
    curl.chmod(0o755)
    calls = tmp_path / "calls"
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(
        [bash, "-e", "-c", _pypi_check()],
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "VERSION": "0.0.1",
            "CURL_CALLS": str(calls),
            "CURL_PACKAGES": " ".join(packages),
            "CURL_STATUS": status,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert sorted(calls.read_text(encoding="utf-8").splitlines()) == sorted(
        f"https://pypi.org/pypi/{package}/0.0.1/json" for package in NEEDS
    )
    assert result.returncode == (1 if message else 0), result.stderr
    if message:
        assert message in result.stderr
    else:
        assert result.stderr == ""
    for package in packages:
        assert f"{package} 0.0.1" in result.stderr
    if status in {"500", "offline"}:
        assert "Nothing was published." in result.stderr
