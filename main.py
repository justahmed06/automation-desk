"""Automation Desk local FastAPI application."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import shutil
from contextlib import closing, contextmanager
from time import perf_counter
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from urllib.parse import quote
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from PIL import Image
from reportlab import rl_config
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

import database
import importer
import mailer
import qwen_extractor
import roster_transactions
import roster_ui
from roster_controls import PreviewRequest
import rules
from roster_plans import PlanError, RosterPlan

ROOT = Path(__file__).resolve().parent
OUTPUT_ROOT = Path(os.environ["DESK_OUTPUT_ROOT"]) if os.environ.get("DESK_OUTPUT_ROOT") else ROOT / "output"
PAGE_WIDTH, PAGE_HEIGHT = landscape(A4)
# PDFs support binary JPEG and Flate streams directly. Skip ReportLab's
# per-certificate ASCII85 conversion, which is expensive on Windows.
rl_config.useA85 = False
DEFAULT_PLACEMENT = {"x": PAGE_WIDTH / 2, "y": PAGE_HEIGHT * .454,
                     "max_width": PAGE_WIDTH * .42, "font": "Times-BoldItalic",
                     "size": 36, "color": "#24345c", "minimum_size": 14}
ALLOWED_FONTS = {"Helvetica", "Helvetica-Bold", "Times-Roman", "Times-Bold",
                 "Times-BoldItalic", "Courier-Bold"}
VERIFIED_ACCOUNTS: dict[int, str] = {}
app = FastAPI(title="Automation Desk")
log = logging.getLogger("uvicorn.error").getChild("desk")


class Preview(BaseModel):
    text: str
    mapping: dict[str, str] | None = None
    rule: str = "{lowercase_program}{exact_student_id}@example.org"


class EventImport(BaseModel):
    name: str
    sender: str
    cc: str = ""
    subject: str
    body: str
    roster_format: str
    text: str
    template_base64: str
    mapping: dict[str, str] | None = None
    rule: str = "{lowercase_program}{exact_student_id}@example.org"


class PlacementUpdate(BaseModel):
    x: float
    y: float
    max_width: float
    font: str
    size: float
    color: str
    minimum_size: float = 14


class RecipientUpdate(BaseModel):
    name: str
    student_id: str
    program: str = ""
    email: str = ""
    selected_email: str = ""


class OrganizerNote(BaseModel):
    note: str


class ApprovalRequest(BaseModel):
    mode: str


class SendRequest(BaseModel):
    mode: str
    confirm_live: bool = False


def _settings(row) -> dict:
    settings = json.loads(row["settings"] or "{}")
    root = OUTPUT_ROOT.resolve()
    event_dir = root / f"{_slug(row['name'])}-{row['id']}"
    batch = event_dir / "batch-001"
    revision = settings.get("artifact_revision")
    if revision is not None:
        if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{32}", revision):
            raise HTTPException(409, "Invalid roster artifact revision")
        batch = event_dir / "revisions" / revision
        if batch.resolve() != batch:
            raise HTTPException(409, "Roster artifacts redirect outside their expected path")
        settings.update(output_dir=str(batch), template_path=str(batch / "template.png"))
        return settings
    # Prefer the original layout if both layouts exist after a move.
    choices = (batch, event_dir)
    if PureWindowsPath(settings.get("output_dir") or "").name == event_dir.name:
        choices = (event_dir, batch)
    for folder in choices:
        if folder.resolve() == folder and (folder / "template.png").is_file():
            break
    else:
        folder = choices[0]
        if folder.resolve() != folder:
            raise HTTPException(409, "The event's output folder redirects outside its expected path")
    settings.update(output_dir=str(folder), template_path=str(folder / "template.png"))
    return settings


def _output_file(settings: dict, folder: str, filename: str) -> Path:
    batch = Path(settings["output_dir"]).resolve()
    path = (batch / folder / filename).resolve()
    if not path.is_relative_to(batch):
        raise HTTPException(409, "The output file is outside this event's batch")
    return path


def _recipient_file(settings: dict, data: dict, folder: str, field: str) -> Path | None:
    saved = data.get(field)
    if not saved:
        return None
    name = PureWindowsPath(saved).name
    if not name or name in {".", ".."}:
        return None
    return _output_file(settings, folder, name)


def _email_bytes(settings: dict, data: dict) -> bytes:
    path = _recipient_file(settings, data, "Email previews", "eml_path")
    if not path or not path.is_file():
        raise HTTPException(409, "An email preview is missing. Regenerate and review the batch.")
    return path.read_bytes()


def _placement(row) -> dict:
    return {**DEFAULT_PLACEMENT, **json.loads(row["placement"] or "{}")}


def _slug(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-.")
    return value[:80] or "event"


def _decode_png(value: str) -> bytes:
    try:
        content = base64.b64decode(value.split(",", 1)[-1], validate=True)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "template.png"
            path.write_bytes(content)
            with Image.open(path) as image:
                if image.format != "PNG":
                    raise ValueError
                image.verify()
        return content
    except Exception as exc:
        raise ValueError("Template is not a valid PNG") from exc


def _safe_certificate_name(event_name: str, name: str, sid: str, duplicate: bool) -> str:
    return f"{_slug(event_name)} - {_slug(name)}{' - ' + sid if duplicate else ''}.pdf"


LEGIBILITY_REASON = "Name cannot fit legibly at the current placement"


def _name_size(name, placement, font):
    return min(float(placement["size"]), float(placement["max_width"]) /
               max(stringWidth(name, font, 1), .01))


def _require_mutable(protected, participant_ids):
    try:
        database.require_mutable(protected, participant_ids)
    except database.DeliveryProtected as exc:
        raise HTTPException(409, str(exc)) from exc


@contextmanager
def _artifact_write(db):
    staged = []
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield staged
    except BaseException as exc:
        for path in staged:
            shutil.rmtree(path, ignore_errors=True)
        if isinstance(exc, OSError):
            log.warning("Artifact staging failed (%s)", type(exc).__name__)
            raise HTTPException(409, "Could not regenerate the files. Close any open previews and retry.") from exc
        raise


def _render_event(db, event_id: int, recipient_id: int | None = None, *, recipient_ids=None) -> None:
    started = perf_counter()
    event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not event:
        raise ValueError("Event not found")
    if not db.in_transaction:
        raise RuntimeError("Rendering requires a write transaction")
    records = db.execute("SELECT * FROM recipients WHERE event_id=? AND status!='ARCHIVED' ORDER BY id",
                         (event_id,)).fetchall()
    parsed = [(record, json.loads(record["data"])) for record in records]
    selected_rows = {record["id"] for record in records
                     if (recipient_id is None or record["id"] == recipient_id)
                     and (recipient_ids is None or record["id"] in recipient_ids)}
    protected = database.delivery_protection(db, event_id)
    _require_mutable(protected, selected_rows)
    if not selected_rows:
        return
    settings, placement = _settings(event), _placement(event)
    template = _output_file(settings, "", "template.png")
    if not template.is_file():
        raise HTTPException(404, "The certificate template is missing from this event's output folder")
    certs = _output_file(settings, "Certificates", "")
    emails = _output_file(settings, "Email previews", "")
    certs.mkdir(parents=True, exist_ok=True)
    emails.mkdir(parents=True, exist_ok=True)
    locked_pdfs = set()
    locked_emails = set()
    for record, data in parsed:
        if record["id"] in protected:
            for folder, filename, locked in (
                ("Certificates", data.get("pdf_path") or data.get("certificate"), locked_pdfs),
                ("Email previews", data.get("eml_path") or f"{record['student_id']}.eml", locked_emails),
            ):
                if filename:
                    locked.add(str(_output_file(settings, folder, PureWindowsPath(filename).name)).casefold())
    names: dict[str, int] = {}
    reserved = set()
    for _, data in parsed:
        name_slug = _slug(data["name"]).casefold()
        names[name_slug] = names.get(name_slug, 0) + 1
        if data.get("certificate"):
            reserved.add(PureWindowsPath(data["certificate"]).name.casefold())
    font = placement["font"] if placement["font"] in ALLOWED_FONTS else "Times-BoldItalic"
    color = placement["color"] if re.fullmatch(r"#[0-9a-fA-F]{6}", placement["color"]) else "#24345c"
    targets = [
        (record, data) for record, data in parsed
        if record["id"] in selected_rows
        and (record["status"] == "READY" or record["reason"] == LEGIBILITY_REASON)
    ]
    log.info("Event %d: rendering %d certificates", event_id, len(targets))
    updates: list[tuple[str, str, str, int]] = []
    with TemporaryDirectory() as render_tmp:
        render_image = Path(render_tmp) / "template.jpg"
        with Image.open(template) as source:
            if source.mode in ("RGBA", "LA") or (source.mode == "P" and "transparency" in source.info):
                rgba = source.convert("RGBA")
                artwork = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
            else:
                artwork = source.convert("RGB")
            # Match the A4 page at 150 DPI. The original PNG remains untouched and
            # personalized text is still rendered as vector text.
            artwork.thumbnail((round(PAGE_WIDTH * 150 / 72), round(PAGE_HEIGHT * 150 / 72)),
                              Image.Resampling.LANCZOS)
            artwork.save(render_image, "JPEG", quality=86, optimize=True)
        for index, (record, data) in enumerate(targets, start=1):
            name, sid = data["name"], data["student_id"]
            if data.get("certificate"):
                filename = PureWindowsPath(data["certificate"]).name
            else:
                duplicate = names[_slug(name).casefold()] > 1
                filename = _safe_certificate_name(event["name"], name, sid, duplicate)
                if filename.casefold() in reserved:
                    filename = _safe_certificate_name(event["name"], name, sid, True)
                while filename.casefold() in reserved:
                    filename = f"{Path(filename).stem} - {record['id']}.pdf"
            reserved.add(filename.casefold())
            certificate = _output_file(settings, "Certificates", filename)
            eml = _output_file(settings, "Email previews", f"{sid}.eml")
            if str(certificate).casefold() in locked_pdfs or str(eml).casefold() in locked_emails:
                raise HTTPException(409, "A generated filename conflicts with a delivery-protected artifact")
            size = _name_size(name, placement, font)
            data["legibility_flag"] = size < float(placement.get("minimum_size", 14))
            new_status, new_reason = record["status"], record["reason"]
            if data["legibility_flag"]:
                new_status, new_reason = "FLAGGED", LEGIBILITY_REASON
            elif record["reason"] == LEGIBILITY_REASON:
                new_status, new_reason = "READY", ""
            pdf_buffer = io.BytesIO()
            pdf = Canvas(pdf_buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
            pdf.setTitle(f"{event['name']} | {name}")
            # Passing the JPEG path avoids hashing the decoded RGB pixels on each PDF.
            pdf.drawImage(str(render_image), 0, 0, PAGE_WIDTH, PAGE_HEIGHT)
            pdf.setFont(font, max(size, 1))
            pdf.setFillColor(HexColor(color))
            pdf.drawCentredString(float(placement["x"]), float(placement["y"]), name)
            pdf.save()
            pdf_bytes = pdf_buffer.getvalue()
            certificate.write_bytes(pdf_bytes)
            if index % 50 == 0 or index == len(targets):
                log.info("Event %d: rendered %d/%d certificates in %.2fs",
                         event_id, index, len(targets), perf_counter() - started)
            if data["legibility_flag"]:
                data.update(certificate=filename, pdf_path=str(certificate))
                data.pop("eml_path", None)
                updates.append((new_status, new_reason, json.dumps(data), record["id"]))
                continue
            message = EmailMessage(policy=SMTP)
            message["From"], message["To"] = event["sender"], data["selected_email"]
            if event["cc"]:
                message["Cc"] = event["cc"]
            message["Subject"] = settings["subject"]
            message["X-Unsent"] = "1"
            message.set_content(settings["body"].replace("{name}", name))
            message.add_attachment(pdf_bytes, maintype="application",
                                   subtype="pdf", filename=filename)
            eml.write_bytes(message.as_bytes())
            data.update(certificate=filename, pdf_path=str(certificate), eml_path=str(eml))
            updates.append((new_status, new_reason, json.dumps(data), record["id"]))
    if updates:
        db.executemany("UPDATE recipients SET status=?,reason=?,data=? WHERE id=?", updates)


def _event_view(db, event_id: int) -> dict:
    event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not event:
        raise HTTPException(404, "Event not found")
    recipients = []
    settings = _settings(event)
    protected = database.delivery_protection(db, event_id)
    rows = db.execute("SELECT * FROM recipients WHERE event_id=? AND status!='ARCHIVED' ORDER BY id", (event_id,))
    for row in roster_transactions.ordered(rows, settings):
        data = json.loads(row["data"])
        data.update(database_id=row["id"], status=row["status"], reason=row["reason"],
                    delivery_protection=protected.get(row["id"]))
        if row["status"] == "READY" or data.get("legibility_flag"):
            data["pdf_url"] = f"/api/events/{event_id}/recipients/{row['id']}/pdf"
        if row["status"] == "READY":
            data["eml_url"] = f"/api/events/{event_id}/files/Email%20previews/{quote(data['student_id'], safe='')}.eml"
        recipients.append(data)
    counts = {"ready": 0, "flagged": 0, "skipped": 0, "sent": 0,
              "needs_reconciliation": 0}
    for item in recipients:
        key = item["status"].lower()
        if key in counts:
            counts[key] += 1
    for state, count in db.execute(
        "SELECT state,COUNT(*) FROM delivery JOIN recipients ON recipients.id=delivery.recipient_id "
        "WHERE recipients.event_id=? AND delivery.mode='live' GROUP BY state", (event_id,)):
        if state == "SENT": counts["sent"] = count
        if state == "NEEDS_RECONCILIATION": counts["needs_reconciliation"] = count
    return {"id": event["id"], "name": event["name"], "sender": event["sender"],
            "cc": event["cc"], "settings": settings, "placement": _placement(event),
            "recipients": recipients, "counts": counts,
            "longest_name": max((r["name"] for r in recipients), key=len, default=""),
            "verified_account": VERIFIED_ACCOUNTS.get(event_id)}


@app.get("/", response_class=HTMLResponse)
def home():
    return (HTML.replace("<!-- roster styles -->", roster_ui.STYLES)
            .replace("<!-- roster section -->", roster_ui.SECTION)
            .replace("// roster script", roster_ui.SCRIPT))


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(ROOT / "assets" / "automation-desk.ico", media_type="image/x-icon")


@app.get("/automation-desk-icon.png", include_in_schema=False)
def app_icon():
    return FileResponse(ROOT / "assets" / "automation-desk.png", media_type="image/png")


@app.post("/api/preview/csv")
def preview_csv(payload: Preview):
    try:
        columns, rows = importer.preview_csv(payload.text)
        result = {"columns": columns, "sample": rows[:5]}
        if payload.mapping is not None:
            result["recipients"] = rules.validate(importer.import_csv(payload.text, payload.mapping), payload.rule)
        return result
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/preview/manifest")
def preview_manifest(payload: Preview):
    try:
        data, rows = importer.import_json(payload.text)
        return {"sender": data.get("from"), "cc": data.get("cc"),
                "recipients": rules.validate(rows, payload.rule)}
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/events")
def create_event(payload: EventImport):
    started = perf_counter()
    log.info("Import received (%s roster)", payload.roster_format if payload.roster_format in {"csv", "json"} else "unknown")
    if not payload.name.strip() or not rules.EMAIL.fullmatch(payload.sender):
        raise HTTPException(400, "Event name and valid sender are required")
    if payload.cc and not rules.EMAIL.fullmatch(payload.cc):
        raise HTTPException(400, "Invalid Cc address")
    try:
        template = _decode_png(payload.template_base64)
        manifest = None
        if payload.roster_format == "json":
            manifest, rows = importer.import_json(payload.text)
        elif payload.roster_format == "csv" and payload.mapping is not None:
            rows = importer.import_csv(payload.text, payload.mapping)
        else:
            raise ValueError("Choose JSON or mapped CSV")
        validated = rules.validate(rows, payload.rule)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    db = None
    event_id = None
    try:
        db = database.connect()
        with db:
            event_id = db.execute("INSERT INTO events(name,sender,cc,settings,placement) VALUES(?,?,?,?,?)",
                (payload.name.strip(), payload.sender.strip(), payload.cc.strip(), "{}", json.dumps(DEFAULT_PLACEMENT))).lastrowid
            event_dir = OUTPUT_ROOT / f"{_slug(payload.name)}-{event_id}" / "batch-001"
            event_dir.mkdir(parents=True, exist_ok=True)
            template_path = event_dir / "template.png"
            template_path.write_bytes(template)
            settings = {"subject": payload.subject, "body": payload.body, "rule": payload.rule,
                        "output_dir": str(event_dir), "template_path": str(template_path),
                        "roster_format": payload.roster_format}
            db.execute("UPDATE events SET settings=? WHERE id=?", (json.dumps(settings), event_id))
            for index, row in enumerate(validated):
                if manifest:
                    row["certificate"] = manifest["recipients"][index]["certificate"]
                recipient_id = db.execute("INSERT INTO recipients(event_id,student_id,data,status,reason) VALUES(?,?,?,?,?)",
                    (event_id, row["student_id"], json.dumps(row), row["status"], row["reason"])).lastrowid
                for mode in ("simulated", "live"):
                    db.execute("INSERT INTO delivery(recipient_id,mode,state) VALUES(?,?, 'PENDING')", (recipient_id, mode))
            _render_event(db, event_id)
        result = _event_view(db, event_id)
        log.info("Event %d: import completed in %.2fs (%d ready)", event_id,
                 perf_counter() - started, result["counts"]["ready"])
        return result
    except Exception as exc:
        log.exception("Event %s: import failed after %.2fs", event_id, perf_counter() - started)
        raise HTTPException(500, "Certificate generation failed. See the Automation Desk server window.") from exc
    finally:
        if db is not None:
            db.close()


@app.get("/api/events")
def list_events():
    db = database.connect()
    try:
        return [{"id": row["id"], "name": row["name"], "sender": row["sender"], "cc": row["cc"]}
                for row in db.execute("SELECT id,name,sender,cc FROM events ORDER BY id DESC")]
    finally:
        db.close()


@app.get("/api/events/{event_id}")
def get_event(event_id: int):
    db = database.connect()
    try:
        return _event_view(db, event_id)
    finally:
        db.close()


@app.delete("/api/events/{event_id}")
def delete_event(event_id: int):
    db = database.connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            event = db.execute("SELECT id,name,settings FROM events WHERE id=?", (event_id,)).fetchone()
            if not event:
                raise HTTPException(404, "Event not found")
            folder = OUTPUT_ROOT.resolve() / f"{_slug(event['name'])}-{event_id}"
            output_dir = _settings(event).get("output_dir")
            if (folder.resolve() != folder or
                    (output_dir and not Path(output_dir).resolve().is_relative_to(folder))):
                raise HTTPException(409, "The stored output folder does not match this event")
            recipients = "SELECT id FROM recipients WHERE event_id=?"
            protected = database.delivery_protection(db, event_id)
            if protected:
                raise HTTPException(409, "This event has delivery-protected participants. Its history and files are retained.")
            db.execute(f"DELETE FROM attempts WHERE recipient_id IN ({recipients})", (event_id,))
            db.execute(f"DELETE FROM delivery WHERE recipient_id IN ({recipients})", (event_id,))
            db.execute("DELETE FROM recipients WHERE event_id=?", (event_id,))
            db.execute("DELETE FROM events WHERE id=?", (event_id,))
            if folder.exists():
                try:
                    shutil.rmtree(folder)
                except OSError as exc:
                    raise HTTPException(409, "Could not remove event files. Close any open previews and retry.") from exc
        VERIFIED_ACCOUNTS.pop(event_id, None)
        return {"deleted": event_id}
    finally:
        db.close()


@app.get("/api/events/{event_id}/recipients")
def list_recipients(event_id: int):
    return get_event(event_id)["recipients"]


@app.get("/api/events/{event_id}/recipients/{recipient_id}/pdf")
def recipient_pdf(event_id: int, recipient_id: int):
    db = database.connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT data,status FROM recipients WHERE id=? AND event_id=? AND status!='ARCHIVED'",
                (recipient_id, event_id)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Recipient not found")
            data = json.loads(row["data"])
            if row["status"] != "READY" and not data.get("legibility_flag"):
                raise HTTPException(404, "No certificate for this recipient")
            event = db.execute("SELECT id,name,settings FROM events WHERE id=?", (event_id,)).fetchone()
            settings = _settings(event)
            path = _recipient_file(settings, data, "Certificates", "pdf_path")
            if not path or not path.is_file():
                _render_event(db, event_id, recipient_id)
                data = json.loads(db.execute("SELECT data FROM recipients WHERE id=?", (recipient_id,)).fetchone()[0])
                path = _recipient_file(settings, data, "Certificates", "pdf_path")
            if not path or not path.is_file():
                raise HTTPException(404, "Certificate preview not found")
            return FileResponse(path, media_type="application/pdf", filename=path.name,
                                content_disposition_type="inline", headers={"Cache-Control": "no-store"})
    finally:
        db.close()


@app.get("/api/events/{event_id}/files/{folder}/{filename}")
def event_file(event_id: int, folder: str, filename: str):
    if (PureWindowsPath(filename).name != filename or filename in {".", ".."}
            or folder not in {"Certificates", "Email previews", "template"}):
        raise HTTPException(400, "Invalid path")
    db = database.connect()
    try:
        event = db.execute("SELECT id,name,settings FROM events WHERE id=?", (event_id,)).fetchone()
        if not event: raise HTTPException(404, "Event not found")
        settings = _settings(event)
        path = (_output_file(settings, "", "template.png") if folder == "template"
                else _output_file(settings, folder, filename))
        if not path.is_file(): raise HTTPException(404, "File not found")
        return FileResponse(path, media_type="application/pdf" if path.suffix == ".pdf" else None,
                            filename=path.name, content_disposition_type="inline")
    finally:
        db.close()


@app.put("/api/events/{event_id}/placement")
def update_placement(event_id: int, payload: PlacementUpdate):
    if payload.font not in ALLOWED_FONTS or not re.fullmatch(r"#[0-9a-fA-F]{6}", payload.color):
        raise HTTPException(400, "Unsupported font or color")
    if min(payload.max_width, payload.size, payload.minimum_size) <= 0:
        raise HTTPException(400, "Placement dimensions must be positive")
    db = database.connect()
    try:
        with _artifact_write(db) as staged:
            event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            if event is None:
                raise HTTPException(404, "Event not found")
            protected = database.delivery_protection(db, event_id)
            rows = _output_rows(db, event_id)
            eligible = {row["id"] for row in rows} - protected.keys()
            if rows and not eligible:
                raise HTTPException(409, "All active participants are delivery-protected")
            db.execute("UPDATE events SET placement=? WHERE id=?", (payload.model_dump_json(), event_id))
            roster_transactions._invalidate(db, eligible)
            if eligible:
                _stage_roster_outputs(db, event, json.loads(event["settings"]), rows, eligible, staged)
        return _event_view(db, event_id)
    finally:
        db.close()


@app.put("/api/recipients/{recipient_id}")
def update_recipient(recipient_id: int, payload: RecipientUpdate):
    db = database.connect()
    try:
        with _artifact_write(db) as staged:
            record = db.execute("SELECT recipients.*,events.settings FROM recipients JOIN events ON events.id=recipients.event_id WHERE recipients.id=?", (recipient_id,)).fetchone()
            if not record or record["status"] == "ARCHIVED": raise HTTPException(404, "Recipient not found")
            event_id = record["event_id"]
            _require_mutable(database.delivery_protection(db, event_id), {recipient_id})
            current = json.loads(record["data"])
            revised = rules.validate([{"name": payload.name, "student_id": payload.student_id,
                                       "program": payload.program, "email": payload.email}],
                                     json.loads(record["settings"])["rule"])[0]
            selected_email = payload.selected_email.strip()
            address_fields_changed = any(
                revised[field] != current.get(field, "") for field in ("student_id", "program", "email")
            )
            if address_fields_changed and selected_email == current.get("selected_email"):
                selected_email = ""
            if selected_email:
                if not rules.EMAIL.fullmatch(selected_email):
                    raise HTTPException(400, "Selected email is invalid")
                if revised["name"] and revised["student_id"] and revised["reason"] in (
                    "", "No usable email address", "Explicit and derived addresses differ; select an address"
                ):
                    revised.update(selected_email=selected_email, status="READY", reason="")
            if revised["student_id"] and (
                not re.fullmatch(r"[\w.-]+", revised["student_id"]) or revised["student_id"] in (".", "..")
            ):
                raise HTTPException(400, "Student ID contains characters that cannot be used in a filename")
            for peer in db.execute(
                "SELECT student_id,data FROM recipients WHERE event_id=? AND id!=?", (record["event_id"], recipient_id)
            ):
                if revised["student_id"] and revised["student_id"].casefold() == peer["student_id"].casefold():
                    raise HTTPException(409, "Another recipient already has that student ID")
                other = json.loads(peer["data"])
                if revised["selected_email"] and any(
                    revised["selected_email"].casefold() == other.get(field, "").casefold()
                    for field in ("email", "derived_email", "selected_email")
                ):
                    raise HTTPException(409, "Another recipient already uses that address")
            if revised["status"] == "READY" and revised["name"] == current.get("name"):
                revised["certificate"] = current.get("certificate")
            db.execute("UPDATE recipients SET student_id=?,data=?,status=?,reason=? WHERE id=?",
                       (revised["student_id"], json.dumps(revised), revised["status"], revised["reason"], recipient_id))
            roster_transactions._invalidate(db, {recipient_id})
            event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            _stage_roster_outputs(db, event, json.loads(event["settings"]), _output_rows(db, event_id),
                                  {recipient_id}, staged)
        return _event_view(db, record["event_id"])
    finally:
        db.close()


def _output_rows(db, event_id):
    return [{"id": row["id"], "data": json.loads(row["data"])} for row in db.execute(
        "SELECT id,data FROM recipients WHERE event_id=? AND status!='ARCHIVED'", (event_id,),
    )]


def _inspect_roster_outputs(event, before, after):
    placement = _placement(event)
    font = placement["font"] if placement["font"] in ALLOWED_FONTS else "Times-BoldItalic"
    previous = {row["id"]: row for row in before}
    for row in after:
        if previous.get(row["id"]) is row or row["status"] != "READY":
            continue
        if _name_size(row["data"]["name"], placement, font) < float(placement.get("minimum_size", 14)):
            row.update(status="FLAGGED", reason=LEGIBILITY_REASON)
            row["data"].update(status="FLAGGED", reason=LEGIBILITY_REASON, legibility_flag=True)


def _stage_roster_outputs(db, event, settings, after, render_ids, staged):
    previous = _settings(event)
    settings["artifact_revision"] = uuid4().hex
    target = _settings({**event, "settings": json.dumps(settings)})
    batch = Path(target["output_dir"])
    batch.mkdir(parents=True)
    staged.append(batch)
    shutil.copyfile(_output_file(previous, "", "template.png"), _output_file(target, "", "template.png"))
    for field, directory in (("pdf_path", "Certificates"), ("eml_path", "Email previews")):
        _output_file(target, directory, "").mkdir()
        for row in after:
            if row["id"] in render_ids:
                continue
            source = _recipient_file(previous, row["data"], directory, field)
            if source is not None:
                shutil.copyfile(source, _output_file(target, directory, source.name))
    db.execute("UPDATE events SET settings=? WHERE id=?", (json.dumps(settings), event["id"]))
    if render_ids:
        _render_event(db, event["id"], recipient_ids=render_ids)


def _roster_local_request(request: Request):
    origin = request.headers.get("origin")
    if (request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or (origin and origin != str(request.base_url).rstrip("/"))
            or request.headers.get("sec-fetch-site") == "cross-site"):
        raise HTTPException(403, "Roster changes must originate from the local app")


def _roster_request(operation, *args):
    try:
        with closing(database.connect()) as db:
            return operation(db, *args)
    except roster_transactions.Missing as exc:
        raise HTTPException(404, str(exc)) from exc
    except (roster_transactions.Conflict, database.DeliveryProtected) as exc:
        raise HTTPException(409, str(exc)) from exc
    except PlanError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        log.warning("Roster staging failed (%s)", type(exc).__name__)
        raise HTTPException(409, "The roster could not be saved because its files are unavailable") from exc


@app.get("/api/events/{event_id}/roster/state", dependencies=[Depends(_roster_local_request)])
def roster_state(event_id: int):
    return _roster_request(roster_transactions.read_state, event_id)


@app.post("/api/events/{event_id}/roster/controls/preview", dependencies=[Depends(_roster_local_request)])
def preview_roster_control(event_id: int, payload: PreviewRequest):
    return _roster_request(roster_transactions.preview_control, event_id, payload, _inspect_roster_outputs)


@app.post("/api/events/{event_id}/roster/preview", dependencies=[Depends(_roster_local_request)])
def preview_roster(event_id: int, plan: RosterPlan):
    return _roster_request(roster_transactions.preview, event_id, plan, _inspect_roster_outputs)


@app.post("/api/events/{event_id}/roster/previews/{preview_id}/apply", dependencies=[Depends(_roster_local_request)])
def apply_roster(event_id: int, preview_id: str, approval: roster_transactions.Approval):
    return _roster_request(roster_transactions.apply, event_id, preview_id, approval,
                           _inspect_roster_outputs, _stage_roster_outputs)


@app.post("/api/events/{event_id}/roster/revisions/{revision_id}/undo", dependencies=[Depends(_roster_local_request)])
def undo_roster(event_id: int, revision_id: str, approval: roster_transactions.Approval):
    return _roster_request(roster_transactions.undo, event_id, revision_id, approval)


@app.post("/api/qwen/{event_id}/proposal")
@app.post("/api/events/{event_id}/proposal")
def propose_correction(event_id: int, payload: OrganizerNote):
    db = database.connect()
    try:
        stored_rows = db.execute(
            "SELECT id,student_id,data FROM recipients WHERE event_id=? AND status!='ARCHIVED' ORDER BY id", (event_id,)
        ).fetchall()
    finally:
        db.close()
    rows = []
    for row in stored_rows:
        try:
            data = json.loads(row["data"] or "{}")
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict) and isinstance(data.get("name"), str):
            rows.append({"database_id": row["id"], "student_id": row["student_id"],
                         "name": data["name"], "program": data.get("program") or ""})
    if not rows: raise HTTPException(404, "Event has no recipients")
    try:
        return qwen_extractor.extract(payload.note, rows)
    except Exception as exc:
        raise HTTPException(503, "Qwen is unavailable or returned invalid data; use manual review") from exc


def _event_gmail(event_id, sender, *, connect=False, switch_account=False):
    try:
        service, account = mailer.gmail_service(sender, connect=connect, switch_account=switch_account)
    except mailer.GmailConnectionError as exc:
        VERIFIED_ACCOUNTS.pop(event_id, None)
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        VERIFIED_ACCOUNTS.pop(event_id, None)
        log.warning("Event %d: Gmail connection failed (%s)", event_id, type(exc).__name__)
        raise HTTPException(502, "Could not connect to Gmail. Try Connect Gmail again and check Google's sign-in page.") from exc
    if switch_account:
        VERIFIED_ACCOUNTS.clear()
    VERIFIED_ACCOUNTS[event_id] = account
    return service, account


@app.post("/api/events/{event_id}/gmail/verify")
def verify_gmail(event_id: int, switch_account: bool = False):
    db = database.connect()
    try:
        event = db.execute("SELECT sender FROM events WHERE id=?", (event_id,)).fetchone()
        if not event: raise HTTPException(404, "Event not found")
        expected = event["sender"]
    finally:
        db.close()
    _, account = _event_gmail(event_id, expected, connect=True, switch_account=switch_account)
    return {"verified_account": account}


@app.post("/api/events/{event_id}/approve")
def approve_event(event_id: int, payload: ApprovalRequest):
    if payload.mode not in {"simulated", "live"}: raise HTTPException(400, "Invalid delivery mode")
    db = database.connect()
    try:
        event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if not event: raise HTTPException(404, "Event not found")
        if payload.mode == "live":
            _event_gmail(event_id, event["sender"])
        approved = 0
        with db:
            db.execute("BEGIN IMMEDIATE")
            event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            if not event:
                raise HTTPException(404, "Event not found")
            settings = _settings(event)
            for recipient in db.execute("SELECT * FROM recipients WHERE event_id=? AND status='READY'", (event_id,)):
                digest = mailer.content_hash(_email_bytes(settings, json.loads(recipient["data"])))
                updated = db.execute(
                    "UPDATE delivery SET approval_hash=? WHERE recipient_id=? AND mode=? "
                    "AND state IN ('PENDING','FAILED')", (digest, recipient["id"], payload.mode)
                )
                approved += updated.rowcount
        return {"approved": approved, "mode": payload.mode}
    finally:
        db.close()


@app.post("/api/events/{event_id}/send")
def send_event(event_id: int, payload: SendRequest):
    if payload.mode not in {"simulated", "live"}: raise HTTPException(400, "Invalid delivery mode")
    if payload.mode == "live" and not payload.confirm_live:
        raise HTTPException(400, "Live delivery requires explicit confirmation")
    db = database.connect()
    try:
        event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if not event: raise HTTPException(404, "Event not found")
        service, authenticated = (None, event["sender"])
        if payload.mode == "live":
            service, authenticated = _event_gmail(event_id, event["sender"])
        results = {"SENT": 0, "FAILED": 0, "NEEDS_RECONCILIATION": 0, "SKIPPED": 0}
        settings = _settings(event)
        for recipient in db.execute("SELECT * FROM recipients WHERE event_id=? AND status='READY'", (event_id,)).fetchall():
            message = _email_bytes(settings, json.loads(recipient["data"]))
            transport = ((lambda raw, s=service: mailer.gmail_dispatch(s, raw)) if service else
                         (lambda raw, rid=recipient["id"]: f"sim-{event_id}-{rid}"))
            state = mailer.dispatch(db, recipient["id"], payload.mode, message,
                                    event["sender"], authenticated, transport)
            results[state if state else "SKIPPED"] += 1
        return {"results": results, "event": _event_view(db, event_id)}
    finally:
        db.close()


HTML = r'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Automation Desk</title><link rel="icon" type="image/png" href="/automation-desk-icon.png">
<style>*{box-sizing:border-box}body{margin:0;background:#F8FAFC;color:#0F172A;font:14px/1.45 "Segoe UI",system-ui,sans-serif}button,input,select,textarea{font:inherit}button{border:1px solid #1D4ED8;background:#1D4ED8;color:#fff;border-radius:5px;padding:8px 12px;cursor:pointer}button.secondary{background:#fff;color:#1D4ED8}.app{max-width:1500px;margin:auto;padding:20px}.panel{background:#fff;border:1px solid #E2E8F0;border-radius:7px;padding:16px}.top{display:flex;gap:16px;align-items:center;justify-content:space-between;margin-bottom:14px}.counts{display:flex;gap:8px;flex-wrap:wrap}.count{border:1px solid #E2E8F0;background:#fff;padding:6px 10px;border-radius:5px}.count b,.mono{font-family:Consolas,monospace}.tabs{display:flex;gap:8px;margin:12px 0}.tab{background:#fff;color:#475569;border-color:#E2E8F0}.tab.active{background:#1D4ED8;color:#fff}.view{display:none}.view.active{display:block}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.review{display:grid;grid-template-columns:330px minmax(0,1fr);gap:12px}.detail{display:grid;grid-template-columns:minmax(320px,1fr) minmax(320px,1fr);gap:12px}.field{display:flex;flex-direction:column;gap:4px;color:#475569}.field input,.field select,.field textarea,textarea,select{border:1px solid #CBD5E1;border-radius:5px;padding:8px;color:#0F172A;background:#fff}.wide{grid-column:1/-1}.muted{color:#475569}.roster{height:620px;overflow:auto}.person{border:0;border-bottom:1px solid #E2E8F0;background:#fff;color:#0F172A;width:100%;text-align:left;padding:10px}.person.selected{background:#EFF6FF}.badge{font-size:12px;color:#475569}.preview{position:relative;background:#F1F5F9;border:1px solid #E2E8F0;min-height:220px;overflow:hidden}.preview img{width:100%;display:block}.name-overlay{position:absolute;transform:translate(-50%,50%);white-space:nowrap;text-align:center}.controls{display:grid;grid-template-columns:repeat(6,1fr);gap:8px;margin-top:10px}iframe{width:100%;height:470px;border:1px solid #E2E8F0}.notice{padding:10px;border:1px solid #E2E8F0;background:#F8FAFC;margin:10px 0;white-space:pre-wrap}.hidden{display:none}@media(max-width:900px){.review,.detail,.grid{grid-template-columns:1fr}.controls{grid-template-columns:repeat(2,1fr)}}

.top{flex-wrap:wrap}.top>*{min-width:0;max-width:100%}.top h1,.top .muted,.notice,.count{overflow-wrap:anywhere}
#eventControls{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
#eventControls [role=alert]:not(:empty){flex-basis:100%;color:#B91C1C;overflow-wrap:anywhere}
#eventSwitcher{min-width:0;max-width:100%}.tabs{flex-wrap:wrap}
.field{min-width:0}.field>input,.field>select,.field>textarea{min-width:0;max-width:100%}
.delivery-protection{display:block;color:#92400E;font-weight:600;margin-top:4px}
#reviewBatchMessage,[role=status]{overflow-wrap:anywhere}
@media(max-width:570px){
    .app{padding:12px}.panel{padding:12px}.top{display:grid;grid-template-columns:minmax(0,1fr);gap:10px}
    .top h1{font-size:24px}.tab{padding-inline:10px}.controls{grid-template-columns:repeat(2,minmax(0,1fr))}
    .review,.detail,.grid{grid-template-columns:minmax(0,1fr)}
}
</style><!-- roster styles --><body><div class="app"><header class="top"><div style="display:flex;align-items:center;gap:12px"><img src="/automation-desk-icon.png" alt="" width="44" height="44"><div><h1 style="margin:0">Automation Desk</h1><div class="muted" id="activeEvent">No event selected</div></div></div><select id="eventSwitcher"><option value="">Choose event</option></select><div class="counts"><span class="count">Ready <b id="cReady">0</b></span><span class="count">Skipped <b id="cSkipped">0</b></span><span class="count">Sent <b id="cSent">0</b></span><span class="count">Needs Reconciliation <b id="cRecon">0</b></span></div></header>
<nav class="tabs"><button class="tab active" data-tab="import">Import</button><button class="tab" data-tab="review">Review</button><button class="tab" data-tab="rosterManagement">Roster</button><button class="tab" data-tab="send">Send</button></nav>
<section id="import" class="view active panel"><h2>Import event</h2><div class="grid"><label class="field">Event name<input id="eventName"></label><label class="field">Template PNG<input id="templateFile" type="file" accept="image/png"></label><label class="field">Sender<input id="sender" value="" class="mono"></label><label class="field">Cc<input id="cc" value="" class="mono"></label><label class="field">Email subject<input id="subject" value="Your participation certificate"></label><label class="field">Address rule<input id="rule" value="{lowercase_program}{exact_student_id}@example.org" class="mono"></label><label class="field wide">Email body<textarea id="body" rows="5">Dear {name},

Your certificate of participation is attached.

Best regards</textarea></label><label class="field wide">Roster CSV or reviewed JSON<input id="rosterFile" type="file" accept=".csv,.json"></label></div><button id="previewImport">Preview roster</button><div id="mapping" class="grid"></div><pre id="importResult" class="notice"></pre><button id="saveEvent">Save event and generate</button></section>
<section id="review" class="view"><div class="panel"><h2>Certificate placement</h2><div class="preview"><img id="templatePreview"><span id="nameOverlay" class="name-overlay"></span></div><div class="controls"><label class="field">X<input id="px" type="number"></label><label class="field">Y<input id="py" type="number"></label><label class="field">Max Width<input id="pwidth" type="number"></label><label class="field">Font<select id="pfont"><option>Times-BoldItalic</option><option>Helvetica</option><option>Helvetica-Bold</option><option>Times-Bold</option><option>Courier-Bold</option></select></label><label class="field">Size<input id="psize" type="number"></label><label class="field">Color<input id="pcolor" type="color"></label></div><p>Longest-name preview: <b id="longest"></b></p><button id="savePlacement">Regenerate batch</button><p id="reviewBatchMessage" class="muted" role="status"></p></div><div class="review" style="margin-top:12px"><aside class="panel"><input id="search" placeholder="Search name or ID" style="width:100%;padding:8px"><select id="filter" style="width:100%;margin:8px 0"><option>All</option><option>Ready</option><option>Flagged</option><option>Skipped</option></select><div id="roster" class="roster"></div></aside><main class="panel"><div id="empty">Select a participant.</div><div id="recipientDetail" class="hidden detail"><iframe id="pdf"></iframe><div><h3>Recipient and email</h3><label class="field">Name<input id="rname"></label><label class="field">Student ID<input id="rid" class="mono"></label><label class="field">Program<input id="rprogram"></label><label class="field">Explicit email<input id="remail" class="mono"></label><label class="field">Selected To<input id="rselected" class="mono"></label><button id="saveRecipient">Save and regenerate</button><h3>Email preview</h3><pre id="emailPreview" class="notice"></pre><h3>Organizer correction</h3><textarea id="qnote" rows="3" style="width:100%"></textarea><button id="askQwen">Get Qwen proposal</button><pre id="qresult" class="notice"></pre><button id="applyQwen" class="secondary">Apply proposal to form</button></div></div></main></div></section>
<!-- roster section -->
<section id="send" class="view panel"><h2>Approve and send</h2><div id="sendSummary"></div><p>Verified Gmail account: <span id="verified" class="mono">Not verified</span></p><button id="verifyGmail" class="secondary">Connect Gmail</button> <button id="switchGmail" class="secondary">Switch Gmail account</button><label class="field" style="max-width:260px">Mode<select id="mode"><option value="simulated">Simulated</option><option value="live">Live Gmail</option></select></label><label><input type="checkbox" id="approvalCheck"> I reviewed recipients, headers, bodies, and attachments.</label><div style="margin-top:10px"><button id="approve">Bind approval</button> <button id="sendBatch">Send approved batch</button></div><pre id="sendResult" class="notice"></pre></section></div>
<script>
const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));let current=null,selected=null,rosterText='',rosterFormat='',qproposal=null;
async function api(url, options = {}) {
    const response = await fetch(url, {headers:{'Content-Type':'application/json', ...(options.headers || {})}, ...options});
    const data = await response.json().catch(() => ({detail:response.statusText}));
    if (!response.ok) {
        const detail = Array.isArray(data.detail) ? data.detail.map(issue => {
            const position = issue.loc?.indexOf('participants') ?? -1;
            const index = position >= 0 ? issue.loc[position + 1] : null;
            return `${Number.isInteger(index) ? `Row ${index + 1}: ` : ''}${issue.msg.replace(/^Value error, /, '')}`;
        }).join(' ') : data.detail;
        throw Object.assign(Error(detail || 'Request failed'), {status:response.status});
    }
    return data;
}
function tab(name){document.querySelectorAll('.tab,.view').forEach(x=>x.classList.remove('active'));$(`.tab[data-tab="${name}"]`).classList.add('active');$('#'+name).classList.add('active');if(name==='rosterManagement') rosterManager.load()}document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>tab(b.dataset.tab));
function dataUrl(file){return new Promise((ok,no)=>{let r=new FileReader;r.onload=()=>ok(r.result);r.onerror=no;r.readAsDataURL(file)})}
const eventSwitcher = $('#eventSwitcher');
const deleteEventButton = document.createElement('button');
deleteEventButton.className = 'secondary';
deleteEventButton.textContent = 'Delete event';
deleteEventButton.style.fontSize = '12px';
deleteEventButton.disabled = true;
const deleteEventError = document.createElement('div');
deleteEventError.setAttribute('role', 'alert');
const eventControls = document.createElement('div');
eventControls.id = 'eventControls';
eventSwitcher.before(eventControls);
eventControls.append(eventSwitcher, ' ', deleteEventButton, deleteEventError);
deleteEventButton.onclick = async () => {
    const event = current;
    if (!event || String(event.id) !== eventSwitcher.value) return;
    if (!confirm(`Delete "${event.name}" and its generated files? This cannot be undone.`)) return;
    deleteEventError.textContent = '';
    deleteEventButton.disabled = true;
    eventSwitcher.disabled = true;
    $('#pdf').src = 'about:blank';
    try {
        await api(`/api/events/${event.id}`, {method: 'DELETE'});
        clearEvent();
        tab('import');
        await refreshEvents();
    } catch (error) {
        deleteEventError.textContent = error.message;
    } finally {
        eventSwitcher.disabled = false;
        deleteEventButton.disabled = !current;
    }
};

function clearEvent() {
    current = selected = null;
    clearQwenProposal();
    rosterManager.clear();
    deleteEventButton.disabled = true;
    $('#activeEvent').textContent = 'No event selected';
    for (const field of ['#cReady', '#cSkipped', '#cSent', '#cRecon']) $(field).textContent = '0';
    for (const field of ['#roster', '#longest', '#nameOverlay', '#sendSummary', '#sendResult']) {
        $(field).textContent = '';
    }
    $('#verified').textContent = 'Not verified';
    $('#reviewBatchMessage').textContent = '';
    $('#savePlacement').disabled = true;
    $('#approvalCheck').checked = false;
    $('#recipientDetail').classList.add('hidden');
    $('#empty').classList.remove('hidden');
    $('#pdf').src = 'about:blank';
    $('#templatePreview').removeAttribute('src');
}
async function refreshEvents(id){let events=await api('/api/events');$('#eventSwitcher').innerHTML='<option value="">Choose event</option>'+events.map(e=>`<option value="${e.id}">${esc(e.name)}</option>`).join('');if(id){$('#eventSwitcher').value=id;await loadEvent(id)}}
async function loadEvent(id){
    if(!id)return;
    const event=await api('/api/events/'+id);
    if(String(id)!==eventSwitcher.value)return;
    clearQwenProposal();
    current=event;reviewBatchProtection();$('#activeEvent').textContent=current.name+' · '+current.sender;$('#cReady').textContent=current.counts.ready;$('#cSkipped').textContent=current.counts.skipped;$('#cSent').textContent=current.counts.sent;$('#cRecon').textContent=current.counts.needs_reconciliation;$('#verified').textContent=current.verified_account||'Not verified';$('#templatePreview').src=`/api/events/${id}/files/template/template.png`;for(const [k,s] of Object.entries({x:'#px',y:'#py',max_width:'#pwidth',font:'#pfont',size:'#psize',color:'#pcolor'}))$(s).value=current.placement[k];$('#longest').textContent=$('#nameOverlay').textContent=current.longest_name;updateOverlay();renderRoster();$('#sendSummary').textContent=`Cc: ${current.cc||'(none)'} · Ready: ${current.counts.ready} · Skipped: ${current.counts.skipped}`;if($('#rosterManagement').classList.contains('active')) await rosterManager.load()}
eventSwitcher.onchange = async () => {
    const id = eventSwitcher.value;
    clearEvent();
    deleteEventError.textContent = '';
    if (!id) return;
    try {
        await loadEvent(id);
        deleteEventButton.disabled = false;
    } catch (error) {
        deleteEventError.textContent = error.message;
    }
};
function updateOverlay(){if(!current)return;let img=$('#templatePreview'),sx=img.clientWidth/842,sy=img.clientHeight/595,o=$('#nameOverlay');o.style.left=(+$('#px').value*sx)+'px';o.style.bottom=(+$('#py').value*sy)+'px';o.style.maxWidth=(+$('#pwidth').value*sx)+'px';o.style.fontSize=(+$('#psize').value*sx)+'px';o.style.color=$('#pcolor').value}['#px','#py','#pwidth','#psize','#pcolor','#pfont'].forEach(s=>$(s).oninput=updateOverlay);
$('#previewImport').onclick=async()=>{try{let f=$('#rosterFile').files[0];if(!f)throw Error('Choose a roster');rosterText=await f.text();rosterFormat=f.name.toLowerCase().endsWith('.json')?'json':'csv';$('#mapping').replaceChildren();if(rosterFormat==='json'){$('#importResult').textContent=JSON.stringify(await api('/api/preview/manifest',{method:'POST',body:JSON.stringify({text:rosterText,rule:$('#rule').value})}),null,2);return}let p=await api('/api/preview/csv',{method:'POST',body:JSON.stringify({text:rosterText})});$('#importResult').textContent=JSON.stringify(p.sample,null,2);for(const key of ['name','student_id','program','email']){let l=document.createElement('label');l.className='field';l.textContent=key;let s=document.createElement('select');s.dataset.key=key;for(const c of ['',...p.columns])s.add(new Option(c||'(none)',c));l.append(s);$('#mapping').append(l)}}catch(e){$('#importResult').textContent=e.message}};
const saveEventButton = $('#saveEvent');
const saveStatus = document.createElement('span');
saveStatus.className = 'muted';
saveStatus.style.marginInlineStart = '0.75rem';
saveStatus.setAttribute('role', 'status');
const saveError = document.createElement('div');
saveError.style.color = '#B91C1C';
saveError.setAttribute('role', 'alert');
saveEventButton.after(saveStatus, saveError);

$('#rosterFile').addEventListener('change', () => {
    rosterText = '';
    rosterFormat = '';
    $('#mapping').replaceChildren();
    $('#importResult').textContent = '';
    saveError.textContent = '';
});

saveEventButton.onclick = async () => {
    saveError.textContent = '';
    saveEventButton.disabled = true;
    try {
        const template = $('#templateFile').files[0];
        const roster = $('#rosterFile').files[0];
        if (!template) throw Error('Choose a template PNG.');
        if (!roster) throw Error('Choose a roster file.');
        if (!rosterText) {
            rosterText = await roster.text();
            rosterFormat = roster.name.toLowerCase().endsWith('.json') ? 'json' : 'csv';
        }
        if (!rosterText.trim()) throw Error('The selected roster file is empty.');

        let mapping = null;
        if (rosterFormat === 'csv') {
            if (!$('#mapping select')) await $('#previewImport').onclick();
            mapping = Object.fromEntries(
                Array.from(document.querySelectorAll('#mapping select'), select => [select.dataset.key, select.value])
            );
            if (!mapping.name || !mapping.student_id) {
                throw Error('Map the CSV name and student ID columns, then save again.');
            }
        }
        const payload = {
            name: $('#eventName').value,
            sender: $('#sender').value,
            cc: $('#cc').value,
            subject: $('#subject').value,
            body: $('#body').value,
            rule: $('#rule').value,
            roster_format: rosterFormat,
            text: rosterText,
            mapping,
            template_base64: await dataUrl(template),
        };
        saveStatus.textContent = 'Generating certificates...';
        const event = await api('/api/events', {method: 'POST', body: JSON.stringify(payload)});
        clearEvent();
        await refreshEvents(event.id);
        deleteEventButton.disabled = false;
        tab('review');
    } catch (error) {
        saveError.textContent = error.message || 'Could not save the event.';
    } finally {
        saveStatus.textContent = '';
        saveEventButton.disabled = false;
    }
};
function renderRoster(){if(!current)return;let q=$('#search').value.toLowerCase(),f=$('#filter').value.toUpperCase();let rows=current.recipients.filter(r=>(f==='ALL'||r.status===f)&&(`${r.name} ${r.student_id}`.toLowerCase().includes(q)));$('#roster').innerHTML=rows.map(r=>`<button class="person ${selected&&selected.database_id===r.database_id?'selected':''}" data-id="${r.database_id}"><b>${esc(r.name)}</b><div class="mono">${esc(r.student_id)}</div><div class="badge">${esc(r.status)}${r.reason?' · '+esc(r.reason):''}</div>${r.delivery_protection?`<small class="delivery-protection">Delivery protected · ${esc(r.delivery_protection)}</small>`:''}</button>`).join('');document.querySelectorAll('.person').forEach(b=>b.onclick=()=>selectRecipient(+b.dataset.id))}$('#search').oninput=renderRoster;$('#filter').onchange=renderRoster;
function selectRecipient(id) {
    const previousId = selected?.database_id;
    selected = current.recipients.find(r => r.database_id === id);
    if (previousId !== id) clearQwenProposal();
    $('#empty').classList.add('hidden');
    $('#recipientDetail').classList.remove('hidden');
    $('#pdf').src = selected.pdf_url || 'about:blank';
    $('#rname').value = selected.name;
    $('#rid').value = selected.student_id;
    $('#rprogram').value = selected.program;
    $('#remail').value = selected.email;
    $('#rselected').value = selected.selected_email;
    $('#emailPreview').textContent = `To: ${selected.selected_email}\nCc: ${current.cc}\nSubject: ${current.settings.subject}\n\n${current.settings.body.replaceAll('{name}',selected.name)}\n\nAttachment: ${selected.certificate||'(not generated)'}`;
    reviewRecipientProtection();
    renderRoster();
}
const saveRecipientButton = $('#saveRecipient');
const recipientSaveStatus = document.createElement('div');
recipientSaveStatus.setAttribute('role', 'status');
saveRecipientButton.after(recipientSaveStatus);
function reviewRecipientProtection() {
    const protection = selected?.delivery_protection;
    for (const field of ['#rname','#rid','#rprogram','#remail','#rselected']) $(field).readOnly = !!protection;
    for (const button of [saveRecipientButton,$('#askQwen')]) button.disabled = !!protection;
    syncQwenApply();
    recipientSaveStatus.textContent = protection ? `Delivery protected · ${protection}. This participant and their artifacts are read-only.` : '';
    recipientSaveStatus.classList.toggle('delivery-protection', !!protection);
}
function reviewBatchProtection() {
    const rows = current?.recipients || [];
    const count = rows.filter(row => row.delivery_protection).length;
    $('#savePlacement').disabled = !current || (count > 0 && rows.length === count);
    $('#reviewBatchMessage').textContent = count ?
        `${count} delivery-protected ${count === 1 ? 'participant keeps' : 'participants keep'} their existing certificates and email previews.` : '';
}
reviewBatchProtection();
saveRecipientButton.onclick = async () => {
    if (!selected || selected.delivery_protection) return;
    const recipientId = selected.database_id;
    const eventId = current.id;
    saveRecipientButton.disabled = true;
    recipientSaveStatus.textContent = 'Saving and regenerating...';
    try {
        const event = await api('/api/recipients/' + recipientId, {
            method: 'PUT',
            body: JSON.stringify({
                name: $('#rname').value, student_id: $('#rid').value, program: $('#rprogram').value,
                email: $('#remail').value, selected_email: $('#rselected').value,
            }),
        });
        if (current?.id !== eventId) return;
        current = event;
        clearQwenProposal();
        $('#cReady').textContent = event.counts.ready;
        $('#cSkipped').textContent = event.counts.skipped;
        $('#longest').textContent = $('#nameOverlay').textContent = event.longest_name;
        $('#sendSummary').textContent = `Cc: ${event.cc || '(none)'} · Ready: ${event.counts.ready} · Skipped: ${event.counts.skipped}`;
        $('#approvalCheck').checked = false;
        updateOverlay();
        if (selected?.database_id === recipientId) selectRecipient(recipientId);
        else renderRoster();
        const saved = event.recipients.find(recipient => recipient.database_id === recipientId);
        recipientSaveStatus.textContent = saved.reason ? 'Saved. ' + saved.reason : 'Saved and regenerated.';
    } catch (error) {
        recipientSaveStatus.textContent = error.message;
    } finally {
        saveRecipientButton.disabled = !!selected?.delivery_protection;
    }
};
$('#savePlacement').onclick = async () => {
    if (!current) return;
    const eventId = current.id;
    const button = $('#savePlacement'), message = $('#reviewBatchMessage');
    const priorRecipient = selected?.database_id;
    button.disabled = true;
    message.textContent = 'Regenerating eligible certificates…';
    try {
        await api(`/api/events/${eventId}/placement`, {method:'PUT', body:JSON.stringify({
            x:+$('#px').value, y:+$('#py').value, max_width:+$('#pwidth').value, font:$('#pfont').value,
            size:+$('#psize').value, color:$('#pcolor').value, minimum_size:14,
        })});
        if (current?.id !== eventId) return;
        await loadEvent(eventId);
        if (current?.id !== eventId) return;
        if (priorRecipient && selected?.database_id === priorRecipient) selectRecipient(priorRecipient);
        message.textContent = `Eligible certificates regenerated. ${message.textContent}`.trim();
        $('#approvalCheck').checked = false;
    } catch (error) {
        if (current?.id === eventId) {
            reviewBatchProtection();
            message.textContent = error.message;
        }
    }
};
let qwenRequestVersion = 0;
function canApplyQwen() {
    const validation = qproposal?.validated;
    return selected && !selected.delivery_protection && validation?.match && !validation.clarification &&
        validation.match.database_id === selected.database_id;
}
function syncQwenApply() {
    $('#applyQwen').disabled = !canApplyQwen();
}
function clearQwenProposal() {
    qwenRequestVersion++;
    qproposal = null;
    $('#qresult').textContent = '';
    syncQwenApply();
}
$('#qresult').setAttribute('role', 'status');
syncQwenApply();
$('#qnote').oninput = clearQwenProposal;
$('#askQwen').onclick = async () => {
    if (!current || !selected || selected.delivery_protection) return;
    const eventId = current.id;
    const note = $('#qnote').value;
    clearQwenProposal();
    const version = qwenRequestVersion;
    $('#qresult').textContent = 'Getting proposal...';
    try {
        const proposal = await api(`/api/qwen/${eventId}/proposal`, {
            method: 'POST', body: JSON.stringify({note}),
        });
        if (version !== qwenRequestVersion) return;
        qproposal = proposal;
        const {clarification, match} = proposal.validated;
        $('#qresult').textContent = clarification || JSON.stringify(proposal, null, 2);
        if (!clarification && match && match.database_id !== selected.database_id) {
            $('#qresult').textContent += '\n\nThis proposal matches a different participant. Select that participant and request a new proposal.';
        }
        syncQwenApply();
    } catch (error) {
        if (version === qwenRequestVersion) $('#qresult').textContent = error.message;
    }
};
$('#applyQwen').onclick = () => {
    if (!canApplyQwen()) return;
    const {proposal} = qproposal.validated;
    if (proposal.name) $('#rname').value = proposal.name;
    if (proposal.student_id) $('#rid').value = proposal.student_id;
    if (proposal.program) $('#rprogram').value = proposal.program;
};
async function connectGmail(switchAccount) {
    if (!current) return;
    const eventId = current.id;
    const buttons = [$('#verifyGmail'), $('#switchGmail')];
    for (const button of buttons) button.disabled = true;
    $('#sendResult').textContent = 'Checking Gmail. If Google opens in your browser, finish signing in there.';
    try {
        const result = await api(`/api/events/${eventId}/gmail/verify?switch_account=${switchAccount}`, {method: 'POST'});
        if (current?.id !== eventId) return;
        $('#verified').textContent = result.verified_account;
        $('#sendResult').textContent = 'Gmail connected.';
    } catch (error) {
        if (current?.id !== eventId) return;
        $('#verified').textContent = 'Not verified';
        $('#sendResult').textContent = error.message;
    } finally {
        for (const button of buttons) button.disabled = false;
    }
}
$('#verifyGmail').onclick = () => connectGmail(false);
$('#switchGmail').onclick = () => connectGmail(true);
$('#approve').onclick=async()=>{try{if(!$('#approvalCheck').checked)throw Error('Confirm review first');$('#sendResult').textContent=JSON.stringify(await api(`/api/events/${current.id}/approve`,{method:'POST',body:JSON.stringify({mode:$('#mode').value})}),null,2)}catch(e){$('#sendResult').textContent=e.message}};$('#sendBatch').onclick=async()=>{try{let mode=$('#mode').value;if(!$('#approvalCheck').checked)throw Error('Confirm review first');let confirm_live=mode==='live'&&confirm('This sends real Gmail messages. Continue?');if(mode==='live'&&!confirm_live)return;let r=await api(`/api/events/${current.id}/send`,{method:'POST',body:JSON.stringify({mode,confirm_live})});$('#sendResult').textContent=JSON.stringify(r.results,null,2);await loadEvent(current.id)}catch(e){$('#sendResult').textContent=e.message}};
// roster script
refreshEvents();
</script></body></html>'''


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("DESK_PORT", "8765"))
    uvicorn.run(app, host="127.0.0.1", port=port)
