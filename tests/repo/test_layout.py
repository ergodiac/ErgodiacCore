import re
import tomllib

import pytest

from check_wheels import MODULES, NAMESPACES
from repo_files import ROOT, files

PROJECTS = {
    path.parent.name: tomllib.loads(path.read_text(encoding="utf-8"))["project"]
    for path in (ROOT / "packages").glob("*/pyproject.toml")
}
CRATES = {
    path.parent.name: tomllib.loads(path.read_text(encoding="utf-8"))
    for path in (ROOT / "crates").glob("*/Cargo.toml")
}


def test_no_file_claims_a_shared_namespace():
    names = [path.relative_to(ROOT).as_posix() for path in files("__init__.py", "__init__.pyi")]
    assert not [name for name in names if name.endswith(tuple(f"/{path}" for path in NAMESPACES))]


def test_every_package_is_known_to_the_wheel_check():
    assert {project["name"] for project in PROJECTS.values()} == set(MODULES)


def test_every_package_and_crate_shares_one_version():
    workspace = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]
    assert {project["version"] for project in PROJECTS.values()} == {
        workspace["package"]["version"]
    }
    assert all(crate["package"]["version"] == {"workspace": True} for crate in CRATES.values())


def test_sdk_has_no_dependencies():
    assert PROJECTS["sdk"]["dependencies"] == []
    assert not PROJECTS["sdk"].get("optional-dependencies")


@pytest.mark.parametrize("package", ["sdk", "core", "engine"])
def test_native_package_stays_optional(package):
    names = [re.split(r"[^\w.-]", line)[0] for line in PROJECTS[package]["dependencies"]]
    assert "ergodiac-native" not in names


def test_every_crate_uses_the_shared_lints_and_stays_unpublished():
    for name, crate in CRATES.items():
        assert crate["lints"] == {"workspace": True}, name
        assert crate["package"]["publish"] == {"workspace": True}, name


def test_pure_crate_does_not_depend_on_python():
    assert "pyo3" not in CRATES["native-core"].get("dependencies", {})
