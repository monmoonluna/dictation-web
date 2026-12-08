"""The segmenting pipeline: from transcript or captions to sentences."""

from app.application.pipeline.align_timestamps import AlignTimestamps
from app.application.pipeline.clean_text import CleanText
from app.application.pipeline.drop_music_tags import DropMusicTags
from app.application.pipeline.handler import PipelineHandler, link
from app.application.pipeline.merge_short_captions import MergeShortCaptions
from app.application.pipeline.merge_short_or_split_long import MergeShortOrSplitLong
from app.application.pipeline.split_sentences import SplitSentences
from app.application.pipeline.validate_timestamps import ValidateTimestamps


def build_segmenting_pipeline() -> PipelineHandler:
    """The fixed order of the steps. Whether a step works is the step's own decision."""
    return link(
        CleanText(),
        DropMusicTags(),
        SplitSentences(),
        MergeShortOrSplitLong(),
        MergeShortCaptions(),
        AlignTimestamps(),
        ValidateTimestamps(),
    )
