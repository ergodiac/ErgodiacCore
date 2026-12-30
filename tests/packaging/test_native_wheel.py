"""The native wheel must carry a platform tag that PyPI accepts."""

from pathlib import Path

import pytest

import check_wheels


def fake_build(monkeypatch: pytest.MonkeyPatch, *filenames: str) -> list[tuple[str, ...]]:
    commands: list[tuple[str, ...]] = []

    def run(*command: str) -> str:
        commands.append(command)
        if "maturin" in command:
            out = Path(command[command.index("--out") + 1])
            for name in filenames:
                (out / name).touch()
        return ""

    monkeypatch.setattr(check_wheels, "run", run)
    return commands


@pytest.mark.parametrize(
    "tag",
    ["linux_x86_64", "linux_2_28_x86_64", "manylinux_2_34_x86_64", "manylinux_2_28_armv7l"],
)
def test_native_wheel_rejects_the_wrong_platform_tag(tmp_path, monkeypatch, tag):
    name = f"ergodiac_native-0.0.0-cp312-abi3-{tag}.whl"
    fake_build(monkeypatch, name)

    with pytest.raises(ValueError, match=rf"{tag}\.whl.*expected manylinux_2_28"):
        check_wheels.build(tmp_path, native=True)


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_native_wheel_accepts_manylinux_2_28(tmp_path, monkeypatch, arch):
    name = f"ergodiac_native-0.0.0-cp312-abi3-manylinux_2_28_{arch}.whl"
    fake_build(monkeypatch, name)

    assert check_wheels.build(tmp_path, native=True) == {"ergodiac-native": tmp_path / name}


def test_no_native_skips_maturin(tmp_path, monkeypatch):
    commands = fake_build(monkeypatch)

    assert check_wheels.build(tmp_path, native=False) == {}
    assert all("maturin" not in command for command in commands)


def test_an_old_wheel_cannot_stand_in_for_the_native_build(tmp_path, monkeypatch):
    (tmp_path / "ergodiac_native-0.0.0-cp312-abi3-manylinux_2_28_x86_64.whl").touch()
    fake_build(monkeypatch)

    with pytest.raises(ValueError, match="expected one freshly built ergodiac-native wheel"):
        check_wheels.build(tmp_path, native=True)


def test_a_build_with_two_native_wheels_is_refused(tmp_path, monkeypatch):
    names = [
        f"ergodiac_native-0.0.0-{python}-abi3-manylinux_2_28_x86_64.whl"
        for python in ("cp312", "cp313")
    ]
    fake_build(monkeypatch, *names)

    with pytest.raises(ValueError, match="expected one freshly built ergodiac-native wheel"):
        check_wheels.build(tmp_path, native=True)


def test_an_old_wheel_cannot_share_the_output_with_the_new_one(tmp_path, monkeypatch):
    old = tmp_path / "ergodiac_native-0.0.0-cp312-abi3-linux_x86_64.whl"
    new = "ergodiac_native-0.0.0-cp312-abi3-manylinux_2_28_x86_64.whl"
    old.touch()
    fake_build(monkeypatch, new)

    with pytest.raises(ValueError, match="remove the existing ergodiac-native wheels"):
        check_wheels.build(tmp_path, native=True)
    assert old.exists()
    assert not (tmp_path / new).exists()
