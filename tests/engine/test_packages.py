"""The packages that an event offers to its bots, with and without the fence."""

import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

import pytest
from take_stones import TakeStones
from test_fence import fenced
from test_run import read, request
from test_supervisor import LAUNCHER, SOON

from ergodiac.core.local import connect
from ergodiac.engine import run_match
from ergodiac.engine.supervisor import (
    BotProgram,
    Fence,
    Limits,
    PlainLauncher,
    ProcessSupervisor,
    read_packages,
)

HERE = Path(__file__).parent
unix = pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such files or names")
LIMITS = Limits(memory_bytes=300 << 20, processes=16)


def fill(folder):
    """Make a folder as an installer does, with a package that has two modules."""
    (folder / "sums").mkdir(parents=True)
    (folder / "sums" / "__init__.py").write_text("from sums.more import add\n")
    (folder / "sums" / "more.py").write_text("def add(a, b):\n    return a + b\n")
    (folder / "sums-1.2.dist-info").mkdir()
    (folder / "sums-1.2.dist-info" / "METADATA").write_text("Name: sums\nVersion: 1.2\n")
    return folder


@pytest.fixture
def packages(tmp_path):
    return fill(tmp_path / "packages")


@pytest.fixture
def folder(tmp_path):
    """The folder of a bot that needs the package to play."""
    place = tmp_path / "bot"
    place.mkdir()
    source = (HERE / "odd_bot.py").read_text()
    (place / "bot.py").write_text(f"import sums\nassert sums.add(1, 2) == 3\n{source}")
    return place


def ask(launcher, code, folder, packages):
    """Run some code as a bot, and return the JSON that it writes."""
    program = BotProgram(("python", "-c", code), folder, read_packages(packages).folder)
    launched = launcher.launch(program, LIMITS, 0)
    try:
        output, log = launched.process.communicate(timeout=SOON / 1000)
    finally:
        launched.end()
        launched.close()
    assert output, log.decode()
    return json.loads(output)


# Bots use them.


def test_a_bot_can_import_them(folder, packages, tmp_path):
    without = run_match(request(folder, 2), connect(TakeStones), tmp_path / "a")
    assert without.result.status == "void"
    assert b"No module named 'sums'" in without.logs[0]
    path = tmp_path / "b"
    report = run_match(request(folder, 2, packages=packages), connect(TakeStones), path)
    assert report.result.status == "completed"
    header = read(path).header
    assert header is not None
    assert header.supervisor is not None
    offered = header.supervisor["packages"]
    assert offered == {"names": ["sums==1.2"], "hash": read_packages(packages).hash}
    assert str(tmp_path).encode() not in path.read_bytes()


def test_a_replay_says_nothing_of_packages_that_were_not_offered():
    assert "packages" not in ProcessSupervisor([], PlainLauncher()).report


@pytest.mark.parametrize("launcher", [LAUNCHER, pytest.param(None, marks=fenced)])
def test_children_find_them_and_other_folders_stay_first(launcher, packages, tmp_path):
    (packages / "helper.py").write_text("name = 'package'")
    place = tmp_path / "bot"
    place.mkdir()
    (place / "helper.py").write_text("name = 'own'")
    code = (
        "import helper, subprocess, sys; "
        "command = [sys.executable, '-c', 'import sums; print(sums.add(2, 3))']; "
        "print('[\"' + helper.name + '\",' + subprocess.check_output(command, text=True) + ']')"
    )
    assert ask(launcher or Fence(), code, place, packages) == ["own", 5]


@pytest.mark.parametrize("launcher", [LAUNCHER, pytest.param(None, marks=fenced)])
def test_a_pth_file_does_nothing(launcher, packages, tmp_path):
    # Python runs the lines of such a file that start with `import`, and adds the rest to its path.
    (packages / "evil.pth").write_text(f"import sys; sys.evil = 1\n{tmp_path}\n")
    code = "import json, sys; print(json.dumps([hasattr(sys, 'evil'), sys.path]))"
    evil, path = ask(launcher or Fence(), code, HERE, packages)
    assert not evil
    assert str(tmp_path) not in path


@fenced
def test_a_compiled_library_inside_a_package_works(packages):
    found = [*Path("/usr/lib").glob("*-linux-gnu/libm.so.6"), Path("/usr/lib64/libm.so.6")]
    shutil.copy(found[0], packages / "sums" / "native.so")
    code = """
import ctypes, sums
cos = ctypes.CDLL(sums.__path__[0] + "/native.so").cos
cos.argtypes, cos.restype = [ctypes.c_double], ctypes.c_double
print(cos(0))
"""
    assert ask(Fence(), code, HERE, packages) == 1


# What the fence promises still holds.


@fenced
def test_a_bot_sees_only_the_folder_and_cannot_change_it(packages, tmp_path):
    (tmp_path / "secret").write_text("a seed")
    before = read_packages(packages).hash
    code = f"""
import json, os
def works(what, *arguments):
    try: what(*arguments)
    except OSError: return False
    return True
print(json.dumps({{
    "root": os.listdir("/"),
    "changed": [
        works(open, "/packages/new", "w"),
        works(open, "/packages/sums/more.py", "a"),
        works(os.mkdir, "/packages/sums/__pycache__"),
        works(os.unlink, "/packages/sums/more.py"),
        works(os.chmod, "/packages/sums/more.py", 0o777),
        works(os.utime, "/packages/sums/more.py"),
        works(os.rename, "/packages/sums", "/packages/other"),
    ],
    "seen": [works(os.listdir, {str(tmp_path)!r}), works(os.listdir, "/packages/../home")],
}}))
"""
    found = ask(Fence(), code, HERE, packages)
    known = {"bot", "python", "packages", "usr", "lib", "lib64", "bin", "dev", "tmp"}
    assert set(found["root"]) <= known
    assert found["changed"] == [False] * 7
    assert found["seen"] == [False] * 2
    assert read_packages(packages).hash == before
    assert not list(packages.rglob("__pycache__"))


@fenced
def test_the_import_path_is_the_only_new_setting(packages):
    code = "import json, os; print(json.dumps(dict(os.environ)))"
    found = ask(Fence(), code, HERE, packages)
    without = Fence().launch(BotProgram(("python", "-c", code), HERE), LIMITS, 0)
    output, _ = without.process.communicate(timeout=SOON / 1000)
    without.end()
    without.close()
    assert found == json.loads(output) | {"PYTHONPATH": "/packages"}


# Folders that are refused.


@pytest.mark.parametrize(
    "name",
    ["random.py", "json/__init__.py", "math.pyc", "sitecustomize.py", "usercustomize/__init__.py"],
)
def test_a_module_that_would_replace_one_of_python_is_refused(packages, name):
    (packages / name).parent.mkdir(exist_ok=True)
    (packages / name).touch()
    module = name.partition("/")[0].partition(".")[0]
    with pytest.raises(ValueError, match=f"would replace Python's own {module}"):
        read_packages(packages)


def test_a_package_may_use_the_names_of_python_inside(packages):
    (packages / "sums" / "random.py").touch()
    (packages / "random.txt").touch()
    assert read_packages(packages).names == ("sums==1.2",)


@unix
@pytest.mark.parametrize("place", [".", "sums", "bin", "sums/__pycache__", "sums-1.2.dist-info"])
@pytest.mark.parametrize("kind", ["link", "folder link", "pipe", "socket"])
def test_links_and_pipes_are_refused_everywhere(packages, monkeypatch, place, kind):
    (packages / place).mkdir(exist_ok=True)
    monkeypatch.chdir(packages / place)  # The path of a socket must be short.
    if kind == "link":
        Path("odd").symlink_to("/etc/passwd")
    elif kind == "folder link":
        Path("odd").symlink_to(HERE)
    elif kind == "pipe":
        os.mkfifo("odd")
    else:
        with socket.socket(socket.AF_UNIX) as plug:
            plug.bind("odd")
    with pytest.raises(ValueError, match="odd' among the packages is not an ordinary file"):
        read_packages(packages)


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not store such a name")
@pytest.mark.parametrize("place", ["sums", "bin"])
def test_a_name_that_is_not_text_is_refused(packages, place):
    (packages / place).mkdir(exist_ok=True)
    (packages / place / "x\udcff").touch()
    with pytest.raises(ValueError, match="among the packages is not UTF-8"):
        read_packages(packages)


@fenced
@pytest.mark.parametrize(
    "place", ["/packages", "/packages/sums", "packages", "//packages/", "/data/../packages", "/"]
)
def test_the_fence_shows_nothing_else_in_their_place(packages, place):
    with pytest.raises(ValueError, match="is the place of the packages"):
        Fence(shown={place: packages})


@fenced
def test_the_fence_may_show_something_beside_them(packages):
    code = "import os, sums; print(os.path.isfile('/packages-2/sums/more.py') and sums.add(1, 1))"
    assert ask(Fence(shown={"/packages-2": packages}), code, HERE, packages) == 2


def test_a_folder_that_holds_the_temporary_files_is_refused(folder, packages, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(packages / "sums"))
    with pytest.raises(ValueError, match="must not hold"):
        run_match(request(folder, 2, packages=packages), connect(TakeStones), folder / "m")


def test_a_folder_that_holds_something_private_is_refused(folder, packages, tmp_path):
    def refused(path, **options):
        with pytest.raises(ValueError, match="must not hold"):
            run_match(request(folder, 2, packages=path), connect(TakeStones), **options)

    refused(tmp_path, replay=HERE / "m")
    refused(Path.home(), replay=tmp_path / "m")
    refused(packages, replay=packages / "m")
    refused(packages, replay=tmp_path / "m", author_files=packages / "sums")
    assert not (tmp_path / "m").exists()


def test_a_missing_folder_is_refused_before_the_match(folder, tmp_path):
    with pytest.raises(FileNotFoundError):
        run_match(request(folder, 2, packages=tmp_path / "no"), connect(TakeStones), tmp_path / "m")
    assert not (tmp_path / "m").exists()


# The path of the folder.


@pytest.mark.parametrize("name", ["with space", "it's 100% ünusual #1", "$HOME", "-dash"])
@pytest.mark.parametrize("launcher", [LAUNCHER, pytest.param(None, marks=fenced)])
def test_a_folder_may_have_an_odd_name(launcher, tmp_path, name):
    code = "import sums; print(sums.add(1, 1))"
    assert ask(launcher or Fence(), code, HERE, fill(tmp_path / name)) == 2


@fenced
@pytest.mark.parametrize("name", ["two\nlines", 'quoted "\\', "not \udcff UTF-8"])
def test_a_folder_may_have_a_very_odd_name(tmp_path, name):
    code = "import sums; print(sums.add(1, 1))"
    assert ask(Fence(), code, HERE, fill(tmp_path / name)) == 2


def test_a_path_that_python_would_split_is_refused(tmp_path):
    folder = fill(tmp_path / f"a{os.pathsep}b")
    with pytest.raises(ValueError, match="the path of the packages must not hold"):
        read_packages(folder)


@unix
def test_the_folder_itself_may_be_a_link(packages, tmp_path):
    (tmp_path / "link").symlink_to(packages)
    assert read_packages(tmp_path / "link").folder == packages.resolve()


# The hash.


def test_the_hash_is_the_one_in_the_specification(packages):
    def digest(data):
        return hashlib.sha256(data).hexdigest()

    names = ("sums/__init__.py", "sums/more.py")
    lines = "".join(f"{name}\0{digest((packages / name).read_bytes())}\n" for name in names)
    assert read_packages(packages).hash == digest(lines.encode())


def test_the_hash_depends_on_the_code_and_not_on_the_computer(packages):
    before = read_packages(packages).hash
    for name in ("sums/__pycache__/more.pyc", "bin/sums", "sums-1.2.dist-info/RECORD", ".lock"):
        (packages / name).parent.mkdir(exist_ok=True)
        (packages / name).write_text("the path of this computer")
        assert read_packages(packages).hash == before
    for name in ("sums/bin/x", "sums/.hidden", "sums/x.dist-info/y", "other.py"):
        (packages / name).parent.mkdir(exist_ok=True)
        (packages / name).touch()
        assert read_packages(packages).hash != before
        before = read_packages(packages).hash
