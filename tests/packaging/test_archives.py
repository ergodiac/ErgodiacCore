"""What a user gets from PyPI: the wheels and source archives, and the page of each package.

The release workflow sets ERGODIAC_DIST, to check the files that it will upload. Otherwise the
packages are built here. `ergodiac-native` needs a Rust toolchain, so only its sources are checked.
"""

import os
import re
import tarfile
import tomllib
import zipfile
from email.message import Message
from email.parser import Parser
from pathlib import Path

import pytest

from repo_files import ROOT, run

LEGAL = ("LICENSE", "NOTICE")
PROJECTS = {
    project["name"]: (path.parent, project)
    for path in sorted((ROOT / "packages").glob("*/pyproject.toml"))
    for project in [tomllib.loads(path.read_text(encoding="utf-8"))["project"]]
}
BUILT = sorted(set(PROJECTS) - {"ergodiac-native"})


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    """A folder with one wheel and one source archive for each package."""
    if folder := os.environ.get("ERGODIAC_DIST"):
        return Path(folder).resolve()
    folder = tmp_path_factory.mktemp("dist")
    _ = run("uv", "build", "--quiet", "--all-packages", "--out-dir", str(folder))
    return folder


def wheel(dist: Path, name: str) -> dict[str, bytes]:
    [path] = dist.glob(f"{name.replace('-', '_')}-*.whl")
    with zipfile.ZipFile(path) as archive:
        return {member: archive.read(member) for member in archive.namelist()}


def source(dist: Path, name: str) -> dict[str, bytes]:
    """The files of a source archive, without the name of its top folder."""
    [path] = dist.glob(f"{name.replace('-', '_')}-*.tar.gz")
    with tarfile.open(path) as archive:
        members = [(member, archive.extractfile(member)) for member in archive]
        return {member.name.partition("/")[2]: file.read() for member, file in members if file}


def metadata(files: dict[str, bytes]) -> Message:
    [text] = [data for name, data in files.items() if name.endswith(".dist-info/METADATA")]
    return Parser().parsestr(text.decode())


def test_there_is_nothing_else_to_upload(dist):
    names = [path.name for path in dist.iterdir() if path.name != ".gitignore"]
    prefixes = [name.replace("-", "_") for name in BUILT]
    assert sorted(name.partition("-")[0] for name in names) == sorted(prefixes * 2)


@pytest.mark.parametrize("name", PROJECTS)
def test_the_licence_in_each_package_is_the_one_of_the_repository(name):
    folder, project = PROJECTS[name]
    assert project["license"] == "Apache-2.0"
    assert project["license-files"] == list(LEGAL)
    for file in LEGAL:
        assert (folder / file).read_bytes() == (ROOT / file).read_bytes(), file


@pytest.mark.parametrize("name", BUILT)
def test_every_archive_contains_the_licence_and_the_notice(dist, name):
    installed, unpacked = wheel(dist, name), source(dist, name)
    [info] = {member.partition("/")[0] for member in installed if ".dist-info/" in member}
    for file in LEGAL:
        expected = (ROOT / file).read_bytes()
        assert installed[f"{info}/licenses/{file}"] == expected
        assert unpacked[file] == expected


@pytest.mark.parametrize("name", BUILT)
def test_the_page_on_pypi_is_complete(dist, name):
    page = metadata(wheel(dist, name))
    assert page["Name"] == name
    assert page["Version"] == PROJECTS[name][1]["version"]
    assert page["Summary"]
    assert page["License-Expression"] == "Apache-2.0"
    assert page.get_all("License-File") == list(LEGAL)
    assert page["Requires-Python"] == PROJECTS[name][1]["requires-python"]
    assert page["Description-Content-Type"] == "text/markdown"
    assert f"# {name}\n" in page.get_payload()
    links = [str(line).partition(", ")[0] for line in page.get_all("Project-URL", [])]
    assert links == ["Changelog", "Issues", "Repository"]


@pytest.mark.parametrize("name", PROJECTS)
def test_every_link_in_a_readme_works_outside_the_repository(name):
    text = (PROJECTS[name][0] / "README.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)]*)\)", text)
    assert links
    assert [link for link in links if not link.startswith("https://")] == []


@pytest.mark.parametrize("name", PROJECTS)
def test_our_packages_need_each_other_at_exactly_the_same_version(name):
    """Otherwise an update of one package could leave an older one beside it."""
    project = PROJECTS[name][1]
    ours = [line for line in project["dependencies"] if line.startswith("ergodiac")]
    assert [line for line in ours if not line.endswith(f"=={project['version']}")] == []
