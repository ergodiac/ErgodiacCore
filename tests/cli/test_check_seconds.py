"""The option `--seconds` of `ergodiac check`."""

import json

from ergodiac.cli import main

QUICK = ["check", "take_stones", "--set", "stones=5", "--matches", "5"]


def test_a_run_with_a_time_lists_the_phases(capsys):
    assert main([*QUICK, "--seconds", "3600", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["passed"] is True
    assert report["phases"]["take"] > 0


def test_a_wrong_time_gets_a_message(capsys):
    assert main([*QUICK, "--seconds", "0"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert "seconds must be more than 0" in err
