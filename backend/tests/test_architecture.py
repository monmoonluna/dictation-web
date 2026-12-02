"""Hexagonal Architecture guard: dependencies point inward only.

    domain  <-  application  <-  infrastructure / api / worker

The domain and the application layer describe *what* the system does through
ports. They must never import a technology (Redis, SQLAlchemy, Celery, FastAPI,
Whisper, FFmpeg) or an adapter layer. This test reads the imports of every file
and fails the moment someone breaks that, so the architecture claim made in the
report is checked by a test instead of by trust.
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"

TECHNOLOGIES = (
    "redis",
    "sqlalchemy",
    "celery",
    "fastapi",
    "starlette",
    "faster_whisper",
    "whisper",
    "ffmpeg",
    "yt_dlp",
)
ADAPTER_LAYERS = ("app.infrastructure", "app.api", "app.worker")

FORBIDDEN = {
    "domain": (*TECHNOLOGIES, *ADAPTER_LAYERS, "app.application"),
    "application": (*TECHNOLOGIES, *ADAPTER_LAYERS),
}


def _base_of(node: ast.ImportFrom, package: str) -> str | None:
    """The absolute module a `from ... import` reads from; relative ones use `package`."""
    if node.level == 0:
        return node.module
    if not package:
        return None
    parts = package.split(".")
    if node.level - 1 > len(parts) - 1:
        return None
    base = ".".join(parts[: len(parts) - (node.level - 1)])
    return f"{base}.{node.module}" if node.module else base


def imported_modules(source: str, package: str = "") -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and (base := _base_of(node, package)):
            modules.add(base)
            # `from app import infrastructure` imports the module app.infrastructure.
            modules.update(f"{base}.{alias.name}" for alias in node.names if alias.name != "*")
    return modules


def _is_forbidden(module: str, forbidden: tuple[str, ...]) -> bool:
    return any(module == name or module.startswith(f"{name}.") for name in forbidden)


def violations(source: str, forbidden: tuple[str, ...], package: str = "") -> list[str]:
    hits = {m for m in imported_modules(source, package) if _is_forbidden(m, forbidden)}
    # Report each import once: drop `a.b.c.Name` when `a.b.c` is already reported.
    return sorted(m for m in hits if not any(m.startswith(f"{other}.") for other in hits))


# --- the scanner itself must be able to see a violation ---------------------


def test_the_scanner_catches_a_forbidden_import() -> None:
    source = "import redis\nfrom app.infrastructure.memory import x\nimport json\n"

    assert violations(source, FORBIDDEN["domain"]) == ["app.infrastructure.memory", "redis"]


def test_the_scanner_catches_an_import_hidden_inside_a_function() -> None:
    source = "def f():\n    from sqlalchemy import text\n"

    assert violations(source, FORBIDDEN["application"]) == ["sqlalchemy"]


def test_the_scanner_catches_a_layer_imported_as_a_name_from_its_package() -> None:
    source = "from app import infrastructure\n"

    assert violations(source, FORBIDDEN["domain"]) == ["app.infrastructure"]


def test_the_scanner_resolves_relative_imports_from_the_file_location() -> None:
    # In app/domain/entities/, "..." is `app`, so this is app.infrastructure.memory.
    source = "from ...infrastructure.memory import y\nfrom . import job_states\n"

    found = violations(source, FORBIDDEN["domain"], package="app.domain.entities")

    assert found == ["app.infrastructure.memory"]


def test_the_scanner_does_not_confuse_similar_names() -> None:
    source = "import redistribution\nfrom app.applications import y\n"

    assert violations(source, FORBIDDEN["domain"]) == []


# --- the real code ----------------------------------------------------------


@pytest.mark.parametrize("layer", sorted(FORBIDDEN))
def test_the_layer_has_files_to_check(layer: str) -> None:
    assert list((APP / layer).rglob("*.py")), f"no files found under app/{layer}"


def _package(path: Path) -> str:
    """app/domain/entities/job.py -> "app.domain.entities" (for relative imports)."""
    return ".".join(path.parent.relative_to(APP.parent).parts)


@pytest.mark.parametrize("layer", sorted(FORBIDDEN))
def test_no_layer_imports_something_it_must_not_know(layer: str) -> None:
    found = {
        str(path.relative_to(APP)): bad
        for path in sorted((APP / layer).rglob("*.py"))
        if (bad := violations(path.read_text(encoding="utf-8"), FORBIDDEN[layer], _package(path)))
    }

    assert found == {}, f"app/{layer} imports what it must not: {found}"
