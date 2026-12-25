import pytest
from hypothesis import given
from hypothesis import strategies as st

from lint_escape_hatches import python_findings, rust_findings

# Built from parts, so that this file does not trip the check it tests.
NOQA = "# no" + "qa: S311"
IGNORE = "# type: " + "ignore[arg-type]"
PYRIGHT = "# pyright: " + "ignore[reportAny]"


@pytest.mark.parametrize("comment", [NOQA, IGNORE, PYRIGHT, "# ruff: " + "noqa", "# fmt: " + "off"])
def test_python_suppression_needs_a_reason(comment):
    assert [line for line, _ in python_findings(f"import os\nx = 1  {comment}\n")] == [2]
    assert not list(python_findings(f"x = 1  {comment}  # reason: the seed is public\n"))


@pytest.mark.parametrize("reason", ["", "# reason:", "# reason: short", "because I said so"])
def test_python_suppression_rejects_a_missing_or_tiny_reason(reason):
    assert list(python_findings(f"x = 1  {NOQA}  {reason}\n"))


def test_suppression_text_inside_a_string_is_not_a_suppression():
    assert not list(python_findings(f'x = "{NOQA}"\n'))


@pytest.mark.parametrize(
    "code",
    [
        "@pytest.mark.skip\ndef test_x(): ...",
        "@pytest.mark.skip()\ndef test_x(): ...",
        "@pytest.mark.skip('later')\ndef test_x(): ...",
        "@pytest.mark.skipif(True)\ndef test_x(): ...",
        "@pytest.mark.xfail(strict=False)\ndef test_x(): ...",
        "pytest.skip()",
        "pytest.importorskip('numpy')",
        "pytestmark = pytest.mark.skip",
    ],
)
def test_skipped_test_needs_a_reason(code):
    assert len(list(python_findings(f"import pytest\n{code}\n"))) == 1


@pytest.mark.parametrize(
    "code",
    [
        "@pytest.mark.skip(reason='needs a Linux kernel')\ndef test_x(): ...",
        "@pytest.mark.skipif(True, reason='needs a Linux kernel')\ndef test_x(): ...",
        "pytest.skip('needs a Linux kernel')",
        "iterator.skip()",
    ],
)
def test_skip_with_a_reason_is_accepted(code):
    assert not list(python_findings(f"import pytest\n{code}\n"))


def test_suppressed_health_check_needs_a_reason():
    code = "s = settings(suppress_health_check=[HealthCheck.too_slow])"
    assert list(python_findings(code + "\n"))
    assert not list(python_findings(code + "  # reason: starts a real process\n"))


@pytest.mark.parametrize(
    "code",
    [
        "#[allow(dead_code)]",
        "#![allow(dead_code)]",
        "#[expect(\n    dead_code\n)]",
        '#[allow(dead_code, reason = "short")]',
        "#[cfg_attr(test, allow(dead_code))]",
        "#[ignore]",
        "unsafe { f() }",
        "// not a safety comment\nunsafe { f() }",
    ],
)
def test_rust_escape_hatch_needs_a_reason(code):
    assert len(list(rust_findings(code + "\n"))) == 1


@pytest.mark.parametrize(
    "code",
    [
        '#[allow(dead_code, reason = "used by the next change")]',
        '#[ignore = "needs a Linux kernel"]',
        "// SAFETY: the pointer comes from a live reference.\nunsafe { f() }",
        "// SAFETY: the pointer comes from\n// a live reference.\nunsafe { f() }",
        "#[test]\nfn allow() {}",
    ],
)
def test_rust_escape_hatch_with_a_reason_is_accepted(code):
    assert not list(rust_findings(code + "\n"))


@given(st.text(alphabet="abc \n#[]()'", max_size=40))
def test_words_in_rust_comments_and_strings_are_ignored(noise):
    text = noise.replace("\n", " ")
    assert not list(rust_findings(f'// unsafe {text}\nlet s = "unsafe #[allow(x)]";\n'))
