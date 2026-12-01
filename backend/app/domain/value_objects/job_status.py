"""Lifecycle codes of a processing job.

The values are upper case on purpose: the frontend (`JOB_STATUS` in
`job.types.ts`) uses exactly these strings, so the API can send them as is.
"""

from enum import StrEnum


class JobStatus(StrEnum):
    PENDING = "PENDING"
    DOWNLOADING = "DOWNLOADING"
    TRANSCRIBING = "TRANSCRIBING"
    SEGMENTING = "SEGMENTING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
