"""Validated request payloads and response serialization helpers."""
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import Part, Supplier


class SupplierCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    supplier_code: str = Field(alias="supplierCode", min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    contact_person: str | None = Field(default=None, alias="contactPerson")
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    credit_rating: str | None = Field(default=None, alias="creditRating")
    status: int = 1


class PartCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    part_code: str = Field(alias="partCode", min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    purchase_price: Decimal = Field(alias="purchasePrice", ge=0)
    model: str | None = None
    specification: str | None = None
    unit: str | None = None
    suggested_retail_price: Decimal | None = Field(default=None, alias="suggestedRetailPrice", ge=0)
    stock_warning_value: int = Field(default=0, alias="stockWarningValue", ge=0)
    supplier_id: int | None = Field(default=None, alias="supplierId")
    category: str | None = None
    description: str | None = None


class OrderDetailCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    part_id: int = Field(alias="partId", ge=1)
    quantity: int = Field(ge=1)
    unit_price: Decimal = Field(alias="unitPrice", gt=0)
    remark: str | None = None


class OrderCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    order_number: str = Field(alias="orderNumber", min_length=1, max_length=48)
    total_amount: Decimal | None = Field(default=None, alias="totalAmount", ge=0)
    status: int = Field(default=0, ge=0, le=4)
    order_time: str | None = Field(default=None, alias="orderTime")
    remark: str | None = None
    order_detail: list[OrderDetailCreate] = Field(alias="orderDetail", min_length=1)

    @model_validator(mode="before")
    @classmethod
    def reject_client_selected_status(cls, value):
        if isinstance(value, dict) and "status" in value and value["status"] != 0:
            raise ValueError("New orders must start in pending status")
        return value


def supplier_data(supplier: Supplier) -> dict[str, Any]:
    return {
        "id": supplier.id,
        "supplierCode": supplier.supplier_code,
        "name": supplier.name,
        "contactPerson": supplier.contact_person,
        "phone": supplier.phone,
        "email": supplier.email,
        "address": supplier.address,
        "creditRating": supplier.credit_rating,
        "status": supplier.status,
    }


def part_data(part: Part) -> dict[str, Any]:
    return {
        "id": part.id,
        "partCode": part.part_code,
        "name": part.name,
        "model": part.model,
        "specification": part.specification,
        "unit": part.unit,
        "purchasePrice": float(part.purchase_price),
        "suggestedRetailPrice": (
            float(part.suggested_retail_price) if part.suggested_retail_price is not None else None
        ),
        "stockWarningValue": part.stock_warning_value,
        "supplierId": part.supplier_id,
        "category": part.category,
        "description": part.description,
    }


def page_data(records: list[Any], total: int, current: int, size: int, serializer) -> dict[str, Any]:
    return {
        "records": [serializer(record) for record in records],
        "total": total,
        "current": current,
        "size": size,
        "pages": (total + size - 1) // size,
    }
