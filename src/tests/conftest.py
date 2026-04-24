import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "regression: integration tests using real RAW files — skip in CI if files absent",
    )
