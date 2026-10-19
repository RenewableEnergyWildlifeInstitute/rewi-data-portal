"""Make docs/tools importable for the docs tooling tests.

Run from the repo root: ``python3 -m pytest docs/tools/tests``. The tests
need only PyYAML and jsonschema (frictionless is optional; the example test
skips without it), so they run in the docs venv or CI's plain Python.
"""
import os
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
