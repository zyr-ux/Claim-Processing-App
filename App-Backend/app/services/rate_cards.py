import csv
import hashlib
import io
import re
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import RateCardItem, RateCardVersion


RATE_CARD_COLUMNS = (
    "item_code",
    "component",
    "repair_action",
    "parts_inr",
    "labour_hours",
    "labour_rate_inr_per_hour",
)


def import_rate_card(
    db: Session,
    *,
    name: str,
    source_name: str,
    contents: bytes,
    actor_id: str,
) -> RateCardVersion:
    rows = _parse_csv(contents)
    source_hash = hashlib.sha256(contents).hexdigest()
    version = db.scalar(
        insert(RateCardVersion)
        .values(
            name=name,
            source_name=source_name,
            source_sha256=source_hash,
            imported_by=actor_id,
        )
        .on_conflict_do_nothing(constraint="uq_rate_card_source")
        .returning(RateCardVersion)
    )
    if version is None:
        existing = db.scalar(
            select(RateCardVersion).where(
                RateCardVersion.name == name,
                RateCardVersion.source_sha256 == source_hash,
            )
        )
        if existing is None:
            raise HTTPException(status_code=409, detail="Rate card import could not be reserved")
        return existing
    for row in rows:
        db.add(RateCardItem(version_id=version.id, **row))
    return version


def activate_rate_card(db: Session, version_id: str) -> RateCardVersion:
    version = db.scalar(
        select(RateCardVersion)
        .where(RateCardVersion.id == version_id)
        .with_for_update()
    )
    if version is None:
        raise HTTPException(status_code=404, detail="Rate card version not found")
    db.execute(
        update(RateCardVersion)
        .where(RateCardVersion.active.is_(True))
        .values(active=False)
    )
    version.active = True
    return version


def _parse_csv(contents: bytes) -> list[dict]:
    try:
        text = contents.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="Rate card must be UTF-8 CSV") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames is None:
        raise HTTPException(status_code=422, detail="Rate card columns do not match the required schema")
    if any(not isinstance(field, str) for field in reader.fieldnames):
        raise HTTPException(status_code=422, detail="Rate card headers are malformed")
    reader.fieldnames = [field.strip() for field in reader.fieldnames]
    if tuple(reader.fieldnames) != RATE_CARD_COLUMNS:
        raise HTTPException(status_code=422, detail="Rate card columns do not match the required schema")
    rows = []
    seen_codes = set()
    for line, raw in enumerate(reader, start=2):
        if None in raw or any(value is None for value in raw.values()):
            raise HTTPException(status_code=422, detail=f"Malformed CSV row {line}")
        row = {key: (value or "").strip() for key, value in raw.items() if key is not None}
        code = row.get("item_code", "").upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,39}", code):
            raise HTTPException(status_code=422, detail=f"Invalid item code on row {line}")
        if code in seen_codes:
            raise HTTPException(status_code=422, detail=f"Duplicate item code on row {line}")
        seen_codes.add(code)
        if not row.get("component") or not row.get("repair_action"):
            raise HTTPException(status_code=422, detail=f"Missing component or repair action on row {line}")
        if len(row["component"]) > 120 or row["repair_action"].lower() not in {"repair", "replace"}:
            raise HTTPException(status_code=422, detail=f"Unsupported component or repair action on row {line}")
        rows.append(
            {
                "item_code": code,
                "component": row["component"],
                "repair_action": row["repair_action"].lower(),
                "parts_inr": _amount(row.get("parts_inr"), "parts_inr", line),
                "labour_hours": _amount(row.get("labour_hours"), "labour_hours", line),
                "labour_rate_inr_per_hour": _amount(row.get("labour_rate_inr_per_hour"), "labour_rate_inr_per_hour", line),
            }
        )
    if not rows:
        raise HTTPException(status_code=422, detail="Rate card must contain at least one item")
    return rows


def _amount(raw: str | None, field: str, line: int) -> Decimal:
    try:
        amount = Decimal(raw or "")
    except InvalidOperation as exc:
        raise HTTPException(status_code=422, detail=f"Invalid {field} on row {line}") from exc
    field_limit = Decimal("1000000") if field == "labour_hours" else Decimal("10000000000")
    exponent = amount.as_tuple().exponent
    if (
        not amount.is_finite()
        or amount < 0
        or amount >= field_limit
        or not isinstance(exponent, int)
        or exponent < -2
    ):
        raise HTTPException(status_code=422, detail=f"Invalid {field} on row {line}")
    return amount
