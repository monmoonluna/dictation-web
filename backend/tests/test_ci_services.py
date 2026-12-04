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
import re
import shutil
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


# `os.getenv("X")`, `os.environ["X"]` and `os.environ.get("X")` all read a
# variable. Missing any one of the three would let a test skip in CI while this
# file reports that nothing skips.
ENV_READ = re.compile(r"""(?:getenv\(|environ\.get\(|environ\[)\s*["']([A-Z0-9_]+)["']""")


def re_findall_env_names(text: str) -> list[str]:
    return ENV_READ.findall(text)


def test_every_way_of_reading_an_env_var_is_recognised() -> None:
    """A test that guards on `environ.get` skips just as silently as one that
    guards on `getenv`, so all three spellings must be seen."""
    sample = """
    A = os.getenv("TEST_ONE")
    B = os.environ["TEST_TWO"]
    C = os.environ.get("TEST_THREE")
    D = os.getenv("TEST_FOUR", "default")
    """

    assert set(re_findall_env_names(sample)) == {
        "TEST_ONE",
        "TEST_TWO",
        "TEST_THREE",
        "TEST_FOUR",
    }


def test_ffmpeg_is_available_in_ci() -> None:
    """Real FFmpegAdapter tests skip locally when ffmpeg is absent, so CI must install it."""
    for binary in ("ffmpeg", "ffprobe"):
        assert shutil.which(binary) is not None, (
            f"{binary} is not installed in CI, so real FFmpegAdapter tests will skip "
            f"silently. Install ffmpeg in .github/workflows/ci.yml."
        )


def test_ytdlp_is_available_in_ci() -> None:
    """Real yt-dlp CLI parser tests skip locally when yt-dlp is absent, so CI must install it."""
    assert shutil.which("yt-dlp") is not None, (
        "yt-dlp binary is not installed in CI. Ensure yt-dlp is in backend/requirements.txt "
        "and installed via requirements-dev.txt in .github/workflows/ci.yml."
    )
    import yt_dlp.options

    assert callable(yt_dlp.options.create_parser)
