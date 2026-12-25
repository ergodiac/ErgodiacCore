import pytest
from hypothesis import given
from hypothesis import strategies as st

from check_commits import MAX_SUBJECT, TYPES, Commit, message_problem, sign_off_problem

EMAIL = "1+someone@users.noreply.github.com"


def commit(message, email=EMAIL):
    return Commit("0" * 40, email, message)


@pytest.mark.parametrize(
    "message",
    ["feat: add x", "fix(sdk): handle y", "refactor(games-kaboom)!: drop z", "docs: a\n\nWhy.\n"],
)
def test_conventional_messages_pass(message):
    assert message_problem(commit(message)) is None


@pytest.mark.parametrize(
    "message",
    ["", "add x", "Feat: x", "feat:x", "feat: ", "feature: x", "feat(): x", "wip", "feat: a\nb"],
)
def test_other_messages_fail(message):
    assert message_problem(commit(message))


@given(kind=st.sampled_from(TYPES), length=st.integers(1, 120))
def test_the_first_line_has_a_maximum_length(kind, length):
    subject = f"{kind}: {'x' * length}"
    assert (message_problem(commit(subject)) is None) == (len(subject) <= MAX_SUBJECT)


def test_sign_off_must_match_the_author():
    signed = f"fix: x\n\nSigned-off-by: Some One <{EMAIL}>\n"
    assert sign_off_problem(commit(signed)) is None
    assert sign_off_problem(commit(signed, email=EMAIL.upper())) is None
    assert sign_off_problem(commit(signed, email="other@example.org"))


@pytest.mark.parametrize(
    "trailer",
    [
        "",
        f"Co-Authored-By: Some One <{EMAIL}>",
        f"signed off by {EMAIL}",
        "Signed-off-by: Some One",
    ],
)
def test_other_trailers_are_not_a_sign_off(trailer):
    assert sign_off_problem(commit(f"fix: x\n\n{trailer}\n"))
