"""Locate project data files in a checkout, an installed distribution, or a PyInstaller bundle."""

import sys
import sysconfig
from pathlib import Path


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_INSTALLED_DATA_ROOT = Path(sysconfig.get_path('data')) / 'share' / 'statemachine_designer'


def resource_path(*parts: str) -> Path:
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass is not None:
        bundled_path = Path(meipass).joinpath(*parts)
        if bundled_path.is_file():
            return bundled_path
    checkout_path = _PROJECT_ROOT.joinpath(*parts)
    if checkout_path.is_file():
        return checkout_path
    return _INSTALLED_DATA_ROOT.joinpath(*parts)
