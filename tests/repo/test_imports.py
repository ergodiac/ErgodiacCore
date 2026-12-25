from importlib import import_module
from importlib.metadata import version

import pytest

from check_wheels import MODULES


@pytest.mark.parametrize("package", sorted(set(MODULES) - {"ergodiac-native"}))
def test_package_reports_its_version(package):
    assert import_module(MODULES[package]).__version__ == version(package)
