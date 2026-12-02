"""Supplier list, search, detail, creation and status routes."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import request_session
from ..models import Supplier
from ..responses import success
from ..schemas import SupplierCreate, page_data, supplier_data
from ..services import paginated_query


router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])


@router.get("/search")
def search_suppliers(name: str = "", session: Session = Depends(request_session)):
    statement = select(Supplier)
    if name:
        statement = statement.where(Supplier.name.contains(name))
    rows = session.scalars(statement.order_by(Supplier.id)).all()
    return success([supplier_data(row) for row in rows])


@router.get("/page")
def supplier_page(
    current: int = Query(default=1, ge=1),
    size: int = Query(default=10, ge=1, le=100),
    name: str | None = None,
    status: int | None = Query(default=None, ge=0, le=1),
    credit_rating: Literal["A", "B", "C", "D"] | None = Query(
        default=None, alias="creditRating"
    ),
    session: Session = Depends(request_session),
):
    conditions = []
    if name:
        conditions.append(Supplier.name.contains(name))
    if status is not None:
        conditions.append(Supplier.status == status)
    if credit_rating:
        conditions.append(Supplier.credit_rating == credit_rating)
    records, total = paginated_query(session, Supplier, conditions, current, size)
    return success(page_data(records, total, current, size, supplier_data))


@router.get("/get/{supplier_id}")
def get_supplier(supplier_id: int, session: Session = Depends(request_session)):
    supplier = session.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail=f"Supplier {supplier_id} not found")
    return success(supplier_data(supplier))


@router.post("/create")
def create_supplier(payload: SupplierCreate, session: Session = Depends(request_session)):
    if payload.credit_rating not in (None, "A", "B", "C", "D"):
        raise HTTPException(status_code=400, detail="creditRating must be A, B, C or D")
    if payload.status not in (0, 1):
        raise HTTPException(status_code=400, detail="status must be 0 or 1")
    supplier = Supplier(**payload.model_dump())
    session.add(supplier)
    session.commit()
    session.refresh(supplier)
    return success(supplier_data(supplier))


@router.patch("/update-status/{supplier_id}")
def update_supplier_status(
    supplier_id: int,
    status: int,
    session: Session = Depends(request_session),
):
    if status not in (0, 1):
        raise HTTPException(status_code=400, detail="status must be 0 or 1")
    supplier = session.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail=f"Supplier {supplier_id} not found")
    supplier.status = status
    session.commit()
    return success(supplier_data(supplier))
