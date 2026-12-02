"""The chain itself: order, skipping, and passing on (Chain of Responsibility)."""

from app.application.pipeline.context import Piece, PipelineContext
from app.application.pipeline.handler import PipelineHandler, link
from app.domain.ports.transcriber import TranscriptSegment


class Step(PipelineHandler):
    def __init__(self, name: str, log: list[str], applies: bool = True) -> None:
        super().__init__()
        self.name, self.log, self._applies = name, log, applies

    def applies_to(self, context: PipelineContext) -> bool:
        return self._applies

    def process(self, context: PipelineContext) -> None:
        self.log.append(self.name)


def test_steps_run_in_the_linked_order() -> None:
    log: list[str] = []

    link(Step("a", log), Step("b", log), Step("c", log)).handle(PipelineContext(1.0))

    assert log == ["a", "b", "c"]


def test_a_step_that_skips_still_calls_the_next_one() -> None:
    log: list[str] = []

    link(Step("a", log), Step("b", log, applies=False), Step("c", log)).handle(PipelineContext(1.0))

    assert log == ["a", "c"]


def test_a_context_is_built_from_transcript_segments() -> None:
    context = PipelineContext.from_segments([TranscriptSegment("Hi.", 0.5, 1.0)], 4.0)

    assert context.duration_seconds == 4.0
    assert context.pieces == [Piece("Hi.", 0.5, 1.0)]
    assert context.sentences == [] and context.warnings == []
