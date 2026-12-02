"""Origin of a media source, used by MediaSourceFactory."""

from enum import StrEnum


class SourceType(StrEnum):
    LOCAL_FILE = "local_file"
    YOUTUBE = "youtube"
    PODCAST = "podcast"
