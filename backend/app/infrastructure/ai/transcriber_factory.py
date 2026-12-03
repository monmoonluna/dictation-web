"""The one place that turns `TRANSCRIBER_PROVIDER` into a concrete transcriber.

Shared by the API's composition root (`app/api/dependencies/transcription.py`)
and the worker's (`build_worker`, only when it has a real media preparer and no
transcriber was passed in). The default demo worker skips this factory and
uses `FakeTranscriber` directly, so
TRANSCRIBER_PROVIDER does not affect it. The result is the *undecorated*
transcriber; A's `CachedTranscriber` is wrapped around it by each composition root.
"""

from app.domain.ports.transcriber import TranscriberPort
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.ai.whisper_transcriber import WhisperTranscriber
from app.infrastructure.config.settings import Settings


def build_base_transcriber(settings: Settings) -> TranscriberPort:
    provider = settings.transcriber_provider.strip().lower()
    if provider == "fake":
        return FakeTranscriber()
    if provider == "whisper":
        # Building it is cheap: the model loads on the first transcription.
        return WhisperTranscriber(settings.transcriber_model)
    raise ValueError(
        f"Unknown TRANSCRIBER_PROVIDER {settings.transcriber_provider!r}; use 'whisper' or 'fake'"
    )
