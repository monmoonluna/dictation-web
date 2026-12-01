"""ProcessMediaCommand: the "order slip" that travels through the queue."""

import dataclasses
import uuid

import pytest

from app.application.commands.process_media import ProcessMediaCommand
from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobError


def test_a_command_carries_only_the_job_id_and_the_attempt_number() -> None:
    job_id = uuid.uuid4()

    command = ProcessMediaCommand(job_id=job_id, attempt=2)

    assert command.job_id == job_id
    assert command.attempt == 2


def test_a_command_cannot_be_changed_after_it_is_created() -> None:
    command = ProcessMediaCommand(job_id=uuid.uuid4(), attempt=1)

    with pytest.raises(dataclasses.FrozenInstanceError):
        command.attempt = 5  # type: ignore[misc]


def test_two_commands_with_the_same_data_are_equal() -> None:
    job_id = uuid.uuid4()

    assert ProcessMediaCommand(job_id, 1) == ProcessMediaCommand(job_id, 1)
    assert ProcessMediaCommand(job_id, 1) != ProcessMediaCommand(job_id, 2)


@pytest.mark.parametrize("attempt", [0, -1])
def test_the_attempt_number_starts_at_one(attempt: int) -> None:
    with pytest.raises(InvalidJobError):
        ProcessMediaCommand(job_id=uuid.uuid4(), attempt=attempt)


def test_a_command_is_built_from_a_job_with_its_current_attempt() -> None:
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())

    command = ProcessMediaCommand.for_job(job)

    assert command == ProcessMediaCommand(job_id=job.id, attempt=1)


@pytest.mark.parametrize("attempt", ["2", True, 2.5, None])
def test_the_attempt_number_must_be_a_real_integer(attempt: object) -> None:
    # Same rule as Job: a bool or a float is not a count, and a bad value is a
    # domain error, not a TypeError from comparing a str with an int.
    with pytest.raises(InvalidJobError):
        ProcessMediaCommand(job_id=uuid.uuid4(), attempt=attempt)  # type: ignore[arg-type]


def test_the_job_id_must_be_a_uuid() -> None:
    with pytest.raises(InvalidJobError):
        ProcessMediaCommand(job_id="not-a-uuid", attempt=1)  # type: ignore[arg-type]
