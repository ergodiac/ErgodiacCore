"""Help printed when a ladder is missing something."""

from ergodiac.cli import main


def test_a_ranked_ladder_without_packages_links_to_the_public_guide(tmp_path, capsys):
    (tmp_path / "ladder.toml").write_text(
        'game = "take_stones"\nplayers = 2\nranked = true\n', encoding="utf-8"
    )
    (tmp_path / "bots").mkdir()
    assert main(["ladder", str(tmp_path)]) == 2
    errors = capsys.readouterr().err
    assert "the ladder has no folder packages" in errors
    assert "https://github.com/ergodiac/ErgodiacCore/blob/main/docs/running-a-ladder.md" in errors
