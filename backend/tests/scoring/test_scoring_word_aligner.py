"""Unit tests for WordAligner and count_ops."""

import time

import pytest

from app.domain.exceptions.practice_errors import InputTooLongError
from app.domain.services.word_aligner import MAX_ALIGN_TOKENS, WordAligner, count_ops
from app.domain.value_objects.word_diff import WordOp


def test_align_identical_sequences() -> None:
    aligner = WordAligner()
    diff = aligner.align(["hello", "world"], ["hello", "world"])

    assert len(diff) == 2
    assert all(item.op == WordOp.CORRECT for item in diff)
    assert count_ops(diff) == {"correct": 2, "wrong": 0, "missing": 0, "extra": 0}


def test_align_missing_word() -> None:
    aligner = WordAligner()
    diff = aligner.align(["a", "b", "c"], ["a", "c"])

    assert [(d.op, d.expected, d.actual) for d in diff] == [
        (WordOp.CORRECT, "a", "a"),
        (WordOp.MISSING, "b", None),
        (WordOp.CORRECT, "c", "c"),
    ]


def test_align_extra_word() -> None:
    aligner = WordAligner()
    diff = aligner.align(["a", "c"], ["a", "b", "c"])

    assert [(d.op, d.expected, d.actual) for d in diff] == [
        (WordOp.CORRECT, "a", "a"),
        (WordOp.EXTRA, None, "b"),
        (WordOp.CORRECT, "c", "c"),
    ]


def test_align_wrong_word() -> None:
    aligner = WordAligner()
    diff = aligner.align(["a", "b", "c"], ["a", "x", "c"])

    assert [(d.op, d.expected, d.actual) for d in diff] == [
        (WordOp.CORRECT, "a", "a"),
        (WordOp.WRONG, "b", "x"),
        (WordOp.CORRECT, "c", "c"),
    ]


def test_align_swapped_words() -> None:
    aligner = WordAligner()
    diff = aligner.align(["a", "b"], ["b", "a"])

    assert len(diff) >= 2
    assert [d.position for d in diff] == list(range(len(diff)))


def test_align_empty_sequences() -> None:
    aligner = WordAligner()
    assert aligner.align([], []) == []
    assert count_ops([]) == {"correct": 0, "wrong": 0, "missing": 0, "extra": 0}

    only_ref = aligner.align(["a", "b"], [])
    assert [d.op for d in only_ref] == [WordOp.MISSING, WordOp.MISSING]

    only_hyp = aligner.align([], ["x", "y"])
    assert [d.op for d in only_hyp] == [WordOp.EXTRA, WordOp.EXTRA]


def test_align_golden_case() -> None:
    aligner = WordAligner()
    ref = ["she", "sells", "sea", "shells", "by", "the", "sea", "shore"]
    hyp = ["she", "sell", "sea", "shells", "by", "sea", "shore"]

    diff = aligner.align(ref, hyp)
    assert [(d.op, d.expected, d.actual, d.position) for d in diff] == [
        (WordOp.CORRECT, "she", "she", 0),
        (WordOp.WRONG, "sells", "sell", 1),
        (WordOp.CORRECT, "sea", "sea", 2),
        (WordOp.CORRECT, "shells", "shells", 3),
        (WordOp.CORRECT, "by", "by", 4),
        (WordOp.MISSING, "the", None, 5),
        (WordOp.CORRECT, "sea", "sea", 6),
        (WordOp.CORRECT, "shore", "shore", 7),
    ]
    assert count_ops(diff) == {"correct": 6, "wrong": 1, "missing": 1, "extra": 0}


def test_align_is_deterministic_and_fast_for_200_words() -> None:
    aligner = WordAligner()
    ref = [f"w{i}" for i in range(200)]
    hyp = [f"w{i}" if i % 10 != 0 else f"x{i}" for i in range(200)]

    start = time.perf_counter()
    first = aligner.align(ref, hyp)
    elapsed = time.perf_counter() - start
    second = aligner.align(ref, hyp)

    assert elapsed < 1.0
    assert first == second


def test_align_rejects_input_exceeding_max_tokens() -> None:
    aligner = WordAligner()
    too_long = ["word"] * (MAX_ALIGN_TOKENS + 1)

    with pytest.raises(InputTooLongError) as exc_info:
        aligner.align(too_long, ["word"])

    assert exc_info.value.code == "INPUT_TOO_LONG"
