"""Word-level sequence alignment using deterministic dynamic programming."""

from collections.abc import Sequence

from app.domain.exceptions.practice_errors import InputTooLongError
from app.domain.value_objects.word_diff import WordDiffItem, WordOp

MAX_ALIGN_TOKENS = 500


class WordAligner:
    """Aligns reference and hypothesis word sequences into WordDiffItem entries."""

    def align(
        self,
        reference: Sequence[str],
        hypothesis: Sequence[str],
    ) -> list[WordDiffItem]:
        """Compute optimal word-level alignment with deterministic tie-breaking.

        Tie-break priority on equal edit cost: diagonal (correct/wrong) -> missing -> extra.
        """
        n = len(reference)
        m = len(hypothesis)
        if n > MAX_ALIGN_TOKENS or m > MAX_ALIGN_TOKENS:
            raise InputTooLongError(
                f"Input exceeds maximum of {MAX_ALIGN_TOKENS} tokens (got {max(n, m)})."
            )

        dp: list[list[int]] = [[0] * (m + 1) for _ in range(n + 1)]
        for i in range(1, n + 1):
            dp[i][0] = i
        for j in range(1, m + 1):
            dp[0][j] = j

        for i in range(1, n + 1):
            ref_word = reference[i - 1]
            for j in range(1, m + 1):
                hyp_word = hypothesis[j - 1]
                sub_cost = dp[i - 1][j - 1] + (0 if ref_word == hyp_word else 1)
                del_cost = dp[i - 1][j] + 1
                ins_cost = dp[i][j - 1] + 1
                dp[i][j] = min(sub_cost, del_cost, ins_cost)

        # Backtrack with fixed priority: diagonal -> missing (up) -> extra (left)
        raw_ops: list[tuple[WordOp, str | None, str | None]] = []
        i, j = n, m
        while i > 0 or j > 0:
            if i > 0 and j > 0:
                ref_word = reference[i - 1]
                hyp_word = hypothesis[j - 1]
                diag_cost = dp[i - 1][j - 1] + (0 if ref_word == hyp_word else 1)
                if dp[i][j] == diag_cost:
                    op = WordOp.CORRECT if ref_word == hyp_word else WordOp.WRONG
                    raw_ops.append((op, ref_word, hyp_word))
                    i -= 1
                    j -= 1
                    continue
            if i > 0 and dp[i][j] == dp[i - 1][j] + 1:
                raw_ops.append((WordOp.MISSING, reference[i - 1], None))
                i -= 1
                continue
            raw_ops.append((WordOp.EXTRA, None, hypothesis[j - 1]))
            j -= 1

        raw_ops.reverse()
        return [
            WordDiffItem(op=op, expected=expected, actual=actual, position=idx)
            for idx, (op, expected, actual) in enumerate(raw_ops)
        ]


def count_ops(diff: Sequence[WordDiffItem]) -> dict[str, int]:
    """Count occurrences of each WordOp, always returning all four keys."""
    counts = {op.value: 0 for op in WordOp}
    for item in diff:
        counts[item.op.value] += 1
    return counts
