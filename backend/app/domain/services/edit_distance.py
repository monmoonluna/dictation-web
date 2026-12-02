"""Generic Levenshtein edit distance algorithm."""

from collections.abc import Sequence


def levenshtein_distance[T](a: Sequence[T], b: Sequence[T]) -> int:
    """Compute the minimum single-element edit distance between two sequences."""
    if len(a) < len(b):
        a, b = b, a

    if not b:
        return len(a)

    previous = list(range(len(b) + 1))
    for i, item_a in enumerate(a, start=1):
        current = [i]
        for j, item_b in enumerate(b, start=1):
            insert_cost = current[j - 1] + 1
            delete_cost = previous[j] + 1
            sub_cost = previous[j - 1] + (0 if item_a == item_b else 1)
            current.append(min(insert_cost, delete_cost, sub_cost))
        previous = current

    return previous[-1]
