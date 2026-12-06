"""Write the OpenAPI contract to docs/openapi.json.

The contract rotted for four weeks because it was a thing someone had to
remember to do. This script plus the CI check in `.github/workflows/ci.yml`
makes it mechanical instead: change a route without regenerating and CI fails.

    python -m scripts.export_openapi            # write the file
    python -m scripts.export_openapi --check    # fail if it is out of date

Runs without a database: only the app object is built, no connection is opened.
"""

import argparse
import json
import os
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
CONTRACT_PATH = REPO_ROOT / "docs" / "openapi.json"

# Importing the app reads Settings, which requires DATABASE_URL. The value is
# never connected to here, so a placeholder keeps the script runnable in CI.
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://unused:unused@localhost:5432/unused")
os.environ.setdefault("SECRET_KEY", "unused-for-contract-export")


def render() -> str:
    from app.main import create_app

    return json.dumps(create_app().openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 when docs/openapi.json differs from the app",
    )
    args = parser.parse_args()

    rendered = render()

    if not args.check:
        CONTRACT_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONTRACT_PATH.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"wrote {CONTRACT_PATH.relative_to(REPO_ROOT)}")
        return 0

    if not CONTRACT_PATH.exists():
        print(f"{CONTRACT_PATH} is missing. Run: python -m scripts.export_openapi")
        return 1

    if CONTRACT_PATH.read_text(encoding="utf-8") != rendered:
        print(
            "docs/openapi.json is out of date.\n"
            "Run `python -m scripts.export_openapi` in backend/ and commit the result."
        )
        return 1

    print("docs/openapi.json is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
