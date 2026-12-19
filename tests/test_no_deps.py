"""The no-dependencies gate: the package imports nothing outside the standard library."""

import ast
import os
import sys
import unittest

PACKAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tapedeck")

# Fallback for interpreters without sys.stdlib_module_names (before 3.10).
FALLBACK = {
    "__future__", "abc", "argparse", "base64", "collections", "contextlib", "csv",
    "datetime", "difflib", "fnmatch", "gzip", "hashlib", "html", "http", "io",
    "json", "logging", "os", "pathlib", "random", "re", "shutil", "socket",
    "sqlite3", "ssl", "string", "subprocess", "sys", "tempfile", "textwrap",
    "threading", "time", "typing", "unittest", "urllib", "uuid", "warnings", "zlib",
}


def _stdlib():
    names = getattr(sys, "stdlib_module_names", None)
    return set(names) if names else FALLBACK


def _local_modules():
    return {name[:-3] for name in os.listdir(PACKAGE) if name.endswith(".py")}


def _imports(path):
    with open(path, "r", encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # a relative import inside the package
                continue
            if node.module:
                roots.add(node.module.split(".")[0])
    return roots


class NoThirdPartyImports(unittest.TestCase):
    def test_every_import_is_stdlib_or_local(self):
        allowed = _stdlib() | _local_modules()
        offenders = []
        for name in sorted(os.listdir(PACKAGE)):
            if not name.endswith(".py"):
                continue
            path = os.path.join(PACKAGE, name)
            for root in sorted(_imports(path)):
                if root not in allowed:
                    offenders.append("%s imports %s" % (name, root))
        self.assertEqual(offenders, [], "third-party imports found: %s" % offenders)

    def test_the_package_has_no_dependency_manifest(self):
        repo = os.path.dirname(PACKAGE)
        for name in ("requirements.txt", "setup.py", "pyproject.toml", "Pipfile"):
            self.assertFalse(
                os.path.exists(os.path.join(repo, name)),
                "%s would imply a runtime dependency" % name,
            )


if __name__ == "__main__":
    unittest.main()
