"""Deterministic demonstration data for repeatable ERP integration tests."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import delete
from sqlalchemy.orm import Session

from .models import Inventory, Part, PurchaseOrder, PurchaseOrderDetail, Supplier


SUPPLIER_NAMES = [
    "Supplier A", "Supplier B", "Supplier C", "Supplier D", "Supplier E",
    "Supplier F", "Supplier G", "Supplier H", "Supplier I", "Supplier J",
]
CATEGORIES = ["发动机系统", "制动系统", "电气系统", "传动系统"]
PART_NAMES = [
    "活塞环", "气门组件", "机油滤芯", "发动机垫片", "离合器片", "前刹车片", "后刹车片",
    "制动盘", "制动液管", "刹车拉线", "火花塞", "点火线圈", "前照灯总成", "整流器",
    "启动继电器", "驱动链条", "前链轮", "后链轮", "传动皮带", "离合器拉线",
]


def reset_database(session: Session) -> None:
    """Replace all business records with the same fixed dataset."""
    for model in (PurchaseOrderDetail, Inventory, PurchaseOrder, Part, Supplier):
        session.execute(delete(model))
    session.flush()

    suppliers = [
        Supplier(
            id=index + 1,
            supplier_code=f"SUP-{index + 1:03d}",
            name=name,
            contact_person=f"联系人{index + 1}",
            phone=f"1380000{index + 1:04d}",
            email=f"supplier{index + 1}@example.test",
            address=f"Example Province Example City Industrial Park {index + 1}",
            credit_rating="D" if index == 8 else ["A", "B", "C", "D"][index % 4],
            status=0 if index == 8 else 1,
        )
        for index, name in enumerate(SUPPLIER_NAMES)
    ]
    session.add_all(suppliers)
    session.flush()

    parts = []
    for index in range(40):
        category_index = index % len(CATEGORIES)
        base_name = PART_NAMES[index % len(PART_NAMES)]
        parts.append(Part(
            id=index + 1,
            part_code=f"PART-{index + 1:04d}",
            name=base_name if index < len(PART_NAMES) else f"{base_name}-{index + 1:02d}",
            model=f"M-{index + 1:03d}",
            specification=f"规格 {index + 1}",
            unit="件",
            purchase_price=Decimal(f"{12 + (index * 7 % 180)}.{(index * 13) % 100:02d}"),
            suggested_retail_price=Decimal(f"{20 + (index * 9 % 260)}.{(index * 11) % 100:02d}"),
            stock_warning_value=20 + (index % 5) * 5,
            supplier_id=(index % len(suppliers)) + 1,
            category=CATEGORIES[category_index],
            description=f"用于测试采购分析的{base_name}。",
        ))
    session.add_all(parts)
    session.flush()

    inventory_rows = []
    for index, part in enumerate(parts):
        safety_stock = part.stock_warning_value
        quantity = 0 if index == 5 else (safety_stock - 1 if index < 8 else safety_stock + 15 + index)
        inventory_rows.append(Inventory(
            id=index + 1,
            part_id=part.id,
            current_quantity=quantity,
            safety_stock=safety_stock,
            warehouse_location="主仓库",
        ))
    session.add_all(inventory_rows)
    session.flush()

    for index in range(25):
        status = index % 5
        order = PurchaseOrder(
            id=index + 1,
            order_number=f"PO2026{(index % 6) + 1:02d}{index + 1:03d}",
            total_amount=Decimal("0.00"),
            status=status,
            order_time=datetime(2026, (index % 6) + 1, (index % 27) + 1, 10, 0, 0),
            remark=f"固定演示订单 {index + 1}",
        )
        session.add(order)
        first_part_index = (index * 2) % len(parts)
        detail_specs = [
            (parts[first_part_index], 2 + (index % 8)),
            (parts[(first_part_index + 1) % len(parts)], 1 + (index % 5)),
        ]
        total = Decimal("0.00")
        for part, quantity in detail_specs:
            price = part.purchase_price
            total += price * quantity
            session.add(PurchaseOrderDetail(
                order_id=order.id,
                part_id=part.id,
                quantity=quantity,
                unit_price=price,
            ))
        order.total_amount = total.quantize(Decimal("0.01"))

    session.commit()
