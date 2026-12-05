# PodcastSource Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `PodcastSource` (supporting both RSS/Atom feeds and direct podcast audio URLs) and register `SourceType.PODCAST` in `MediaSourceFactory` via `app/container.py` to prove Open-Closed extensibility without editing `MediaSourceFactory`, `MediaIngestionTemplate`, or `IngestionMediaPreparer`.

**Architecture:** Extract a reusable SSRF-hardened async HTTP helper (`_safe_http.py`) built on `httpx.AsyncClient` routed through the existing `SafeEgressProxy` (`ssrf_guard.py`) with manual redirect validation, bounded raw-stream decompression (`aiter_raw()` + `zlib.decompressobj`), and dual timeouts (wall-clock + per-I/O). Build `PodcastSource` (`podcast_source.py`) using `defusedxml` (run via `asyncio.to_thread`), `validate_remote_media_url`, `validate_media_magic_bytes`, and per-instance resolution caching so `get_metadata()` never downloads full audio and `get_media()` downloads audio exactly once.

**Tech Stack:** Python 3.12, `httpx>=0.28`, `defusedxml>=0.7.1`, `zlib` (stdlib), `asyncio`, `pytest`, `pytest-asyncio`, `ruff`.

**Spec:** `docs/superpowers/specs/2026-12-05-podcast-source-design.md`

## Global Constraints

- **Open-Closed:** Do NOT modify `backend/app/application/factory.py`, `backend/app/domain/services/ingestion_template.py`, `backend/app/infrastructure/media/ingestion_media_preparer.py`, `backend/app/domain/ports/media_source.py`, or any `backend/app/api/*` file (`docs/openapi.json` remains unchanged).
- **Issue #49 SSRF / DNS rebinding / Redirects:** Reuse `validate_remote_media_url`, `is_public_address` (`app/domain/services/media_source_guard.py`), and `SafeEgressProxy` + `DEFAULT_ALLOWED_EGRESS_PORTS` (`app/infrastructure/adapters/ssrf_guard.py`) for both RSS feed fetches and audio enclosure/direct downloads. Never echo raw URLs or internal IPs in public error messages.
- **XML & Resource safety:** Use `defusedxml.ElementTree.fromstring(..., forbid_dtd=True, forbid_entities=True, forbid_external=True)` inside `asyncio.to_thread`. Enforce `effective_max_rss_bytes = min(max_rss_bytes, max_size_bytes)` (default `max_rss_bytes = 2 * 1024 * 1024`) and `max_size_bytes` on audio using `aiter_raw()` + bounded `zlib` decompression. Reject `NaN`/`inf`/negative duration. Enforce dual timeouts (`timeout_seconds = 180.0` total wall-clock, `io_timeout_seconds = 30.0` per-I/O).
- **Factory contract:** `IngestionMediaPreparer` calls `factory.create("podcast", lesson.media_path)` with 1 positional argument; `PodcastSource.__init__` must take `url: str` positionally and all config options as keyword-only arguments.
- **No double download:** `get_metadata()` must never download the full audio body; `get_media()` downloads the audio stream exactly once.
- **Error mapping:** `MediaDownloadError` for transient network/timeout/408/429/5xx; `InvalidMediaError` for permanent SSRF/DNS-rebinding/XML/XXE/4xx/duration/empty errors; `MediaTooLargeError` for size breaches; `UnsupportedMediaFormatError` for unsupported formats or magic-byte mismatches.
- **Code quality:** Must pass `ruff check .`, `ruff format --check .`, `python -m scripts.export_openapi --check`, and full `pytest` from `backend/`.

## Review Focus

- **Decompression bombs & hostile `Content-Encoding`:** A server returning a small gzip bomb that expands past `max_bytes`, raw RFC 1951 deflate, corrupted gzip bytes, or unsupported `Content-Encoding: br` (even when `Accept-Encoding: identity` was sent) must be stopped in bounded memory (`MediaTooLargeError` for bomb, `InvalidMediaError` for corrupt/unsupported encoding). → Pinned in Task 1.
- **Relative URLs in redirects & RSS enclosures (including protocol-relative SSRF):** Relative `Location: /v2/feed.xml` and `<enclosure url="/audio/ep1.mp3">` resolve against the final post-redirect URL, while protocol-relative `Location: //127.0.0.1/secret` or `<enclosure url="http://127.0.0.1/a.mp3">` is rejected with `InvalidMediaError`. → Pinned in Tasks 1 & 2.
- **Hostile/real-world RSS & namespaced Atom feeds:** Feeds containing non-audio enclosures (e.g., `image/jpeg`) before an audio enclosure, invalid/zero `length` (`"0"`, `"-5"`, `"abc"`), or default-namespaced Atom `<feed xmlns="http://www.w3.org/2005/Atom"><entry><link rel="enclosure" .../>` must skip images, fall back cleanly on bad `length`, and extract Atom enclosures. → Pinned in Tasks 2 & 3.
- **Trickle slow-loris timeout & concurrent `get_metadata()` calls:** A server trickling chunks slower than `timeout_seconds` must abort with `MediaDownloadError` even when each chunk arrives before `io_timeout_seconds`; concurrent `get_metadata()` calls on the same `PodcastSource` must share a lock and fetch the RSS feed only once. → Pinned in Tasks 1 & 3.
- **Untrusted audio URL paths for filename derivation:** URLs with no extension (`https://cdn.example.com/download?id=42`), trailing slash, or path traversal (`..%2Fevil.mp3`) must produce a sanitized filename passing `validate_media_filename` with the resolved format extension (e.g. `podcast.mp3`). → Pinned in Task 3.

---

### Task 1: Runtime Dependencies & `SafeHttpFetcher` (`_safe_http.py`)

**Files:**
- Modify: `backend/requirements.txt`
- Modify: `backend/requirements-dev.txt`
- Create: `backend/app/infrastructure/adapters/_safe_http.py`
- Create: `backend/tests/unit/ingestion/test_safe_http.py`

**Interfaces:**
- Consumes: `validate_remote_media_url` (`app/domain/services/media_source_guard.py`), `SafeEgressProxy`, `DEFAULT_ALLOWED_EGRESS_PORTS`, `HostPortResolver`, `Dialer` (`app/infrastructure/adapters/ssrf_guard.py`), `InvalidMediaError`, `MediaDownloadError`, `MediaTooLargeError` (`app/domain/exceptions`).
- Produces:
  - `DEFAULT_HTTP_TIMEOUT_SECONDS: float = 180.0`
  - `DEFAULT_HTTP_IO_TIMEOUT_SECONDS: float = 30.0`
  - `DEFAULT_MAX_REDIRECTS: int = 5`
  - `validate_egress_url(url: str, *, allowed_ports: frozenset[int] | None = DEFAULT_ALLOWED_EGRESS_PORTS) -> str`
  - `@dataclass(frozen=True) class HttpHeadResult`: `url: str`, `status_code: int`, `content_type: str`, `content_length: int | None`
  - `@dataclass(frozen=True) class HttpBodyResult`: `url: str`, `status_code: int`, `content_type: str`, `content_length: int | None`, `body: bytes`, `truncated: bool`
  - `class SafeHttpFetcher`:
    - `__init__(self, *, timeout_seconds: float = 180.0, io_timeout_seconds: float = 30.0, max_redirects: int = 5, allowed_ports: frozenset[int] | None = DEFAULT_ALLOWED_EGRESS_PORTS, resolve: HostPortResolver = default_resolve_host, dial: Dialer = default_dial, transport: httpx.AsyncBaseTransport | None = None, user_agent: str = "DictationWeb-PodcastIngestion/1.0") -> None`
    - `async def head(self, url: str) -> HttpHeadResult`
    - `async def get_bytes(self, url: str, *, max_bytes: int, accept_encoding: str = "identity") -> HttpBodyResult`
    - `async def probe_get(self, url: str, *, max_bytes: int, sniff_bytes: int = 16, should_read_full: Callable[[str, bytes], bool], accept_encoding: str = "gzip, deflate, identity") -> HttpBodyResult`

- [ ] **Step 1: Add `httpx>=0.28` and `defusedxml>=0.7.1` to `backend/requirements.txt` and deduplicate `backend/requirements-dev.txt`, then install `defusedxml` in `backend/.venv`**
  - Add `httpx>=0.28` and `defusedxml>=0.7.1` to `backend/requirements.txt`.
  - Remove duplicate `httpx>=0.28` from `backend/requirements-dev.txt` (it already has `-r requirements.txt`).
  - Run: `backend\.venv\Scripts\python.exe -m pip install "defusedxml>=0.7.1"`
  - Expected: `defusedxml` imports cleanly in `backend\.venv\Scripts\python.exe -c "import defusedxml.ElementTree"`.

- [ ] **Step 2: Write failing tests in `backend/tests/unit/ingestion/test_safe_http.py`**
  - `test_validate_egress_url_rejects_disallowed_schemes_hosts_and_ports`: checks `file:///etc/passwd`, `ftp://host/a.mp3`, `http://127.0.0.1/a.mp3`, `http://169.254.169.254/`, `http://example.com:8080/a.xml`, `http://user:pass@example.com/a.xml` raise `InvalidMediaError`.
  - `test_fetcher_follows_relative_redirect_and_blocks_ssrf_and_protocol_relative_redirects`: uses real `SafeEgressProxy` + local `asyncio` HTTP server with custom `resolve`/`dial`; verifies valid redirect (`302 -> /v2/audio.mp3`) succeeds, `302 -> http://127.0.0.1/secret` and `302 -> //127.0.0.1/secret` raise `InvalidMediaError("The media URL is not allowed")`, missing `Location` raises `MediaDownloadError`, and > `max_redirects` raises `InvalidMediaError`.
  - `test_fetcher_blocks_dns_rebinding_via_safe_egress_proxy`: `resolve` returns `["10.0.0.5"]` for a public hostname; verifies `SafeEgressProxy` sets `blocked_ssrf` and fetcher raises `InvalidMediaError("The media URL is not allowed")` (permanent, not `MediaDownloadError`) and never calls `dial`.
  - `test_fetcher_enforces_size_limit_for_content_length_chunked_and_gzip_bomb`: verifies `Content-Length > max_bytes`, chunked body > `max_bytes`, spoofed small `Content-Length` with larger body, and a real `gzip`-compressed payload whose wire size is < 1 KiB but decompressed size > `max_bytes` all raise `MediaTooLargeError` without decompressing the entire payload.
  - `test_fetcher_handles_valid_gzip_deflate_and_rejects_corrupt_or_unsupported_encoding`: verifies valid `gzip` and raw `deflate` responses decode correctly; corrupted gzip raises `InvalidMediaError`; unsupported `Content-Encoding: br` raises `InvalidMediaError`.
  - `test_fetcher_classifies_http_status_and_dual_timeouts`: verifies HTTP 429, 408, 503 raise `MediaDownloadError`; HTTP 404, 410 raise `InvalidMediaError`; slow-loris trickle server sending 1 byte every 0.08s with `timeout_seconds=0.2, io_timeout_seconds=1.0` aborts with `MediaDownloadError`; idle stall with `io_timeout_seconds=0.1` aborts with `MediaDownloadError`.
  - `test_probe_get_stops_early_when_callback_returns_false`: verifies `probe_get` reads only the leading chunk (`truncated=True`) and closes the stream without reading the rest of a multi-chunk body when `should_read_full` returns `False`, and reads full body (`truncated=False`) up to `max_bytes` when `True`.

- [ ] **Step 3: Run `test_safe_http.py` to verify RED**
  - Run: `backend\.venv\Scripts\python.exe -m pytest tests/unit/ingestion/test_safe_http.py -v` (from `backend/`)
  - Expected: FAIL (`ModuleNotFoundError: No module named 'app.infrastructure.adapters._safe_http'`).

- [ ] **Step 4: Implement `backend/app/infrastructure/adapters/_safe_http.py`**
  - Implement `validate_egress_url`, `HttpHeadResult`, `HttpBodyResult`, `_BoundedDecompressor` (wrapping `zlib.decompressobj` with `max_length=remaining + 1` and checking `unconsumed_tail` + raw wire cap), and `SafeHttpFetcher`.
  - Every request runs inside `async with asyncio.timeout(self._timeout_seconds):` and starts a `SafeEgressProxy` (unless a test-only `transport` was explicitly supplied, in which case static `validate_egress_url` + manual redirect checks still run on every hop!).
  - When `proxy is not None and proxy.blocked_ssrf`: always raise `InvalidMediaError("The media URL is not allowed")`.
  - Keep `head()` returning `HttpHeadResult` even on `405`/`501`/`403` so caller (`PodcastSource`) can gracefully fall back to `probe_get()`, while raising `MediaDownloadError` on 408/429/5xx and `InvalidMediaError` on other 4xx (e.g. 404/410/400).

- [ ] **Step 5: Run `test_safe_http.py` to verify GREEN**
  - Run: `backend\.venv\Scripts\python.exe -m pytest tests/unit/ingestion/test_safe_http.py -v`
  - Expected: All tests PASS.

- [ ] **Step 6: Commit Task 1**
  - `git add backend/requirements.txt backend/requirements-dev.txt backend/app/infrastructure/adapters/_safe_http.py backend/tests/unit/ingestion/test_safe_http.py`
  - `git commit -m "feat(ingestion): add SSRF-guarded SafeHttpFetcher with bounded streaming"`

---

### Task 2: Pure Podcast URL, Duration, and Safe RSS/Atom Parser (`podcast_source.py`)

**Files:**
- Create: `backend/app/infrastructure/adapters/sources/podcast_source.py`
- Replace: `backend/tests/unit/ingestion/test_podcast_source.py`

**Interfaces:**
- Consumes: `validate_egress_url` (`_safe_http.py`), `ALLOWED_MEDIA_FORMATS`, `ALLOWED_MEDIA_MIME_TYPES` (`app/domain/ports/media_source.py`), `validate_media_filename` (`app/domain/services/media_validation.py`), `defusedxml.ElementTree`.
- Produces:
  - `DEFAULT_MAX_RSS_BYTES: int = 2 * 1024 * 1024`
  - `@dataclass(frozen=True) class PodcastEpisode`: `audio_url: str`, `format: str`, `mime_type: str`, `filename: str`, `size_bytes: int | None`, `duration_seconds: float`, `title: str | None = None`
  - `validate_podcast_url(url: str) -> str`
  - `parse_itunes_duration(raw: str | None) -> float`
  - `parse_podcast_rss_episode(rss_xml: bytes | str, *, episode_index: int = 0, base_url: str | None = None, max_rss_bytes: int = DEFAULT_MAX_RSS_BYTES) -> PodcastEpisode`
  - `derive_safe_media_filename(audio_url: str, fmt: str) -> str`

- [ ] **Step 1: Replace legacy `backend/tests/unit/ingestion/test_podcast_source.py` with failing tests for the pure parser & validators**
  - `test_validate_podcast_url_accepts_public_http_https_and_strips_whitespace`
  - `test_validate_podcast_url_rejects_ssrf_and_invalid_urls` (empty, `ftp://`, `file://`, `localhost`, `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `[::1]`, `::ffff:127.0.0.1`, `user:pass@example.com`, port `:8080`)
  - `test_parse_itunes_duration_valid_formats` (`None`, `""`, `"   "` -> `0.0`; `"90"` -> `90.0`; `"90.5"` -> `90.5`; `"05:30"` -> `330.0`; `"01:02:03.5"` -> `3723.5`)
  - `test_parse_itunes_duration_rejects_nan_inf_negative_and_malformed` (`"NaN"`, `"nan"`, `"inf"`, `"-inf"`, `"-10"`, `"05:75"`, `"abc"`, `"1:2:3:4"` -> `InvalidMediaError`)
  - `test_parse_podcast_rss_episode_extracts_rss2_and_selects_episode_index` (RSS 2.0 with 2 items, skips leading `image/jpeg` enclosure, parses `length`, `type`, `<itunes:duration>`, `<title>`, tests `episode_index=0` and `episode_index=1`)
  - `test_parse_podcast_rss_episode_supports_namespaced_atom_feed` (Atom `<feed xmlns="http://www.w3.org/2005/Atom">` with `<link rel="enclosure" href="..." type="audio/mp4" length="1234"/>`)
  - `test_parse_podcast_rss_episode_resolves_relative_url_and_blocks_ssrf_enclosure` (`url="/audio/ep1.mp3"` with `base_url="https://feeds.example.com/show.xml"` -> `"https://feeds.example.com/audio/ep1.mp3"`; `url="http://127.0.0.1/secret.mp3"` and `url="file:///etc/passwd"` -> `InvalidMediaError`)
  - `test_parse_podcast_rss_episode_blocks_xxe_dtd_and_billion_laughs` (XML with `<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>` and Billion Laughs entity expansion -> `InvalidMediaError`)
  - `test_parse_podcast_rss_episode_rejects_oversized_empty_malformed_and_unsupported` (bytes > `max_rss_bytes` -> `MediaTooLargeError`; empty/malformed/no-enclosure/out-of-range `episode_index` -> `InvalidMediaError`; only `.ogg`/`audio/ogg` enclosures -> `UnsupportedMediaFormatError`; invalid `length="0"` / `"-5"` / `"abc"` -> `size_bytes=None`)
  - `test_derive_safe_media_filename_sanitizes_untrusted_paths` (`https://cdn.example.com/ep01.mp3` -> `"ep01.mp3"`; `https://cdn.example.com/download?id=42` -> `"podcast.mp3"`; `https://cdn.example.com/..%2F..%2Fetc/passwd` -> valid `validate_media_filename` ending with `.mp3`).

- [ ] **Step 2: Run `test_podcast_source.py` to verify RED**
  - Run: `backend\.venv\Scripts\python.exe -m pytest tests/unit/ingestion/test_podcast_source.py -v`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'app.infrastructure.adapters.sources.podcast_source'`).

- [ ] **Step 3: Implement pure validators & RSS/Atom parser in `backend/app/infrastructure/adapters/sources/podcast_source.py`**
  - Implement `validate_podcast_url`, `parse_itunes_duration`, `derive_safe_media_filename`, `PodcastEpisode`, format/MIME resolution helpers, and `parse_podcast_rss_episode` using `defusedxml.ElementTree.fromstring(raw_bytes, forbid_dtd=True, forbid_entities=True, forbid_external=True)`.
  - Ensure `parse_podcast_rss_episode` checks `episode_index >= 0`, validates `max_rss_bytes`, resolves relative enclosure URLs against `base_url`, validates every candidate enclosure URL with `validate_podcast_url`, and returns `PodcastEpisode`.

- [ ] **Step 4: Run `test_podcast_source.py` to verify GREEN**
  - Run: `backend\.venv\Scripts\python.exe -m pytest tests/unit/ingestion/test_podcast_source.py -v`
  - Expected: All parser & validator tests PASS.

- [ ] **Step 5: Commit Task 2**
  - `git add backend/app/infrastructure/adapters/sources/podcast_source.py backend/tests/unit/ingestion/test_podcast_source.py`
  - `git commit -m "feat(ingestion): add safe podcast RSS/Atom parser with XXE and duration guards"`

---

### Task 3: `PodcastSource(MediaSource)` Async Flow, No-Double-Download & Real SSRF Integration Tests

**Files:**
- Modify: `backend/app/infrastructure/adapters/sources/podcast_source.py`
- Modify: `backend/tests/unit/ingestion/test_podcast_source.py`

**Interfaces:**
- Consumes: `SafeHttpFetcher`, `HttpHeadResult`, `HttpBodyResult` (`_safe_http.py`), `MediaSource`, `MediaFile`, `MediaMetadata`, `ALLOWED_MEDIA_MIME_TYPES` (`app/domain/ports/media_source.py`), `HEADER_READ_BYTES`, `validate_media_magic_bytes`, `has_valid_magic_bytes` (`app/domain/services/media_validation.py`).
- Produces:
  - `class PodcastSource(MediaSource)`:
    - `__init__(self, url: str, *, max_size_bytes: int, episode_index: int = 0, timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS, io_timeout_seconds: float = DEFAULT_HTTP_IO_TIMEOUT_SECONDS, max_rss_bytes: int = DEFAULT_MAX_RSS_BYTES, max_redirects: int = DEFAULT_MAX_REDIRECTS, fetcher: SafeHttpFetcher | None = None) -> None`
    - `@property def url(self) -> str`
    - `async def get_metadata(self) -> MediaMetadata`
    - `async def get_media(self) -> MediaFile`

- [ ] **Step 1: Add failing async tests for `PodcastSource` in `backend/tests/unit/ingestion/test_podcast_source.py`**
  - `test_podcast_source_constructor_validates_arguments`: rejects `max_size_bytes <= 0`, `episode_index < 0`, `timeout_seconds` NaN/inf/<=0, `io_timeout_seconds` NaN/inf/<=0, `max_rss_bytes <= 0`, `max_redirects < 0`, and SSRF URLs.
  - `test_podcast_source_rss_with_length_downloads_audio_once`: RSS with `length="1024"` and `<itunes:duration>03:00</itunes:duration>`. Calls `get_metadata()` then `get_media()`. Asserts `get_metadata()` returns `size_bytes=1024, duration_seconds=180.0, format="mp3"` with 0 GETs to audio URL; `get_media()` downloads audio URL **exactly once** and returns valid `MediaFile`.
  - `test_podcast_source_rss_with_zero_length_uses_head_and_avoids_double_download`: RSS with `length="0"`. Tests both subcases: (a) enclosure `HEAD` returns `Content-Length: 2048` -> `size_bytes=2048`, audio `GET` count == 1; (b) enclosure `HEAD` returns `405` -> fallback positive estimate (`<= max_size_bytes`), audio `GET` count == 1.
  - `test_podcast_source_rss_rejects_oversized_enclosure_before_download`: RSS with `length > max_size_bytes` (or `HEAD Content-Length > max_size_bytes`) raises `MediaTooLargeError` in `get_metadata()` with 0 `GET`s to audio URL.
  - `test_podcast_source_direct_audio_head_and_head_405_fallback_never_double_download`: (a) Direct `.mp3` URL with working `HEAD` -> `get_metadata()` sends `HEAD` only, `get_media()` sends 1 `GET`; (b) Direct `.mp3` URL where `HEAD` returns `405` -> `get_metadata()` opens `probe_get` that stops after 16-byte sniff (`truncated=True`), `get_media()` sends 1 full `GET` (total full audio transfers == 1).
  - `test_podcast_source_rejects_fake_audio_magic_bytes_and_empty_audio`: server returns HTML bytes for `.mp3` -> `get_media()` raises `UnsupportedMediaFormatError`; server returns `0` bytes -> `InvalidMediaError`.
  - `test_podcast_source_concurrent_get_metadata_fetches_rss_once`: `asyncio.gather(source.get_metadata(), source.get_metadata())` fetches RSS feed only once (guarded by `asyncio.Lock`).
  - `test_podcast_source_real_ssrf_proxy_blocks_enclosure_dns_rebinding_and_redirect`: end-to-end test using real `SafeEgressProxy` + local `asyncio` HTTP servers: (a) public RSS feed points to an enclosure hostname that resolves to `127.0.0.1` -> `InvalidMediaError`; (b) public RSS feed points to an enclosure URL that `302`-redirects to `http://169.254.169.254/latest/meta-data/` -> `InvalidMediaError`.

- [ ] **Step 2: Run `test_podcast_source.py` to verify RED**
  - Run: `backend\.venv\Scripts\python.exe -m pytest tests/unit/ingestion/test_podcast_source.py -v`
  - Expected: FAIL (`ImportError: cannot import name 'PodcastSource'`).

- [ ] **Step 3: Implement `PodcastSource` in `backend/app/infrastructure/adapters/sources/podcast_source.py`**
  - Implement `_ResolvedTarget` frozen dataclass, `PodcastSource.__init__`, lazy/async lock `_resolve()`, `get_metadata()`, and `get_media()`.
  - Offload `parse_podcast_rss_episode` via `await asyncio.to_thread(...)`.
  - Re-validate `math.isfinite(duration) and duration >= 0` before building `MediaMetadata`.
  - Validate magic bytes with `validate_media_magic_bytes(target.format, result.body[:HEADER_READ_BYTES])` in `get_media()`.

- [ ] **Step 4: Run `test_podcast_source.py` to verify GREEN**
  - Run: `backend\.venv\Scripts\python.exe -m pytest tests/unit/ingestion/test_podcast_source.py -v`
  - Expected: All tests PASS.

- [ ] **Step 5: Commit Task 3**
  - `git add backend/app/infrastructure/adapters/sources/podcast_source.py backend/tests/unit/ingestion/test_podcast_source.py`
  - `git commit -m "feat(ingestion): implement PodcastSource with SSRF guard and single-pass download"`

---

### Task 4: Container Registration, `api-contract.md`, Factory & `IngestionMediaPreparer` Open-Closed Verification

**Files:**
- Modify: `backend/app/container.py`
- Modify: `docs/api-contract.md`
- Modify: `backend/tests/unit/ingestion/test_factory.py`
- Modify: `backend/tests/unit/ingestion/test_podcast_source.py`

**Interfaces:**
- Consumes: `PodcastSource` (`podcast_source.py`), `get_media_source_factory` (`app/container.py`), `StandardMediaIngestion` (`app/domain/services/ingestion_template.py`), `IngestionMediaPreparer` (`app/infrastructure/media/ingestion_media_preparer.py`).
- Produces: `SourceType.PODCAST` registered in `get_media_source_factory(settings)` wired with `max_size_bytes=settings.max_upload_size_mb * 1024 * 1024`.

- [ ] **Step 1: Add failing tests in `test_factory.py` and `test_podcast_source.py`**
  - In `backend/tests/unit/ingestion/test_factory.py`: add `test_container_wires_podcast_source_with_configured_upload_limit` asserting `factory.is_registered(SourceType.PODCAST)` and `factory.create(SourceType.PODCAST, "https://feeds.example.com/show.xml")` returns a `PodcastSource` with `max_size_bytes == settings.max_upload_size_mb * 1024 * 1024`.
  - In `backend/tests/unit/ingestion/test_podcast_source.py`: add Open-Closed end-to-end integration tests with `MediaSourceFactory` + `StandardMediaIngestion` + `FakeAudioProcessor` + `IngestionMediaPreparer`:
    - `test_podcast_source_works_end_to_end_with_ingestion_media_preparer`: runs `IngestionMediaPreparer.prepare(Lesson(source_type=SourceType.PODCAST, ...))` with a real `PodcastSource` (backed by a fake/local HTTP server) and asserts `PreparedMedia` has normalized audio + duration, and audio was downloaded only once.
    - `test_podcast_source_errors_map_correctly_in_ingestion_media_preparer`: asserts `MediaDownloadError` (timeout/503) becomes `MediaPreparationError(..., permanent=False)` and SSRF/XXE/`MediaTooLargeError` becomes `MediaPreparationError(..., permanent=True)` with no URL leaked.

- [ ] **Step 2: Run tests to verify RED**
  - Run: `backend\.venv\Scripts\python.exe -m pytest tests/unit/ingestion/test_factory.py tests/unit/ingestion/test_podcast_source.py -v`
  - Expected: FAIL (`UnsupportedSourceError` for `podcast` in `get_media_source_factory`).

- [ ] **Step 3: Register `SourceType.PODCAST` in `backend/app/container.py` and update `docs/api-contract.md`**
  - In `backend/app/container.py`: import `PodcastSource` and register `SourceType.PODCAST` in `get_media_source_factory()` using `functools.partial(PodcastSource, max_size_bytes=settings.max_upload_size_mb * 1024 * 1024)`.
  - In `docs/api-contract.md` (line 65): update `MEDIA_DOWNLOAD_ERROR` description to cover remote media sources (`yt-dlp`, podcast RSS/audio).

- [ ] **Step 4: Run full verification suite (Verification Before Completion)**
  - Run from `backend/`:
    - `backend\.venv\Scripts\python.exe -m pytest` (full backend suite)
    - `backend\.venv\Scripts\ruff.exe check .`
    - `backend\.venv\Scripts\ruff.exe format --check .`
    - `backend\.venv\Scripts\python.exe -m scripts.export_openapi --check`
  - Verify `git diff origin/develop -- backend/app/application/factory.py backend/app/domain/services/ingestion_template.py backend/app/infrastructure/media/ingestion_media_preparer.py` is completely empty (Open-Closed proof).
  - Expected: 0 failures, 0 lint/format errors, OpenAPI check passes.

- [ ] **Step 5: Commit Task 4 and docs**
  - `git add backend/app/container.py docs/api-contract.md backend/tests/unit/ingestion/test_factory.py backend/tests/unit/ingestion/test_podcast_source.py`
  - `git commit -m "feat(ingestion): register SourceType.PODCAST in container and verify OCP integration"`
