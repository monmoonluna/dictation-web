"""Rules for where a lesson's media may come from (issue #49).

Two questions, both answered without any I/O so the API and the worker can
share the answers:

* Is this URL one the server may fetch? A user-supplied URL that points at the
  server's own network (cloud metadata at 169.254.169.254, localhost, a private
  range) turns the downloader into a proxy for the caller: SSRF.
* Is this address public? A harmless-looking name can still resolve to an
  internal address, so whoever opens the connection asks again with the
  resolved address, and again after every redirect.

Messages are fixed and never echo the URL: they reach `job.error` and
`lesson.error_message`.
"""

import ipaddress
import re
import uuid
from urllib.parse import urlsplit

from app.domain.exceptions import InvalidMediaError
from app.domain.ports.media_source import ALLOWED_MEDIA_FORMATS

ALLOWED_URL_SCHEMES = frozenset({"http", "https"})

# Names that only mean something inside a private network.
_INTERNAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")

_NAT64 = ipaddress.ip_network("64:ff9b::/96")

_NOT_A_URL = "The media URL must be an http or https URL"
_NOT_ALLOWED = "The media URL is not allowed"
_PATH_NOT_ALLOWED = "The media path is not allowed"
_BAD_EXTENSION = "The media file extension is not allowed"

# One file name, no folders: `<uuid>.<ext>` fits, `..`, `a/b` and `.env` do not.
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9]+)+")
_EXTENSION = re.compile(r"[a-z0-9]{1,10}")


def _embedded_ipv4(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """The IPv4 address an IPv6 one is a wrapper for, if any.

    `::ffff:127.0.0.1`, `2002:7f00:1::` and `64:ff9b::7f00:1` all reach
    127.0.0.1 while looking like ordinary IPv6.
    """
    if isinstance(ip, ipaddress.IPv4Address):
        return ip
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def is_public_address(address: str) -> bool:
    """True only for an address on the public internet.

    Anything that does not parse is not public: the caller is about to connect
    to it, so "unknown" must mean "no".
    """
    try:
        ip = _embedded_ipv4(ipaddress.ip_address(address))
    except ValueError:
        return False
    # `is_global` is False for loopback, private, link-local (169.254/16, the
    # metadata range), CGNAT, unspecified and reserved ranges.
    return ip.is_global and not ip.is_multicast


def _looks_numeric(label: str) -> bool:
    """`2130706433`, `0x7f000001` and `127.1` are IPv4 to the resolver."""
    return label.isdigit() or label.startswith("0x")


def validate_remote_media_url(url: str) -> str:
    """Refuse a URL the server must not fetch; return its host otherwise.

    This is the early, cheap half of the check: it sees only the text. The
    host still has to be resolved and re-checked with `is_public_address`
    where the download happens.
    """
    # Whitespace, control characters and backslashes are read differently by
    # different URL parsers; a URL two parsers disagree on is not checked at all.
    if not url or any(char <= " " or char == "\\" for char in url):
        raise InvalidMediaError(_NOT_A_URL)
    try:
        parts = urlsplit(url)
        _ = parts.port  # a malformed port raises here
        host = parts.hostname
    except ValueError as error:
        raise InvalidMediaError(_NOT_A_URL) from error

    if parts.scheme.lower() not in ALLOWED_URL_SCHEMES or not host:
        raise InvalidMediaError(_NOT_A_URL)
    if parts.username is not None or parts.password is not None:
        # `http://youtube.com@10.0.0.1/` reads as youtube.com to a human.
        raise InvalidMediaError(_NOT_ALLOWED)

    host = host.rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not is_public_address(host):
            raise InvalidMediaError(_NOT_ALLOWED)
        return host

    labels = host.split(".")
    if (
        len(labels) < 2  # `localhost`, `redis`, `db`: names from the local network
        or not all(labels)
        or _looks_numeric(labels[-1])
        or f".{host}".endswith(_INTERNAL_SUFFIXES)
    ):
        raise InvalidMediaError(_NOT_ALLOWED)
    return host


def owner_media_prefix(owner_id: object) -> str:
    """The folder under the media root that holds one user's uploads.

    Every server-issued `media_path` of a `local_file` lesson starts with it,
    which is what ties a file to its owner.
    """
    return str(owner_id)


def issue_local_media_path(owner_id: object, extension: str) -> str:
    """A fresh `media_path` for an upload: `<owner_id>/<uuid>.<ext>`.

    The upload endpoint writes the file here, under the media root, and hands
    the same string to `CreateLesson`. The name is the server's, so nothing of
    the client's file name reaches the disk except a checked extension.
    """
    ext = extension.lower().lstrip(".")
    if not _EXTENSION.fullmatch(ext):
        raise InvalidMediaError(_BAD_EXTENSION)
    return f"{owner_media_prefix(owner_id)}/{uuid.uuid4().hex}.{ext}"


def fetched_media_path(owner_id: object, lesson_id: object, extension: str) -> str:
    """Where the media fetched for a lesson from a remote URL is kept.

    `<owner_id>/<lesson_id>.<ext>`, so unlike an upload the name is **derived,
    not issued**: nobody has to record it anywhere. The worker writes here and
    the media route reads here, both computing the same string from the lesson
    they already hold, which is why serving audio for a `youtube` or `podcast`
    lesson needs no new column and no migration.

    One file per lesson, by construction: processing the same lesson again
    overwrites it instead of leaving an orphan behind.
    """
    ext = extension.lower().lstrip(".")
    if not _EXTENSION.fullmatch(ext):
        raise InvalidMediaError(_BAD_EXTENSION)
    return f"{owner_media_prefix(owner_id)}/{lesson_id}.{ext}"


def fetched_media_candidates(owner_id: object, lesson_id: object) -> tuple[str, ...]:
    """Every path `fetched_media_path` could have produced for this lesson.

    The extension is the one thing a reader cannot derive -- it came from the
    remote server's content type. Rather than store it, the reader tries the
    whole allowlist: the write side only ever uses an extension from that same
    allowlist (see `MEDIA_EXTENSIONS_BY_MIME_TYPE`), so this tuple cannot miss a
    file that exists. Four stat calls at worst, and the alternative was a new
    column on `lessons`.
    """
    return tuple(
        fetched_media_path(owner_id, lesson_id, extension)
        for extension in sorted(ALLOWED_MEDIA_FORMATS)
    )


def validate_owned_media_path(owner_id: object, media_path: str) -> str:
    """Refuse a `local_file` path that is not `<owner_id>/<file>`.

    Text only, like `validate_remote_media_url`: whoever creates the lesson is
    stopped here if the path is not one `issue_local_media_path` could have
    issued for this owner. The worker checks again against the real disk.
    """
    prefix, separator, name = media_path.partition("/")
    if not separator or prefix != owner_media_prefix(owner_id) or not _FILE_NAME.fullmatch(name):
        raise InvalidMediaError(_PATH_NOT_ALLOWED)
    return media_path
