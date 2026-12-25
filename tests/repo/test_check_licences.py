import pytest
from hypothesis import given
from hypothesis import strategies as st

from check_licences import ALLOWED, is_allowed


@pytest.mark.parametrize(
    "expression",
    ["MIT", "MIT OR GPL-3.0-only", "GPL-3.0-only OR MIT", "(MIT OR GPL-3.0-only) AND ISC"],
)
def test_satisfiable_expressions_are_allowed(expression):
    assert is_allowed(expression, ALLOWED)


@pytest.mark.parametrize(
    "expression",
    [
        "GPL-3.0-only",
        "MIT AND GPL-3.0-only",
        "GPL-3.0-only AND MIT",
        "(MIT OR ISC) AND GPL-3.0-only",
        "MPL-2.0",
        "unknown",
        "",
        "MIT License",
        "(MIT",
        "MIT)",
        "MIT OR",
    ],
)
def test_other_expressions_are_not(expression):
    assert not is_allowed(expression, ALLOWED)


@given(
    st.recursive(
        st.sampled_from(["MIT", "GPL"]).map(lambda name: (name, name == "MIT")),
        lambda inner: st.tuples(inner, st.sampled_from(["AND", "OR"]), inner).map(
            lambda parts: (
                f"({parts[0][0]} {parts[1]} {parts[2][0]})",
                (parts[0][1] and parts[2][1])
                if parts[1] == "AND"
                else (parts[0][1] or parts[2][1]),
            )
        ),
        max_leaves=8,
    )
)
def test_agrees_with_boolean_logic(case):
    expression, expected = case
    assert is_allowed(expression, {"MIT"}) == expected
