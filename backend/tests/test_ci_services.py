"""Guard: in CI, the integration tests must actually run.

`tests/integration/*` and the Redis tests skip themselves when
`TEST_DATABASE_URL` / `TEST_REDIS_URL` are unset. That is right on a laptop
and wrong in CI: a skipped test reports green, so a broken adapter can stay
merged for a week. `ForbiddenError` returned 400 for two weeks for exactly
this kind of reason, and C's three Redis tests were skipping in CI until the
service was added.

These tests fail only in CI, where `CI=true` is set by the workflow. Locally
they skip, so nobody needs Redis installed to run `pytest`.
"""

import os
from pathlib import Path

import pytest

REQUIRED_SERVICE_VARS = ["TEST_DATABASE_URL", "TEST_REDIS_URL"]

in_ci = os.getenv("CI", "").lower() in {"1", "true", "yes"}

pytestmark = pytest.mark.skipif(not in_ci, reason="only meaningful inside CI")


@pytest.mark.parametrize("name", REQUIRED_SERVICE_VARS)
def test_the_service_url_is_set_in_ci(name: str) -> None:
    """Without this, adding an integration test to CI is a no-op."""
    value = os.getenv(name)

    assert value, (
        f"{name} is not set, so every test that needs it will skip and CI will "
        f"still be green. Add the service to .github/workflows/ci.yml."
    )


def test_no_integration_test_is_skipped_for_a_missing_service() -> None:
    """Every skip marker in tests/integration must key off a var CI provides.

    Reads the files rather than the collected markers, so a test file added
    with a brand new `TEST_SOMETHING_URL` guard is caught here instead of
    quietly skipping for the rest of the project.
    """
    integration = Path(__file__).parent / "integration"
    unknown: dict[str, set[str]] = {}

    for path in sorted(integration.rglob("test_*.py")):
        text = path.read_text(encoding="utf-8")
        for name in set(re_findall_env_names(text)):
            if name.startswith("TEST_") and name not in REQUIRED_SERVICE_VARS:
                unknown.setdefault(path.name, set()).add(name)

    assert not unknown, (
        f"These integration tests guard on an environment variable CI does not "
        f"provide, so they skip silently: {unknown}. Either add the service to "
        f"the workflow and list the variable in REQUIRED_SERVICE_VARS, or drop "
        f"the guard."
    )


def re_findall_env_names(text: str) -> list[str]:
    import re

    return re.findall(r"""getenv\(\s*["']([A-Z0-9_]+)["']""", text) + re.findall(
        r"""environ\[\s*["']([A-Z0-9_]+)["']\s*\]""", text
    )
