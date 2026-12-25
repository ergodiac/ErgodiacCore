import subprocess
import sys

import pytest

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
