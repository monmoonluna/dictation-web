"""Chain of Responsibility: the base step.

Each step decides for itself (`applies_to`) whether to work or to skip, then calls
the next one. The caller only knows the first step. Steps keep no data of their own
(everything is in PipelineContext), so one chain serves every job.
"""

from abc import ABC, abstractmethod

from app.application.pipeline.context import PipelineContext


class PipelineHandler(ABC):
    def __init__(self) -> None:
        self._next: PipelineHandler | None = None

    def set_next(self, following: "PipelineHandler") -> "PipelineHandler":
        self._next = following
        return following

    def handle(self, context: PipelineContext) -> None:
        if self.applies_to(context):
            self.process(context)
        if self._next is not None:
            self._next.handle(context)

    def applies_to(self, context: PipelineContext) -> bool:
        return bool(context.pieces)

    @abstractmethod
    def process(self, context: PipelineContext) -> None:
        """Do this step's work on the context."""


def link(first: PipelineHandler, *rest: PipelineHandler) -> PipelineHandler:
    """Join the steps in order and return the head of the chain."""
    current = first
    for step in rest:
        current = current.set_next(step)
    return first
