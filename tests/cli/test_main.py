import os
import subprocess
import sys

import pytest

import ergodiac.cli
from ergodiac.cli import __version__, main


def test_no_arguments_prints_the_version(capsys):
    assert main([]) == 0
    assert capsys.readouterr().out == f"ergodiac {__version__}\n"


def test_version_option(capsys):
    with pytest.raises(SystemExit) as stop:
        _ = main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"ergodiac {__version__}\n"


def test_runs_as_a_module():
    command = [sys.executable, "-m", "ergodiac.cli"]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    assert result.stdout == f"ergodiac {__version__}\n"


def test_ctrl_c_is_quiet_at_any_time(monkeypatch):
    def interrupt(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("ergodiac.cli.games.run", interrupt)
        assert main(["games"]) == 130
    monkeypatch.setattr(ergodiac.cli, "import_module", interrupt)
    assert main(["games"]) == 130


@pytest.mark.parametrize("arguments", [["games"], ["games", "take_stones"], ["--help"]])
def test_a_closed_pipe_is_no_error(arguments):
    reader, writer = os.pipe()
    os.close(reader)
    command = [sys.executable, "-m", "ergodiac.cli", *arguments]
    result = subprocess.run(command, stdout=writer, stderr=subprocess.PIPE, check=False)
    os.close(writer)
    assert (result.returncode, result.stderr) == (0, b"")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has other rights")
@pytest.mark.parametrize(
    "arguments",
    [
        ["match", "take_stones", "closed"],
        ["match", "take_stones", "closed/bot.py"],
        ["match", "take_stones", "secret.py"],
        ["games", "closed/game.py:Game"],
        ["replay", "closed"],
    ],
)
def test_what_cannot_be_opened_is_named(arguments, folder, capsys):
    if os.geteuid() == 0:
        pytest.skip("root can open everything")
    (folder / "closed").mkdir(mode=0)
    (folder / "secret.py").touch(mode=0)
    assert main(arguments) == 2
    error = capsys.readouterr().err
    assert "Permission denied" in error
    assert arguments[-1].partition(":")[0] in error
