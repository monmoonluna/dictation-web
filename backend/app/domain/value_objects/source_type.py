"""Origin of a lesson's media, shared by Lesson and MediaSourceFactory."""

from enum import StrEnum


class SourceType(StrEnum):
    LOCAL_FILE = "local_file"
    YOUTUBE = "youtube"
    PODCAST = "podcast"
