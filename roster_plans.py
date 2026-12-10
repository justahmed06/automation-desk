"""Typed roster plans and deterministic preview calculation."""

from collections import defaultdict
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, WrapValidator, model_validator

import rules


Fields = Literal["student_id", "name", "program", "email"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
OptionalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)]
def _validate_student_id(value, handler):
    try:
        return handler(value)
    except ValidationError as exc:
        raise ValueError("Student ID contains an invalid character or length for a filename. "
                         "Start with a letter or digit and use up to 64 letters, digits, periods, hyphens or underscores.") from exc


StudentID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"),
                      WrapValidator(_validate_student_id)]
ROSTER_FIELDS = ("name", "student_id", "program", "email")
WINDOWS_DEVICE = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.IGNORECASE)


class PlanError(ValueError):
    pass


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Condition(StrictModel):
    field: Fields
    values: Annotated[list[Text], Field(min_length=1, max_length=40)]


class Selector(StrictModel):
    scope: Literal["one", "many"]
    conditions: Annotated[list[Condition], Field(max_length=4)]

    @model_validator(mode="after")
    def check_conditions(self):
        fields = {condition.field for condition in self.conditions}
        if len(fields) != len(self.conditions) or (self.scope == "one" and not fields):
            raise ValueError("Use one condition per field and identify a participant for scope 'one'")
        if any(condition.field == "student_id" and (self.scope != "one" or len(condition.values) != 1)
               for condition in self.conditions):
            raise ValueError("Resolve each student ID individually")
        return self


class ParticipantSelector(StrictModel):
    """Explicit database identities selected by the operator."""

    participant_ids: Annotated[list[Annotated[int, Field(gt=0)]], Field(min_length=1, max_length=500)]

    @model_validator(mode="after")
    def unique_ids(self):
        if len(set(self.participant_ids)) != len(self.participant_ids):
            raise ValueError("Select each participant once")
        return self

    @property
    def scope(self):
        return "one" if len(self.participant_ids) == 1 else "many"


class SetFields(StrictModel):
    action: Literal["set"]
    select: Selector
    name: Text | None = None
    program: OptionalText | None = None
    email: OptionalText | None = None

    @model_validator(mode="after")
    def check_fields(self):
        if all(value is None for value in (self.name, self.program, self.email)):
            raise ValueError("Specify a field to update")
        if self.email and not rules.EMAIL.fullmatch(self.email):
            raise ValueError("Invalid email address")
        if self.select.scope == "many" and (self.name is not None or self.email is not None):
            raise ValueError("A shared name or email requires an individual participant")
        return self


class Normalize(StrictModel):
    action: Literal["normalize"]
    select: Selector
    fields: Annotated[list[Literal["name_capitalization", "email_whitespace"]], Field(min_length=1, max_length=2)]


class NewParticipant(StrictModel):
    name: Text
    student_id: StudentID
    program: OptionalText = ""
    email: OptionalText = ""

    @model_validator(mode="after")
    def check_email(self):
        if self.email and not rules.EMAIL.fullmatch(self.email):
            raise ValueError("Invalid email address")
        if WINDOWS_DEVICE.match(self.student_id):
            raise ValueError("Student ID cannot be used in a Windows filename")
        return self


class Add(StrictModel):
    action: Literal["add"]
    participants: Annotated[list[NewParticipant], Field(min_length=1, max_length=500)]


class Remove(StrictModel):
    action: Literal["remove"]
    select: Selector


class Filter(StrictModel):
    action: Literal["filter"]
    select: Selector


class Sort(StrictModel):
    action: Literal["sort"]
    field: Fields
    descending: bool = False


class CheckConflicts(StrictModel):
    action: Literal["check_conflicts"]


Operation = Annotated[SetFields | Normalize | Add | Remove | Filter | Sort | CheckConflicts,
                      Field(discriminator="action")]


class RosterPlan(StrictModel):
    operations: Annotated[list[Operation], Field(min_length=1, max_length=20)]


def _match(selector, rows):
    if isinstance(selector, ParticipantSelector):
        identities = set(selector.participant_ids)
        selected = [row for row in rows if row["id"] in identities]
        if len(selected) != len(identities):
            raise PlanError("One or more selected participants are no longer in this roster")
        return selected
    conditions = [
        (condition.field, set(condition.values) if condition.field == "student_id"
         else {value.casefold() for value in condition.values})
        for condition in selector.conditions
    ]
    result = []
    for row in rows:
        for field, values in conditions:
            value = row["data"].get(field, "")
            if (value if field == "student_id" else value.casefold()) not in values:
                break
        else:
            result.append(row)
    if selector.scope == "one" and len(result) != 1:
        raise PlanError("A selector did not match exactly one participant")
    return result


def _revalidate(original, proposed, rule):
    """Revalidate the cohort and retain unrelated manual corrections and reviews."""
    before = dict(zip((row["id"] for row in original),
                      rules.validate([row["data"] for row in original], rule)))
    current = rules.validate(proposed, rule)
    candidates = []
    for data, validated in zip(proposed, current):
        old = data.get("_old")
        if old:
            previous = old["data"]
            prior_rule_result = before[old["id"]]
            unchanged = all(data.get(field, "") == previous.get(field, "") for field in ROSTER_FIELDS)
            if unchanged and validated == prior_rule_result:
                candidates.append(old)
                continue
            same_address_inputs = all(validated.get(field) == previous.get(field, "")
                                      for field in ("student_id", "program", "email"))
            if (same_address_inputs and previous.get("selected_email") and
                    validated["reason"] in ("", "No usable email address",
                                            "Explicit and derived addresses differ; select an address")):
                validated.update(selected_email=previous["selected_email"], status="READY", reason="")
            if previous.get("certificate") and validated["name"] == previous.get("name"):
                validated["certificate"] = previous["certificate"]
        candidates.append({"id": old["id"] if old else None, "data": validated,
                           "status": validated["status"], "reason": validated["reason"]})

    # Include manually selected addresses in the same conflict check as roster-derived addresses.
    addresses = defaultdict(set)
    for index, row in enumerate(candidates):
        for key in ("email", "derived_email", "selected_email"):
            address = row["data"].get(key, "")
            if rules.EMAIL.fullmatch(address):
                addresses[address.casefold()].add(index)
    for index, row in enumerate(candidates):
        address = row["data"].get("selected_email", "").casefold()
        if address and len(addresses[address]) > 1 and row["status"] == "READY":
            reason = "Address shared by different participants"
            candidates[index] = {"id": row["id"], "status": "FLAGGED", "reason": reason,
                                 "data": {**row["data"], "status": "FLAGGED", "reason": reason,
                                          "selected_email": ""}}
    return candidates


def calculate(plan, rows, rule, reserved_ids):
    """Return the before/after plan. Mutation selectors all use the original snapshot."""
    updates = defaultdict(dict)
    removed = set()
    additions = []
    taken = set(reserved_ids)
    sort = view = None
    for operation in plan.operations:
        if isinstance(operation, Add):
            if len(additions) + len(operation.participants) > 500:
                raise PlanError("A plan can add up to 500 participants")
            for participant in operation.participants:
                identity = participant.student_id.casefold()
                if identity in taken:
                    raise PlanError("An added student ID already exists in this event or its history")
                taken.add(identity)
                additions.append(participant.model_dump())
        elif isinstance(operation, Sort):
            if sort is not None:
                raise PlanError("Use a single sort operation")
            sort = operation
        elif isinstance(operation, Filter):
            if view is not None:
                raise PlanError("Use a single view filter")
            view = operation
        elif not isinstance(operation, CheckConflicts):
            matches = _match(operation.select, rows)
            if not matches:
                raise PlanError("A modification selected no participants")
            for row in matches:
                rid, data = row["id"], row["data"]
                if rid in removed or (isinstance(operation, Remove) and rid in updates):
                    raise PlanError("A participant cannot be both removed and modified in one plan")
                if isinstance(operation, Remove):
                    removed.add(rid)
                    continue
                if isinstance(operation, SetFields):
                    values = operation.model_dump(include={"name", "program", "email"}, exclude_none=True)
                else:
                    values = {}
                    if "name_capitalization" in operation.fields:
                        values["name"] = data.get("name", "").title()
                    if "email_whitespace" in operation.fields:
                        values["email"] = data.get("email", "").strip()
                for key, value in values.items():
                    if updates[rid].get(key, value) != value:
                        raise PlanError("The plan assigns conflicting values to the same field")
                    updates[rid][key] = value

    proposed = [{**row["data"], **updates.get(row["id"], {}), "_old": row}
                for row in rows if row["id"] not in removed]
    proposed.extend(additions)
    after = _revalidate(rows, proposed, rule) if updates or removed or additions else list(rows)
    if sort is not None:
        after.sort(key=lambda row: row["data"].get(sort.field, "").casefold(), reverse=sort.descending)
    visible = _match(view.select, after) if view is not None else after
    return after, visible


def find_conflicts(rows):
    """Describe collisions for review even if imported statuses predate these checks."""
    groups = {"student_id": defaultdict(set), "email": defaultdict(set)}
    for index, row in enumerate(rows):
        data = row["data"]
        if data.get("student_id"):
            groups["student_id"][data["student_id"].casefold()].add(index)
        for field in ("email", "derived_email", "selected_email"):
            address = data.get(field, "")
            if rules.EMAIL.fullmatch(address):
                groups["email"][address.casefold()].add(index)
    return [
        {"field": field, "value": value, "participants": [rows[index] for index in sorted(indices)]}
        for field, matches in groups.items()
        for value, indices in sorted(matches.items()) if len(indices) > 1
    ]
