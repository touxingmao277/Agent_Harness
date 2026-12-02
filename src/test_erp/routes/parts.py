"""Part list, search, supplier lookup, detail and creation routes."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import request_session
from ..models import Part, Supplier
from ..responses import success
from ..schemas import PartCreate, page_data, part_data
from ..services import paginated_query, require_supplier


router = APIRouter(prefix="/api/parts", tags=["parts"])


@router.get("/get/{part_id}")
def get_part(part_id: int, session: Session = Depends(request_session)):
    part = session.get(Part, part_id)
    if part is None:
        raise HTTPException(status_code=404, detail=f"Part {part_id} not found")
    return success(part_data(part))


@router.get("/search")
def search_parts(name: str = "", session: Session = Depends(request_session)):
    statement = select(Part)
    if name:
        statement = statement.where(Part.name.contains(name))
    rows = session.scalars(statement.order_by(Part.id)).all()
    return success([part_data(row) for row in rows])


@router.get("/supplier/{supplier_id}")
def parts_by_supplier(supplier_id: int, session: Session = Depends(request_session)):
    require_supplier(session, supplier_id)
    statement = select(Part).where(Part.supplier_id == supplier_id).order_by(Part.id)
    return success([part_data(row) for row in session.scalars(statement).all()])


@router.get("/page")
def part_page(
    current: int = Query(default=1, ge=1),
    size: int = Query(default=10, ge=1, le=100),
    name: str | None = None,
    category: str | None = None,
    supplier_id: int | None = Query(default=None, alias="supplierId", ge=1),
    session: Session = Depends(request_session),
):
    conditions = []
    if name:
        conditions.append(Part.name.contains(name))
    if category:
        conditions.append(Part.category == category)
    if supplier_id is not None:
        conditions.append(Part.supplier_id == supplier_id)
    records, total = paginated_query(session, Part, conditions, current, size)
    return success(page_data(records, total, current, size, part_data))


@router.post("/create")
def create_part(payload: PartCreate, session: Session = Depends(request_session)):
    data = payload.model_dump()
    if data["supplier_id"] is not None:
        if session.get(Supplier, data["supplier_id"]) is None:
            raise HTTPException(status_code=400, detail="supplierId does not reference an existing supplier")
    part = Part(**data)
    session.add(part)
    session.commit()
    session.refresh(part)
    return success(part_data(part))
