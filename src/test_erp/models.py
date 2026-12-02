"""Database models for the local procurement ERP simulator."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        CheckConstraint("status IN (0, 1)", name="ck_suppliers_status"),
        CheckConstraint(
            "credit_rating IS NULL OR credit_rating IN ('A', 'B', 'C', 'D')",
            name="ck_suppliers_credit_rating",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(80))
    phone: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(160))
    address: Mapped[str | None] = mapped_column(String(240))
    credit_rating: Mapped[str | None] = mapped_column(String(1))
    status: Mapped[int] = mapped_column(default=1, nullable=False)


class Part(Base):
    __tablename__ = "parts"
    __table_args__ = (
        CheckConstraint("purchase_price >= 0", name="ck_parts_purchase_price"),
        CheckConstraint(
            "suggested_retail_price IS NULL OR suggested_retail_price >= 0",
            name="ck_parts_retail_price",
        ),
        CheckConstraint("stock_warning_value >= 0", name="ck_parts_warning_value"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    part_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    model: Mapped[str | None] = mapped_column(String(80))
    specification: Mapped[str | None] = mapped_column(String(160))
    unit: Mapped[str | None] = mapped_column(String(20))
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    suggested_retail_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    stock_warning_value: Mapped[int] = mapped_column(default=0, nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    category: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(String(500))


class Inventory(Base):
    __tablename__ = "inventory"
    __table_args__ = (
        UniqueConstraint("part_id", "warehouse_location", name="uq_inventory_part_warehouse"),
        CheckConstraint("current_quantity >= 0", name="ck_inventory_quantity"),
        CheckConstraint("safety_stock >= 0", name="ck_inventory_safety_stock"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("parts.id"), nullable=False)
    current_quantity: Mapped[int] = mapped_column(nullable=False)
    safety_stock: Mapped[int] = mapped_column(nullable=False)
    warehouse_location: Mapped[str] = mapped_column(String(80), default="主仓库", nullable=False)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("status BETWEEN 0 AND 4", name="ck_purchase_orders_status"),
        CheckConstraint("total_amount >= 0", name="ck_purchase_orders_total_amount"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[int] = mapped_column(default=0, nullable=False)
    order_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    remark: Mapped[str | None] = mapped_column(String(500))


class PurchaseOrderDetail(Base):
    __tablename__ = "purchase_order_details"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="ck_purchase_order_details_quantity"),
        CheckConstraint("unit_price > 0", name="ck_purchase_order_details_unit_price"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False)
    part_id: Mapped[int] = mapped_column(ForeignKey("parts.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    remark: Mapped[str | None] = mapped_column(String(240))
