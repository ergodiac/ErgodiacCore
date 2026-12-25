import pytest

pytest_plugins = ["pytester"]

HEADER = """
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
"""


@pytest.fixture
def run(pytester, request):
    conftest = request.config.rootpath / "tests" / "conftest.py"
    pytester.makeconftest(conftest.read_text(encoding="utf-8"))

    def run(test):
        pytester.makepyfile(HEADER + test)
        return pytester.runpytest_inprocess("-p", "no:cacheprovider")

    return run


def test_property_that_discards_almost_everything_fails(run):
    result = run("""
@settings(suppress_health_check=list(HealthCheck), max_examples=100, derandomize=True)
@given(st.integers(0, 10_000))
def test_filtered(x):
    assume(x % 1009 == 5)
""")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*vacuous property: only * examples were valid*"])


def test_ordinary_property_passes(run):
    run("""
@given(st.integers())
def test_all(x):
    assert x == x
""").assert_outcomes(passed=1)


def test_small_input_space_passes_when_exhausted(run):
    run("""
@given(st.booleans())
def test_both(x):
    assert x in (True, False)
""").assert_outcomes(passed=1)


def test_failing_property_keeps_its_own_error(run):
    result = run("""
@given(st.integers())
def test_wrong(x):
    assert x < 5
""")
    result.assert_outcomes(failed=1)
    result.stdout.no_fnmatch_line("*vacuous*")
