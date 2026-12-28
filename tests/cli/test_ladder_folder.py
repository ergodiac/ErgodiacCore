"""The folder of a ladder: its settings and its bots."""

import shutil

import pytest

from ergodiac.cli.ladder_folder import LadderFolder
from ergodiac.cli.problem import Problem
from ergodiac.engine.ladder import LadderStore


@pytest.fixture
def settings(folder):
    """Return a function that writes `ladder.toml`."""

    def write(*lines):
        text = "\n".join(('game = "take_stones"', "players = 2", *lines))
        (folder / "ladder.toml").write_text(text, encoding="utf-8")
        return LadderFolder(folder)

    return write


@pytest.fixture
def bots(folder):
    """Return a function that writes a bot, which is never started here."""

    def write(name, text="pass"):
        (folder / "bots" / name).mkdir(parents=True, exist_ok=True)
        (folder / "bots" / name / "bot.py").write_text(text, encoding="utf-8")

    return write


def test_two_lines_are_enough(settings):
    found = settings()
    assert (found.settings.game, found.settings.players) == ("take_stones", 2)
    assert (found.settings.ranked, found.settings.seconds) == (False, 900)
    assert found.packages is None


def test_every_setting_can_be_changed(settings, folder):
    (folder / "packages").mkdir()
    found = settings(
        "ranked = true",
        "seconds = 60",
        "[config]",
        "stones = 5",
        "[clock]",
        "handshake_ms = 1",
        "per_move_ms = 2",
        "bank_ms = 3",
        "[rules]",
        "old_games = 7",
        "[authors]",
        'a = "Ada"',
    )
    chosen = found.settings
    assert (chosen.ranked, chosen.seconds, chosen.config) == (True, 60, {"stones": 5})
    assert (chosen.clock.per_move_ms, chosen.rules.old_games) == (2, 7)
    assert chosen.authors == {"a": "Ada"}
    assert found.packages == folder / "packages"


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("seconds = 0", "seconds: Input should be greater than or equal to 1"),
        ("speed = 3", "speed: Extra inputs are not permitted"),
        ("[rules]\nold_games = 0", r"rules\.old_games: "),
        ("what", "cannot be read"),
    ],
)
def test_wrong_settings_are_named(settings, line, message):
    with pytest.raises(Problem, match=message):
        settings(line)


def test_without_settings_the_message_shows_an_example(folder):
    with pytest.raises(Problem, match=r'game = "kaboom"'):
        LadderFolder(folder)


def test_the_entries_follow_the_folder(settings, bots, folder):
    ladder = settings()
    bots("a")
    bots("b")
    (folder / "bots" / ".hidden").mkdir()
    with LadderStore(ladder.database, "take_stones", 2) as store:
        assert ladder.refresh(store) == ["a: new", "b: new"]
        assert ladder.refresh(store) == []

        # A new version plays again, if the old one was paused.
        [first, _] = store.entries()
        store.put_entry(first.model_copy(update={"paused": True}))
        assert ladder.refresh(store) == []
        assert store.entries()[0].paused
        bots("a", "print()")
        assert ladder.refresh(store) == ["a: a new version"]
        [second, _] = store.entries()
        assert (second.paused, second.version != first.version) == (False, True)

        shutil.rmtree(folder / "bots" / "b")
        assert ladder.refresh(store) == ["b: gone"]
        assert ladder.refresh(store) == []
        assert store.entries()[1].gone
        bots("b")
        assert ladder.refresh(store) == ["b: back"]
        assert not store.entries()[1].gone


def test_leaving_does_not_end_a_pause(settings, bots, folder):
    ladder = settings()
    bots("a")
    with LadderStore(ladder.database, "take_stones", 2) as store:
        ladder.refresh(store)
        store.put_entry(store.entries()[0].model_copy(update={"paused": True}))
        shutil.move(folder / "bots" / "a", folder / "a")
        (folder / "bots").mkdir(exist_ok=True)
        ladder.refresh(store)
        shutil.move(folder / "a", folder / "bots" / "a")
        assert ladder.refresh(store) == ["a: back"]
        assert store.entries()[0].paused


def test_authors_come_from_the_settings(settings, bots):
    ladder = settings("[authors]", 'a = "Ada"')
    bots("a")
    bots("b")
    with LadderStore(ladder.database, "take_stones", 2) as store:
        ladder.refresh(store)
        assert [entry.author for entry in store.entries()] == ["Ada", "b"]
        assert settings("[authors]", 'b = "Ada"').refresh(store) == [
            "a: another author",
            "b: another author",
        ]
        with pytest.raises(Problem, match="an author for 'c', but there is no bot"):
            settings("[authors]", 'c = "Ada"').refresh(store)


def test_a_folder_without_bots_or_without_a_program_is_a_problem(settings, folder):
    ladder = settings()
    with LadderStore(ladder.database, "take_stones", 2) as store:
        with pytest.raises(Problem, match="there is no folder"):
            ladder.refresh(store)
        (folder / "bots" / "a").mkdir(parents=True)
        with pytest.raises(Problem, match=r"has no bot\.py"):
            ladder.refresh(store)
