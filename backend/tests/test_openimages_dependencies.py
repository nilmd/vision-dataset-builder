"""Verify actionable diagnostics for missing or incompatible acquisition dependencies."""
import unittest
from unittest.mock import patch
from vdb.openimages import acquire


class DependencyDiagnosticsTests(unittest.TestCase):
    def test_missing_fiftyone_reports_installation(self):
        with patch("builtins.__import__", side_effect=ModuleNotFoundError("No module named 'fiftyone'", name="fiftyone")):
            with self.assertRaisesRegex(RuntimeError, "Install backend/requirements-openimages.txt"):
                next(acquire({}, "test"))

    def test_transitive_import_error_preserved(self):
        with patch("builtins.__import__", side_effect=ImportError("cannot import name 'ExecutionContext' from 'graphql.execution'")):
            with self.assertRaisesRegex(RuntimeError, "ExecutionContext"):
                next(acquire({}, "test"))

    def test_transitive_missing_dependency_preserved(self):
        with patch("builtins.__import__", side_effect=ModuleNotFoundError("No module named 'strawberry'", name="strawberry")):
            with self.assertRaisesRegex(RuntimeError, "strawberry"):
                next(acquire({}, "test"))
