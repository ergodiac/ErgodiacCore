import json

from check_protected import LIST, parse, protected
from repo_files import ROOT, files


def entries():
    return parse((ROOT / LIST).read_text(encoding="utf-8"))


def test_folder_entries_cover_everything_below_and_nothing_beside():
    changed = ["specs/a/b.md", "specs-old/a.md", "specs", "x/specs/a.md"]
    assert protected(changed, ["specs/"]) == ["specs/a/b.md"]


def test_file_entries_match_exactly():
    assert protected(["ruff.toml", "x/ruff.toml", "ruff.toml.bak"], ["ruff.toml"]) == ["ruff.toml"]


def test_parse_ignores_comments_and_blank_lines():
    assert parse("# heading\n\nspecs/  # why\nruff.toml\n") == ["specs/", "ruff.toml"]


def test_every_entry_exists():
    for entry in entries():
        path = ROOT / entry
        assert path.is_dir() if entry.endswith("/") else path.is_file(), entry


def test_every_type_checker_configuration_is_protected():
    configs = [
        path.relative_to(ROOT).as_posix()
        for path in files("pyrightconfig.json", "pyrightconfig.base.json")
    ]
    assert protected(configs, entries()) == sorted(configs)


def test_claude_code_denies_edits_to_the_same_paths():
    settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    expected = [
        f"Edit(/{entry}**)" if entry.endswith("/") else f"Edit(/{entry})" for entry in entries()
    ]
    assert settings["permissions"]["deny"] == expected
