"""Build trusted roster plans from explicit selections in the local UI."""

from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator

from roster_plans import (Add, NewParticipant, Normalize, ParticipantSelector, PlanError, Remove,
                          SetFields, StrictModel, OptionalText)


Version = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Correction(ParticipantSelector):
    action: Literal["correct"]
    field: Literal["name", "program", "email"]
    value: OptionalText


class Normalization(ParticipantSelector):
    action: Literal["normalize"]
    fields: Annotated[list[Literal["name_capitalization", "email_whitespace"]], Field(min_length=1, max_length=2)]

    @model_validator(mode="after")
    def unique_fields(self):
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("Choose each normalization once")
        return self


class Archival(ParticipantSelector):
    action: Literal["archive"]
    confirmed_intent: Literal[True]


class Addition(StrictModel):
    action: Literal["add"]
    participants: Annotated[list[NewParticipant], Field(min_length=1, max_length=500)]


class PreviewRequest(StrictModel):
    version: Version
    command: Annotated[Correction | Normalization | Archival | Addition, Field(discriminator="action")]


class SelectedCorrection(SetFields):
    select: ParticipantSelector


class SelectedNormalization(Normalize):
    select: ParticipantSelector


class SelectedArchival(Remove):
    select: ParticipantSelector


class ControlPlan(StrictModel):
    # Kept separate from the research contract and existing stored plans.
    control_version: Literal[1] = 1
    operations: Annotated[
        list[Annotated[SelectedCorrection | SelectedNormalization | SelectedArchival | Add,
                       Field(discriminator="action")]],
        Field(min_length=1, max_length=20),
    ]


def correction(selection, field, value):
    if field == "name" and not value:
        raise PlanError("Enter the exact replacement name")
    try:
        return SelectedCorrection(action="set", select=selection, **{field: value})
    except ValidationError as exc:
        raise PlanError(exc.errors(include_url=False)[0]["msg"].removeprefix("Value error, ")) from exc


def compile_command(command):
    """Translate a structured operator choice without guessing its scope or meaning."""
    if isinstance(command, Addition):
        operation = Add(action="add", participants=command.participants)
    else:
        selection = ParticipantSelector(participant_ids=command.participant_ids)
        if isinstance(command, Correction):
            operation = correction(selection, command.field, command.value)
        elif isinstance(command, Normalization):
            operation = SelectedNormalization(action="normalize", select=selection, fields=command.fields)
        elif isinstance(command, Archival) and command.confirmed_intent is True:
            operation = SelectedArchival(action="remove", select=selection)
        else:
            raise PlanError("Choose an explicit supported roster action")
    return ControlPlan(operations=[operation])
