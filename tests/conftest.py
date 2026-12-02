import os
import tkinter as tk

import pytest


@pytest.fixture(scope='session')
def tk_session():
    if os.name != 'nt' and not os.environ.get('DISPLAY'):
        pytest.skip('GUI requires a display')
    root = tk.Tk()
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


