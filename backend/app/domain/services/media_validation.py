"""Pure media validation rules shared by upload ingestion and local file sources.

No I/O lives here so both the API upload path and `LocalFileSource` enforce the
exact same filename, extension, and magic-byte rules.
"""

from __future__ import annotations

from app.domain.exceptions import InvalidMediaError, UnsupportedMediaFormatError
from app.domain.ports.media_source import ALLOWED_MEDIA_MIME_TYPES

HEADER_READ_BYTES: int = 16


def validate_media_filename(filename: str) -> str:
    """Refuse empty, dot-only, NUL-containing, or path-separating filenames."""
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or "\x00" in filename
        or filename in {".", ".."}
    ):
        raise InvalidMediaError("Invalid media filename")
    return filename


def extract_media_format(filename: str) -> str:
    """Validate `filename` and return its normalized allowlisted extension."""
    name = validate_media_filename(filename)
    if "." not in name:
        raise UnsupportedMediaFormatError("File must have a valid extension")
    stem, ext = name.rsplit(".", 1)
    if not stem.strip():
        raise InvalidMediaError("Invalid media filename")
    ext = ext.strip().lower()
    if ext not in ALLOWED_MEDIA_MIME_TYPES:
        allowed = ", ".join(sorted(ALLOWED_MEDIA_MIME_TYPES))
        raise UnsupportedMediaFormatError(
            f"Unsupported media format '{ext}'. Allowed formats: {allowed}"
        )
    return ext


def has_valid_magic_bytes(fmt: str, header: bytes) -> bool:
    """Verify that the leading bytes match the declared container format."""
    if fmt == "mp3":
        return header.startswith(b"ID3") or (
            len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0
        )
    if fmt == "wav":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    if fmt in {"mp4", "m4a"}:
        return len(header) >= 8 and header[4:8] == b"ftyp"
    return False


def validate_media_magic_bytes(fmt: str, header: bytes) -> None:
    """Raise `UnsupportedMediaFormatError` when header bytes do not match `fmt`."""
    if not has_valid_magic_bytes(fmt, header):
        raise UnsupportedMediaFormatError(f"File header does not match declared format '{fmt}'")
