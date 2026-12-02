"""Reusable query operations for ERP route handlers."""
from collections.abc import Sequence
from typing import Any, TypeVar

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Part, Supplier


ModelT = TypeVar("ModelT")


def paginated_query(
    session: Session,
    model: type[ModelT],
    conditions: Sequence[Any],
    current: int,
    size: int,
) -> tuple[list[ModelT], int]:
    if current < 1 or size < 1 or size > 100:
        raise HTTPException(status_code=400, detail="current must be >= 1 and size must be between 1 and 100")
    count_query = select(func.count()).select_from(model)
    rows_query = select(model)
    for condition in conditions:
        count_query = count_query.where(condition)
        rows_query = rows_query.where(condition)
    total = session.scalar(count_query) or 0
    records = list(session.scalars(
        rows_query.order_by(model.id.asc()).offset((current - 1) * size).limit(size)
    ).all())
    return records, total


def require_supplier(session: Session, supplier_id: int) -> Supplier:
    supplier = session.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail=f"Supplier {supplier_id} not found")
    return supplier


def require_part(session: Session, part_id: int) -> Part:
    part = session.get(Part, part_id)
    if part is None:
        raise HTTPException(status_code=404, detail=f"Part {part_id} not found")
    return part
