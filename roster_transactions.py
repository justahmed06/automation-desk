"""Persist reviewed roster plans and apply them inside an SQLite write transaction."""

import hashlib
import json
import shutil
from uuid import uuid4

from pydantic import Field, field_validator

import database
from roster_controls import ControlPlan, compile_command
from roster_plans import CheckConflicts, PlanError, RosterPlan, StrictModel, calculate, find_conflicts


class Conflict(PlanError):
    pass


class Missing(PlanError):
    pass


class Approval(StrictModel):
    approved: bool
    version: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("approved")
    @classmethod
    def require_approval(cls, value):
        if not value:
            raise ValueError("Explicit approval is required")
        return value


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def version(snapshot):
    return hashlib.sha256(_json(snapshot).encode()).hexdigest()


def ordered(rows, settings):
    rank = {rid: index for index, rid in enumerate(settings.get("roster_order", []))}
    return sorted(rows, key=lambda row: (rank.get(row["id"], len(rank)), row["id"]))


def _snapshot(db, event_id):
    event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if event is None:
        raise Missing("Event not found")
    rows = [{"id": row["id"], "data": json.loads(row["data"]), "student_id": row["student_id"],
             "status": row["status"], "reason": row["reason"]}
            for row in db.execute("SELECT * FROM recipients WHERE event_id=? ORDER BY id", (event_id,))]
    return {"event": dict(event), "rows": rows}


def _active(snapshot):
    return ordered([row for row in snapshot["rows"] if row["status"] != "ARCHIVED"],
                   json.loads(snapshot["event"]["settings"]))


def _changed(before, after):
    previous = {row["id"]: row for row in before}
    incoming = {row["id"]: row for row in after if row["id"] is not None}
    return {rid for rid, row in previous.items() if rid not in incoming or
            any(row[field] != incoming[rid][field] for field in ("data", "status", "reason"))}


def _public(row):
    return {"recipient_id": row["id"],
            **{field: row["data"].get(field, "") for field in
               ("name", "student_id", "program", "email", "derived_email", "selected_email", "certificate")},
            "status": row["status"], "reason": row["reason"]}


def _proposal(db, snapshot, plan, inspect):
    before = _active(snapshot)
    event = snapshot["event"]
    settings = json.loads(event["settings"])
    reserved_ids = {row["student_id"].casefold() for row in snapshot["rows"]}
    after, visible = calculate(plan, before, settings["rule"], reserved_ids)
    inspect(event, before, after)
    affected = _changed(before, after)
    database.require_mutable(database.delivery_protection(db, event["id"]), affected)
    return before, after, visible, affected


def read_state(db, event_id):
    with db:
        db.execute("BEGIN")
        snapshot = _snapshot(db, event_id)
        source_version = version(snapshot)
        rows = _active(snapshot)
        protected = database.delivery_protection(db, event_id)
        previous = db.execute(
            "SELECT id FROM roster_revisions WHERE event_id=? AND after_version=? AND undone=0 "
            "ORDER BY rowid DESC LIMIT 1", (event_id, source_version),
        ).fetchone()
    return {"version": source_version,
            "rows": [{**_public(row), "delivery_protection": protected.get(row["id"])} for row in rows],
            "undo_revision": previous["id"] if previous else None,
            "conflicts": [{**entry, "participants": list(map(_public, entry["participants"]))}
                          for entry in find_conflicts(rows)]}


def preview_control(db, event_id, request, inspect):
    return preview(db, event_id, compile_command(request.command), inspect,
                   expected_version=request.version)


def preview(db, event_id, plan, inspect, *, expected_version=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        snapshot = _snapshot(db, event_id)
        source_version = version(snapshot)
        if expected_version is not None and expected_version != source_version:
            raise Conflict("The roster changed. Reload it and review your selection again")
        before, after, visible, affected = _proposal(db, snapshot, plan, inspect)
        token = uuid4().hex
        # Keep a single outstanding preview per event.
        db.execute("DELETE FROM roster_previews WHERE event_id=?", (event_id,))
        db.execute("INSERT INTO roster_previews(id,event_id,version,plan) VALUES(?,?,?,?)",
                   (token, event_id, source_version, plan.model_dump_json()))
    added = sum(row["id"] is None for row in after)
    removed = len(before) + added - len(after)
    conflicts = []
    if any(isinstance(operation, CheckConflicts) for operation in plan.operations):
        conflicts = [{**conflict, "participants": list(map(_public, conflict["participants"]))}
                     for conflict in find_conflicts(after)]
    return {"preview_id": token, "version": source_version, "before": list(map(_public, before)),
            "after": list(map(_public, after)), "visible": list(map(_public, visible)),
            "counts": {"added": added, "removed": removed, "updated": len(affected) - removed,
                       "visible": len(visible), "total": len(after)},
            "warnings": [_public(row) for row in after if row["reason"]], "conflicts": conflicts}


def _archive(db, recipient_ids):
    db.executemany("UPDATE recipients SET status='ARCHIVED' WHERE id=?", [(rid,) for rid in recipient_ids])


def _invalidate(db, recipient_ids):
    db.executemany("UPDATE delivery SET approval_hash=NULL WHERE recipient_id=? AND state IN ('PENDING','FAILED')",
                   [(rid,) for rid in recipient_ids])


def _update(db, row):
    db.execute("UPDATE recipients SET student_id=?,data=?,status=?,reason=? WHERE id=?",
               (row["data"]["student_id"], _json(row["data"]), row["status"], row["reason"], row["id"]))


def _write_settings(db, event_id, settings):
    db.execute("UPDATE events SET settings=? WHERE id=?", (_json(settings), event_id))


def apply(db, event_id, preview_id, approval, inspect, stage):
    staged = []
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            saved = db.execute("SELECT * FROM roster_previews WHERE id=? AND event_id=?",
                               (preview_id, event_id)).fetchone()
            snapshot = _snapshot(db, event_id)
            if not saved or saved["consumed"] or saved["version"] != approval.version or version(snapshot) != approval.version:
                raise Conflict("This preview is stale or has already been used")
            content = json.loads(saved["plan"])
            plan_type = ControlPlan if "control_version" in content else RosterPlan
            plan = plan_type.model_validate(content)
            before, after, visible, affected = _proposal(db, snapshot, plan, inspect)
            event = snapshot["event"]
            settings = json.loads(event["settings"])
            previous_ids = {row["id"] for row in before}
            added_ids = set()
            for row in after:
                if row["id"] is None:
                    row["id"] = db.execute(
                        "INSERT INTO recipients(event_id,student_id,data,status,reason) VALUES(?,?,?,?,?)",
                        (event_id, row["data"]["student_id"], _json(row["data"]), row["status"], row["reason"]),
                    ).lastrowid
                    added_ids.add(row["id"])
                    db.executemany("INSERT INTO delivery(recipient_id,mode,state) VALUES(?,?,'PENDING')",
                                   [(row["id"], mode) for mode in ("live", "simulated")])
                elif row["id"] in affected:
                    _update(db, row)
            new_order = [row["id"] for row in after]
            _archive(db, previous_ids - set(new_order))
            _invalidate(db, affected)
            db.execute("UPDATE roster_previews SET consumed=1 WHERE id=?", (preview_id,))
            revision_id = None
            if affected or added_ids or new_order != [row["id"] for row in before]:
                revision_id = uuid4().hex
                settings["roster_order"] = new_order
                if affected or added_ids:
                    render_ids = (affected | added_ids) & set(new_order)
                    stage(db, event, settings, after, render_ids, staged)
                _write_settings(db, event_id, settings)
                after_version = version(_snapshot(db, event_id))
                db.execute(
                    "INSERT INTO roster_revisions(id,event_id,before_snapshot,after_version,affected) VALUES(?,?,?,?,?)",
                    (revision_id, event_id, _json(snapshot), after_version,
                     _json(sorted(affected | added_ids))),
                )
            else:
                after_version = approval.version
        return {"revision_id": revision_id, "version": after_version,
                "visible": list(map(_public, visible))}
    except Exception:
        for path in staged:
            shutil.rmtree(path, ignore_errors=True)
        raise


def undo(db, event_id, revision_id, approval):
    with db:
        db.execute("BEGIN IMMEDIATE")
        saved = db.execute("SELECT * FROM roster_revisions WHERE id=? AND event_id=?",
                           (revision_id, event_id)).fetchone()
        snapshot = _snapshot(db, event_id)
        if (not saved or saved["undone"] or approval.version != saved["after_version"]
                or version(snapshot) != approval.version):
            raise Conflict("This revision can no longer be undone because the roster changed")
        affected = set(json.loads(saved["affected"]))
        database.require_mutable(database.delivery_protection(db, event_id), affected)
        before = json.loads(saved["before_snapshot"])
        previous = {row["id"]: row for row in before["rows"]}
        _archive(db, affected - previous.keys())
        for rid in affected & previous.keys():
            _update(db, previous[rid])
        _invalidate(db, affected)
        _write_settings(db, event_id, json.loads(before["event"]["settings"]))
        db.execute("UPDATE roster_revisions SET undone=1 WHERE id=?", (revision_id,))
        db.execute("DELETE FROM roster_previews WHERE event_id=?", (event_id,))
        restored_version = version(_snapshot(db, event_id))
    return {"undone": revision_id, "version": restored_version}
