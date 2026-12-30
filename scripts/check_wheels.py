"""Build every package and test the wheels in clean environments.

Editable installs hide packaging mistakes. This check installs what a user would get.
"""

import argparse
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

from repo_files import ROOT, run

SDK_PYTHON = "3.11"
PYTHON = "3.12"
# Both are pinned, so that the same code gives the same wheel. `maturin[zig]` alone takes any Zig.
MATURIN = "maturin[zig]==1.17.3"
ZIG = "ziglang==0.17.1"
# `ergodiac` and `ergodiac.games` are shared by several distributions. An __init__.py in either one
# hides the packages that other distributions install there.
NAMESPACES = ("ergodiac/__init__.py", "ergodiac/games/__init__.py")
MODULES = {
    "ergodiac-core": "ergodiac.core",
    "ergodiac-engine": "ergodiac.engine",
    "ergodiac-games-kaboom": "ergodiac.games.kaboom",
    "ergodiac-native": "ergodiac.native",
    "ergodiac-sdk": "ergodiac.sdk",
    "ergodiac-viewers": "ergodiac.viewers",
    "ergodiac": "ergodiac.cli",
}


class Environment:
    """A new virtual environment that sees only the wheels that were just built."""

    def __init__(self, path: Path, version: str) -> None:
        """Create the environment.

        Args:
            path: Where to create it.
            version: The Python version.
        """
        _ = run("uv", "venv", "--quiet", "--no-project", "--python", version, str(path))
        windows = sys.platform == "win32"
        folder = path / ("Scripts" if windows else "bin")
        suffix = ".exe" if windows else ""
        self.python: str = str(folder / f"python{suffix}")
        self.command: str = str(folder / f"ergodiac{suffix}")

    def pip(self, action: str, *args: str) -> str:
        """Run `uv pip` in this environment.

        Args:
            action: Such as `install`.
            args: The remaining arguments.

        Returns:
            Standard output.
        """
        return run("uv", "pip", action, "--quiet", "--python", self.python, *args)

    def import_all(self, packages: list[str]) -> None:
        """Import packages, and check that each one reports a version.

        Args:
            packages: Distribution names.
        """
        for package in packages:
            code = f"import {MODULES[package]} as m; assert m.__version__, m"
            _ = run(self.python, "-I", "-c", code)


def build(folder: Path, *, native: bool) -> dict[str, Path]:
    """Build the wheels.

    Args:
        folder: Where to put them.
        native: Whether to build the Rust package too.

    Returns:
        The wheels by distribution name.

    Raises:
        ValueError: If the native build produces the wrong wheel or an old native wheel is present.
    """
    _ = run("uv", "build", "--quiet", "--wheel", "--all-packages", "--out-dir", str(folder))
    if native:
        # Check only fresh output before moving the wheel to the requested folder.
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            _ = run(
                "uvx",
                "--directory",
                "packages/native",
                "--from",
                MATURIN,
                "--with",
                ZIG,
                "maturin",
                "build",
                "--release",
                "--zig",
                "--compatibility",
                "manylinux_2_28",
                "--out",
                temporary,
            )
            built = sorted(Path(temporary).glob("ergodiac_native-*.whl"))
            if len(built) != 1:
                message = f"expected one freshly built ergodiac-native wheel, found {built}"
                raise ValueError(message)
            wheel = built[0]
            if not wheel.name.endswith(
                ("-manylinux_2_28_x86_64.whl", "-manylinux_2_28_aarch64.whl")
            ):
                message = f"{wheel.name} has the wrong platform tag, expected manylinux_2_28"
                raise ValueError(message)
            destination = folder / wheel.name
            if stale := sorted(
                path.name for path in folder.glob("ergodiac_native-*.whl") if path != destination
            ):
                message = f"remove the existing ergodiac-native wheels from {folder}: {stale}"
                raise ValueError(message)
            _ = wheel.replace(destination)
    return {
        wheel.name.partition("-")[0].replace("_", "-"): wheel
        for wheel in sorted(folder.glob("*.whl"))
    }


def check_contents(wheels: dict[str, Path]) -> None:
    """Check the version of each wheel, and that none of them claims a namespace.

    Args:
        wheels: The wheels by distribution name.

    Raises:
        ValueError: If a wheel is wrong.
    """
    cargo = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
    version: str = cargo["workspace"]["package"]["version"]
    for wheel in wheels.values():
        names = zipfile.ZipFile(wheel).namelist()
        if claimed := set(NAMESPACES).intersection(names):
            message = f"{wheel.name} contains {claimed}"
            raise ValueError(message)
        if wheel.name.split("-")[1] != version:
            message = f"{wheel.name} does not have the shared version {version}"
            raise ValueError(message)


def main() -> int:
    """Build and test the wheels.

    Returns:
        0. A failed step raises an exception.
    """
    parser = argparse.ArgumentParser(description="Build every package and test the wheels.")
    _ = parser.add_argument("--no-native", action="store_true", help="skip the Rust package")
    _ = parser.add_argument("--out", type=Path, help="keep the wheels in this folder")
    options = parser.parse_args()
    native = not options.no_native
    out: Path | None = options.out

    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        wheels = build((out or scratch / "wheels").resolve(), native=native)
        expected = set(MODULES) - (set() if native else {"ergodiac-native"})
        if set(wheels) != expected:
            message = f"built {sorted(wheels)}, expected {sorted(expected)}"
            raise ValueError(message)
        check_contents(wheels)

        alone = Environment(scratch / "sdk", SDK_PYTHON)
        _ = alone.pip("install", str(wheels["ergodiac-sdk"]))
        installed = alone.pip("freeze").splitlines()
        if len(installed) != 1:
            message = f"the SDK must install alone, but the environment has {installed}"
            raise ValueError(message)
        alone.import_all(["ergodiac-sdk"])
        print(f"ergodiac-sdk works alone on Python {SDK_PYTHON}, with no dependencies")

        everything = Environment(scratch / "all", PYTHON)
        _ = everything.pip("install", *map(str, wheels.values()))
        everything.import_all(sorted(wheels))
        print(run(everything.command, "--version").strip())
        if native:
            _ = everything.pip("uninstall", "ergodiac-native")
            everything.import_all(sorted(set(wheels) - {"ergodiac-native"}))
            print("the other packages work without ergodiac-native")
    print(f"wheels: {len(wheels)} built and tested")
    return 0


if __name__ == "__main__":
    sys.exit(main())
