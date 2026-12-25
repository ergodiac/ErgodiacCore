import pytest
from hypothesis import given
from hypothesis import strategies as st

from check_test_count import count, shortfalls

counts = st.fixed_dictionaries({"python": st.integers(0, 500), "rust": st.integers(0, 500)})


def test_counts_functions_and_methods_in_test_files_only():
    source = "def test_a(): ...\nclass TestB:\n    async def test_c(self): ...\ndef helper(): ...\n"
    files = [
        ("tests/sdk/test_x.py", source),
        ("tests/conftest.py", source),
        ("a/test_y.py", source),
    ]
    assert count(files) == {"python": 2, "rust": 0}


def test_counts_rust_tests_with_and_without_a_path():
    source = "#[test]\nfn a() {}\n    #[tokio::test]\nasync fn b() {}\n// #[test]\n"
    assert count([("crates/x/src/lib.rs", source)]) == {"python": 0, "rust": 2}


@pytest.mark.parametrize("language", ["python", "rust"])
def test_one_test_fewer_than_the_base_branch_fails(language):
    before = {"python": 10, "rust": 10}
    now = before | {language: 9}
    assert len(shortfalls(now, {"python": 0, "rust": 0}, before)) == 1


def test_a_lowered_baseline_allows_fewer_tests():
    assert not shortfalls({"python": 9, "rust": 1}, {"python": 9, "rust": 1}, None)


@given(now=counts, baseline=counts, before=st.none() | counts)
def test_passes_exactly_when_no_count_is_below_its_floor(now, baseline, before):
    floors = [baseline] + ([before] if before else [])
    ok = all(now[language] >= floor[language] for floor in floors for language in now)
    assert (not shortfalls(now, baseline, before)) == ok
