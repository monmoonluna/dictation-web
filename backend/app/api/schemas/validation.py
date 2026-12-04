"""Shared input guards for the request schemas.

Three kinds of value used to reach Postgres unchecked and come back as a 500
instead of a 422: a NUL byte, which a `text` or `varchar` column rejects
outright; a string longer than the column it lands in; and an integer wider
than `integer` or `bigint`. The annotated types here are the schema-level
answer, so such a request is turned away before any query runs.

Lengths mirror the columns these values are written to.
"""

from typing import Annotated

from pydantic import AfterValidator, Field

# Postgres integer widths. LIMIT/OFFSET lands in `bigint`, while
# `attempts.sentence_index` is a plain `integer`.
MAX_BIGINT = 2**63 - 1
MAX_INT32 = 2**31 - 1

NUL = "\x00"

MAX_NAME_LENGTH = 100
MAX_SEARCH_LENGTH = 200
MAX_TAG_LENGTH = 50
MAX_MEDIA_PATH_LENGTH = 500
MAX_LANGUAGE_LENGTH = 10
MAX_MODE_LENGTH = 32
MAX_DIFFICULTY_LENGTH = 32
MAX_STRATEGY_LENGTH = 64


def reject_nul(value: str) -> str:
    """Refuse the one character Postgres cannot store in a text column."""
    if NUL in value:
        raise ValueError("must not contain the NUL character (U+0000)")
    return value


NoNul = AfterValidator(reject_nul)

NameText = Annotated[str, Field(max_length=MAX_NAME_LENGTH), NoNul]
SearchText = Annotated[str, Field(max_length=MAX_SEARCH_LENGTH), NoNul]
MediaPathText = Annotated[str, Field(max_length=MAX_MEDIA_PATH_LENGTH), NoNul]
LanguageText = Annotated[str, Field(max_length=MAX_LANGUAGE_LENGTH), NoNul]
ModeText = Annotated[str, Field(max_length=MAX_MODE_LENGTH), NoNul]
DifficultyText = Annotated[str, Field(max_length=MAX_DIFFICULTY_LENGTH), NoNul]
StrategyText = Annotated[str, Field(max_length=MAX_STRATEGY_LENGTH), NoNul]
TagText = Annotated[str, Field(min_length=1, max_length=MAX_TAG_LENGTH), NoNul]

# `typed_text` goes into an unbounded `text` column, so only NUL is a problem;
# its length is capped by the scoring limit where the field is declared.
NulFreeText = Annotated[str, NoNul]

SentenceIndex = Annotated[int, Field(ge=0, le=MAX_INT32)]
Offset = Annotated[int, Field(ge=0, le=MAX_BIGINT)]
