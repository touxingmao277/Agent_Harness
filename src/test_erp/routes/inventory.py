"""Inventory read, warning, count and transactional stock movement routes."""
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import request_session
from ..models import Inventory, Part
from ..responses import success
from ..schemas import page_data, part_data
from ..services import paginated_query, require_part


router = APIRouter(prefix="/api/inventory", tags=["inventory"])


def inventory_data(inventory: Inventory, part: Part) -> dict:
    return {
        "id": inventory.id,
        "partId": inventory.part_id,
        "currentQuantity": inventory.current_quantity,
        "safetyStock": inventory.safety_stock,
        "warehouseLocation": inventory.warehouse_location,
        "partDetail": part_data(part),
    }


@router.get("/warning")
def inventory_warning(session: Session = Depends(request_session)):
    rows = session.execute(
        select(Inventory, Part)
        .join(Part, Part.id == Inventory.part_id)
        .where(Inventory.current_quantity < Inventory.safety_stock)
        .order_by(Inventory.id)
    ).all()
    return success([inventory_data(inventory, part) for inventory, part in rows])


@router.get("/page")
def inventory_page(
    current: int = Query(default=1, ge=1),
    size: int = Query(default=10, ge=1, le=100),
    part_name: str | None = Query(default=None, alias="partName"),
    warehouse_location: str | None = Query(default=None, alias="warehouseLocation"),
    session: Session = Depends(request_session),
):
    conditions = []
    if part_name:
        conditions.append(Part.name.contains(part_name))
    if warehouse_location:
        conditions.append(Inventory.warehouse_location == warehouse_location)
    count_query = select(func.count()).select_from(Inventory).join(Part, Part.id == Inventory.part_id)
    rows_query = select(Inventory, Part).join(Part, Part.id == Inventory.part_id)
    for condition in conditions:
        count_query = count_query.where(condition)
        rows_query = rows_query.where(condition)
    if current < 1 or size < 1 or size > 100:
        raise HTTPException(status_code=400, detail="current must be >= 1 and size must be between 1 and 100")
    total = session.scalar(count_query) or 0
    rows = session.execute(
        rows_query.order_by(Inventory.id).offset((current - 1) * size).limit(size)
    ).all()
    data = page_data(rows, total, current, size, lambda row: inventory_data(*row))
    return success(data)


@router.get("/check")
def inventory_check(session: Session = Depends(request_session)):
    rows = session.execute(
        select(Inventory, Part).join(Part, Part.id == Inventory.part_id)
    ).all()
    warning_count = sum(1 for inventory, _part in rows
                        if inventory.current_quantity < inventory.safety_stock)
    total_quantity = sum(inventory.current_quantity for inventory, _part in rows)
    total_value = sum(
        (part.purchase_price * inventory.current_quantity for inventory, part in rows),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    return success({
        "skuCount": len(rows),
        "warningCount": warning_count,
        "totalQuantity": total_quantity,
        "totalValue": float(total_value),
    })


@router.get("/get/{inventory_id}")
def inventory_get(inventory_id: int, session: Session = Depends(request_session)):
    row = session.execute(
        select(Inventory, Part)
        .join(Part, Part.id == Inventory.part_id)
        .where(Inventory.id == inventory_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Inventory {inventory_id} not found")
    return success(inventory_data(*row))


@router.post("/inbound")
def inventory_inbound(
    part_id: int = Query(alias="partId", ge=1),
    quantity: int = Query(gt=0),
    warehouse_location: str | None = Query(default=None, alias="warehouseLocation"),
    session: Session = Depends(request_session),
):
    part = require_part(session, part_id)
    inventory = session.scalar(select(Inventory).where(Inventory.part_id == part_id).order_by(Inventory.id))
    if inventory is None:
        inventory = Inventory(
            part_id=part_id,
            current_quantity=0,
            safety_stock=part.stock_warning_value,
            warehouse_location=warehouse_location or "主仓库",
        )
        session.add(inventory)
    elif warehouse_location:
        inventory.warehouse_location = warehouse_location
    inventory.current_quantity += quantity
    session.commit()
    session.refresh(inventory)
    return success(inventory_data(inventory, part))


@router.post("/outbound")
def inventory_outbound(
    part_id: int = Query(alias="partId", ge=1),
    quantity: int = Query(gt=0),
    session: Session = Depends(request_session),
):
    part = require_part(session, part_id)
    inventory = session.scalar(select(Inventory).where(Inventory.part_id == part_id).order_by(Inventory.id))
    if inventory is None:
        raise HTTPException(status_code=404, detail=f"Inventory for part {part_id} not found")
    if inventory.current_quantity < quantity:
        raise HTTPException(status_code=400, detail="Outbound quantity exceeds current inventory")
    inventory.current_quantity -= quantity
    session.commit()
    return success(inventory_data(inventory, part))
