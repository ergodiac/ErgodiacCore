"""What a user gets from PyPI: the wheels and source archives, and the page of each package.

The release workflow sets ERGODIAC_DIST to check the files that it will upload, including both
native wheels. Otherwise the Python packages are built here and the native sources are checked
without a Rust toolchain.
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
# The compiled module contains parts of Rust's standard library, which asks for a notice of its own.
NATIVE_LEGAL = ("LICENSE", "LICENSE-THIRD-PARTY", "NOTICE")
PROJECTS = {
    project["name"]: (path.parent, project)
    for path in sorted((ROOT / "packages").glob("*/pyproject.toml"))
    for project in [tomllib.loads(path.read_text(encoding="utf-8"))["project"]]
}
BUILT = sorted(set(PROJECTS) - {"ergodiac-native"})
WHEELS = [(name, "*") for name in BUILT]
if os.environ.get("ERGODIAC_DIST"):
    WHEELS.extend(("ergodiac-native", f"*-manylinux_2_28_{arch}") for arch in ("x86_64", "aarch64"))


def legal(name: str) -> tuple[str, ...]:
    return NATIVE_LEGAL if name == "ergodiac-native" else LEGAL


def licence(name: str) -> str:
    return "Apache-2.0 AND Unicode-3.0" if name == "ergodiac-native" else "Apache-2.0"


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    """A folder with the release files or locally built Python packages."""
    if folder := os.environ.get("ERGODIAC_DIST"):
        return Path(folder).resolve()
    folder = tmp_path_factory.mktemp("dist")
    _ = run("uv", "build", "--quiet", "--all-packages", "--out-dir", str(folder))
    return folder


def wheel(dist: Path, name: str, suffix: str) -> dict[str, bytes]:
    pattern = f"{name.replace('-', '_')}-{suffix}.whl"
    paths = sorted(dist.glob(pattern))
    assert len(paths) == 1, f"expected one {pattern}, found {paths}"
    with zipfile.ZipFile(paths[0]) as archive:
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
    assert not list(dist.glob("ergodiac_native-*.tar.gz"))
    expected = [name for name, _ in WHEELS] + BUILT
    assert sorted(name.partition("-")[0] for name in names) == sorted(
        name.replace("-", "_") for name in expected
    )


@pytest.mark.parametrize("name", PROJECTS)
def test_the_licence_in_each_package_is_the_one_of_the_repository(name):
    folder, project = PROJECTS[name]
    assert project["license"] == licence(name)
    assert project["license-files"] == list(legal(name))
    for file in LEGAL:
        assert (folder / file).read_bytes() == (ROOT / file).read_bytes(), file


def test_the_native_package_has_the_notice_of_the_unicode_tables():
    text = (ROOT / "packages/native/LICENSE-THIRD-PARTY").read_text(encoding="utf-8")
    assert "UNICODE LICENSE V3" in text
    assert "Copyright © 1991-2024 Unicode, Inc." in text
    assert "this copyright and permission notice appear with all copies" in " ".join(text.split())


@pytest.mark.parametrize(("name", "suffix"), WHEELS)
def test_every_wheel_contains_the_licence_and_the_notice(dist, name, suffix):
    installed = wheel(dist, name, suffix)
    [info] = {member.partition("/")[0] for member in installed if ".dist-info/" in member}
    for file in legal(name):
        assert installed[f"{info}/licenses/{file}"] == (PROJECTS[name][0] / file).read_bytes()


@pytest.mark.parametrize("name", BUILT)
def test_every_source_archive_contains_the_licence_and_the_notice(dist, name):
    unpacked = source(dist, name)
    for file in LEGAL:
        assert unpacked[file] == (ROOT / file).read_bytes()


@pytest.mark.parametrize(("name", "suffix"), WHEELS)
def test_the_page_on_pypi_is_complete(dist, name, suffix):
    page = metadata(wheel(dist, name, suffix))
    assert page["Name"] == name
    assert page["Version"] == PROJECTS[name][1]["version"]
    assert page["Summary"]
    assert page["License-Expression"] == licence(name)
    assert page.get_all("License-File") == list(legal(name))
    assert page["Requires-Python"] == PROJECTS[name][1]["requires-python"]
    content_type = "text/markdown"
    if name == "ergodiac-native":
        # Maturin includes the character encoding and Markdown variant.
        content_type += "; charset=UTF-8; variant=GFM"
    assert page["Description-Content-Type"] == content_type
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
