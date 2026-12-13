"""Smoke tests for the Arachne Spacecraft Laboratory package."""

import importlib

import asl


def test_package_version() -> None:
    """Verify that the package exposes a non-empty version string."""
    assert isinstance(asl.__version__, str)
    assert bool(asl.__version__)


def test_subpackages_import() -> None:
    """Verify that all expected subpackages import correctly."""
    subpackages: tuple[str, ...] = (
        "asl.engine",
        "asl.scenarios",
        "asl.scenarios.human",
        "asl.scenarios.alien",
        "asl.experiments",
    )
    for name in subpackages:
        module = importlib.import_module(name)
        assert module.__name__ == name
