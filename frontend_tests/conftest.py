"""pytest bootstrap for the frontend suite.

Importing ``fake_browser`` registers the fake ``browser`` package in
``sys.modules`` (module-level side effect, before any frontend module is
imported), and we put the ``frontend/`` directory on ``sys.path`` so the
Brython modules import each other the way they do in the browser.

No fixtures and no module-level functions here — project policy is that
every function is a method on a class; pytest collects plain ``Test*``
classes that build their own harness in ``setup_method``.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FRONTEND = os.path.join(REPO, "frontend")

sys.path.insert(0, HERE)
sys.path.insert(0, FRONTEND)

import fake_browser  # noqa: E402  (registers sys.modules["browser"] on import)
