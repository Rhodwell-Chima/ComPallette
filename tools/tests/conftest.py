"""Use one Tcl interpreter for all Windows UI tests."""

import pytest


@pytest.fixture(scope="session")
def desktop():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()
