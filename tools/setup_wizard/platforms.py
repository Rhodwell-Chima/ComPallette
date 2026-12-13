"""Select the native setup host without importing foreign OS facilities."""

import sys


def current():
    if sys.platform == "win32":
        from . import windows

        return windows
    if sys.platform.startswith("linux"):
        from . import linux

        return linux
    raise ValueError("The setup wizard supports Windows and Linux.")
