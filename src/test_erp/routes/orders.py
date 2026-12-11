"""采购订单生命周期和报表路由。"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import request_session
from ..models import Part, PurchaseOrder, PurchaseOrderDetail, Supplier
from ..responses import success
from ..schemas import OrderCreate, page_data, part_data, supplier_data
from ..services import paginated_query


router = APIRouter(prefix="/api/orders", tags=["orders"])
ALLOWED_TRANSITIONS = {0: {1}, 1: {2}, 2: {3}, 3: {4}, 4: set()}
STATUS_LABELS = {0: "待审核", 1: "已审核", 2: "已发货", 3: "已收货", 4: "已完成"}


def _date_bounds(start_date: date | None, end_date: date | None):
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=400, detail="startDate must not be after endDate")
    start = datetime.combine(start_date, time.min) if start_date else None
    end = datetime.combine(end_date + timedelta(days=1), time.min) if end_date else None
    return start, end


def _order_details(session: Session, order_id: int) -> list[dict]:
    rows = session.execute(
        select(PurchaseOrderDetail, Part)
        .join(Part, Part.id == PurchaseOrderDetail.part_id)
        .where(PurchaseOrderDetail.order_id == order_id)
        .order_by(PurchaseOrderDetail.id)
    ).all()
    result = []
    for detail, part in rows:
        result.append({
            "id": detail.id,
            "partId": detail.part_id,
            "quantity": detail.quantity,
            "unitPrice": float(detail.unit_price),
            "remark": detail.remark,
            "partDetail": part_data(part),
        })
    return result


def _order_data(session: Session, order: PurchaseOrder, include_details: bool = True) -> dict:
    payload = {
        "id": order.id,
        "orderNumber": order.order_number,
        "totalAmount": float(order.total_amount),
        "status": order.status,
        "statusName": STATUS_LABELS[order.status],
        "orderTime": order.order_time.strftime("%Y-%m-%d %H:%M:%S"),
        "remark": order.remark,
    }
    if include_details:
        payload["orderDetail"] = _order_details(session, order.id)
    return payload


def _save_details(session: Session, order: PurchaseOrder, payload: OrderCreate) -> Decimal:
    total = Decimal("0.00")
    for item in payload.order_detail:
        if session.get(Part, item.part_id) is None:
            raise HTTPException(status_code=400, detail=f"partId {item.part_id} does not reference an existing part")
        total += item.unit_price * item.quantity
    total = total.quantize(Decimal("0.01"))
    order.total_amount = total
    session.flush()
    for item in payload.order_detail:
        session.add(PurchaseOrderDetail(
            order_id=order.id,
            part_id=item.part_id,
            quantity=item.quantity,
            unit_price=item.unit_price,
            remark=item.remark,
        ))
    return total


def _parse_order_time(value: str | None) -> datetime:
    if value is None:
        return datetime.now().replace(microsecond=0)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        raise HTTPException(status_code=400, detail="orderTime must be an ISO date/time") from None


@router.post("/create")
def create_order(payload: OrderCreate, session: Session = Depends(request_session)):
    order = PurchaseOrder(
        order_number=payload.order_number,
        total_amount=Decimal("0.00"),
        status=0,
        order_time=_parse_order_time(payload.order_time),
        remark=payload.remark,
    )
    session.add(order)
    session.flush()
    _save_details(session, order, payload)
    session.commit()
    session.refresh(order)
    return success(_order_data(session, order))


@router.put("/update/{order_id}")
def update_order(
    order_id: int,
    payload: OrderCreate,
    session: Session = Depends(request_session),
):
    # 先确认订单仍可编辑及新订单号唯一，再替换明细并提交事务。
    order = session.get(PurchaseOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    if order.status != 0:
        raise HTTPException(status_code=400, detail="Only pending orders can be updated")
    if payload.order_number != order.order_number:
        duplicate = session.scalar(select(PurchaseOrder.id).where(
            PurchaseOrder.order_number == payload.order_number,
            PurchaseOrder.id != order_id,
        ))
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="orderNumber already exists")
        order.order_number = payload.order_number
    session.execute(
        PurchaseOrderDetail.__table__.delete().where(PurchaseOrderDetail.order_id == order_id)
    )
    order.remark = payload.remark
    order.order_time = _parse_order_time(payload.order_time)
    _save_details(session, order, payload)
    session.commit()
    session.refresh(order)
    return success(_order_data(session, order))


@router.get("/page")
def order_page(
    current: int = Query(default=1, ge=1),
    size: int = Query(default=10, ge=1, le=100),
    order_number: str | None = Query(default=None, alias="orderNumber"),
    status: int | None = Query(default=None, ge=0, le=4),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    session: Session = Depends(request_session),
):
    start, end = _date_bounds(start_date, end_date)
    conditions = []
    if order_number:
        conditions.append(PurchaseOrder.order_number.contains(order_number))
    if status is not None:
        conditions.append(PurchaseOrder.status == status)
    if start:
        conditions.append(PurchaseOrder.order_time >= start)
    if end:
        conditions.append(PurchaseOrder.order_time < end)
    rows, total = paginated_query(session, PurchaseOrder, conditions, current, size)
    data = page_data(rows, total, current, size, lambda row: _order_data(session, row, False))
    return success(data)


@router.get("/get/{order_id}")
def get_order(order_id: int, session: Session = Depends(request_session)):
    order = session.get(PurchaseOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    return success(_order_data(session, order))


@router.get("/search-details")
def search_order_details(
    part_name: str | None = Query(default=None, alias="partName"),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    session: Session = Depends(request_session),
):
    # 联查订单、零件和供应商，后续按名称及时间条件过滤明细。
    start, end = _date_bounds(start_date, end_date)
    statement = (
        select(PurchaseOrderDetail, PurchaseOrder, Part, Supplier)
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderDetail.order_id)
        .join(Part, Part.id == PurchaseOrderDetail.part_id)
        .outerjoin(Supplier, Supplier.id == Part.supplier_id)
    )
    if part_name:
        statement = statement.where(Part.name.contains(part_name))
    if start:
        statement = statement.where(PurchaseOrder.order_time >= start)
    if end:
        statement = statement.where(PurchaseOrder.order_time < end)
    rows = session.execute(statement.order_by(PurchaseOrder.order_time, PurchaseOrder.id)).all()
    return success([{
        "orderId": order.id,
        "orderNumber": order.order_number,
        "orderTime": order.order_time.strftime("%Y-%m-%d %H:%M:%S"),
        "orderStatus": order.status,
        "partId": detail.part_id,
        "partName": part.name,
        "partCode": part.part_code,
        "quantity": detail.quantity,
        "unitPrice": float(detail.unit_price),
        "amount": float(detail.unit_price * detail.quantity),
        "supplier": supplier_data(supplier) if supplier else None,
    } for detail, order, part, supplier in rows])


@router.get("/statistics")
def order_statistics(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    session: Session = Depends(request_session),
):
    start, end = _date_bounds(start_date, end_date)
    statement = select(PurchaseOrder)
    if start:
        statement = statement.where(PurchaseOrder.order_time >= start)
    if end:
        statement = statement.where(PurchaseOrder.order_time < end)
    orders = session.scalars(statement).all()
    status_counts = {str(status): 0 for status in range(5)}
    for order in orders:
        status_counts[str(order.status)] += 1
    total_amount = sum((order.total_amount for order in orders), Decimal("0.00"))
    return success({
        "orderCount": len(orders),
        "totalAmount": float(total_amount),
        "statusCounts": status_counts,
    })


@router.patch("/update-status/{order_id}")
def update_order_status(
    order_id: int,
    status: int = Query(ge=0, le=4),
    session: Session = Depends(request_session),
):
    order = session.get(PurchaseOrder, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    if status not in ALLOWED_TRANSITIONS[order.status]:
        raise HTTPException(status_code=400, detail="Order status must advance exactly one step")
    order.status = status
    session.commit()
    return success(_order_data(session, order, False))
