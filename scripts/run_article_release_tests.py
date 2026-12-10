"""Critical article release regressions; short-news suites run in independent CI."""
import unittest

SHORT_ONLY_MODULES = frozenset({"test_briefs", "test_brief_release_schedule"})


def article_suite(loader=None):
    loader = loader or unittest.TestLoader()
    suite = unittest.TestSuite()
    # Discover all other modules, including editorial routing and shared guards.
    from pathlib import Path
    for path in sorted(Path("tests").glob("test_*.py")):
        if path.stem not in SHORT_ONLY_MODULES:
            suite.addTests(loader.discover("tests", pattern=path.name))
    return suite


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=1).run(article_suite())
    raise SystemExit(0 if result.wasSuccessful() else 1)
