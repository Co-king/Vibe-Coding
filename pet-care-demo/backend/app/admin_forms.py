"""Typed create, replace and delete forms for the six business tables."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from openadmin import spec
from openadmin.fastapi import AdminPage
from openadmin.fastapi.refs import reference
from pydantic import BaseModel, Field, PositiveInt, create_model
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import passwords
from app.database import get_session
from app.models import Appointment, AppointmentStatus, CallRating, Pet, Service, User, WorkingHours
from app.schedule import LOCAL, bounds, free_windows, utc_naive
from app.schemas import PasswordInput, PetCreate, Profile

Session = Annotated[AsyncSession, Depends(get_session)]
bulk_routes = APIRouter()


class UserCreate(Profile, PasswordInput):
    pass


class PetFields(PetCreate):
    user_id: PositiveInt


class ServiceFields(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    duration_minutes: PositiveInt


class HourFields(BaseModel):
    opens_at: time
    closes_at: time


STATUS_LABELS = {
    AppointmentStatus.pending: "待确认", AppointmentStatus.confirmed: "已确认",
    AppointmentStatus.completed: "已完成", AppointmentStatus.cancelled: "已取消",
}


class BookingFields(BaseModel):
    pet_id: PositiveInt
    service_id: PositiveInt
    appointment_time: datetime = Field(
        title="预约时间（门店时间）",
        json_schema_extra={"format": "local-date-time"},
    )
    status: Literal["待确认", "已确认", "已完成", "已取消"] = Field(title="状态")


class ReviewFields(BaseModel):
    stars: int = Field(ge=1, le=5)
    tags: list[str] = Field(default_factory=list, max_length=5)
    comment: str | None = Field(default=None, max_length=300)


class IdKey(BaseModel):
    id: PositiveInt


class WeekKey(BaseModel):
    weekday: int = Field(ge=0, le=6, title="星期编号（周一为0，周日为6）")


class ReviewKey(BaseModel):
    user_id: PositiveInt
    call_id: UUID


TABLES = [
    ("用户", User, IdKey, UserCreate, Profile),
    ("宠物", Pet, IdKey, PetFields, PetFields),
    ("服务项目", Service, IdKey, ServiceFields, ServiceFields),
    ("营业时段", WorkingHours, WeekKey, HourFields, HourFields),
    ("预约", Appointment, IdKey, BookingFields, BookingFields),
    ("通话评价", CallRating, ReviewKey, ReviewFields, ReviewFields),
]


def register_forms(page: AdminPage, label, model, key_schema, create_schema, edit_schema):
    def register(operation, schema, title):
        @page.action(f"{operation}{model.__name__} {title}{label}",
                     is_hidden=model is Appointment or operation != "Create")
        async def mutate(payload: schema, session: Session) -> spec.Action:
            values = payload.model_dump()
            key = {k: values.pop(k) for k in key_schema.model_fields if k in values}
            if "call_id" in key:
                key["call_id"] = str(key["call_id"])
            if model is Appointment:
                if "status" in values:
                    values["status"] = next(k for k, v in STATUS_LABELS.items() if v == values["status"])
                await session.scalar(select(Service.id).order_by(Service.id).limit(1).with_for_update())
            row = None
            if operation != "Create":
                row = await session.get(model, key, with_for_update=True)
                if row is None:
                    raise HTTPException(404, "记录不存在")
            if operation == "Delete":
                await session.delete(row)
            else:
                if model is User:
                    values["name"] = values.pop("real_name")
                    if "password" in values:
                        values["password_hash"] = passwords.hash(values.pop("password").get_secret_value())
                if model is WorkingHours and values["opens_at"] >= values["closes_at"]:
                    raise HTTPException(422, "关门时间须晚于开门时间")
                if model is Appointment:
                    start = values["appointment_time"]
                    start = start.astimezone(LOCAL) if start.tzinfo else start.replace(tzinfo=LOCAL)
                    values["appointment_time"] = utc_naive(start)
                    changed = row is None or row.status == AppointmentStatus.cancelled or any(
                        values[k] != getattr(row, k) for k in ("appointment_time", "service_id", "pet_id")
                    )
                    if changed and values["status"] != AppointmentStatus.cancelled:
                        service = await session.get(Service, values["service_id"])
                        if service is None:
                            raise HTTPException(404, "服务项目不存在")
                        windows = await free_windows(
                            session, await bounds(session, start.date()),
                            exclude_id=row.id if row else None, pet_id=values["pet_id"],
                        )
                        end = start + timedelta(minutes=service.duration_minutes)
                        if not any(a <= start and end <= b for a, b in windows):
                            raise HTTPException(409, "请选择营业时间内足够长的未来空闲时段")
                if row is None:
                    session.add(model(**key, **values))
                else:
                    for field, value in values.items():
                        setattr(row, field, value)
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise HTTPException(409, "数据重复、关联记录不存在或此记录仍被引用") from exc
            return {"toast": f"{label}已{title}"}

        # Keep OpenAdmin's stable action ID while localizing its public label.
        page.components[-1]["name"] = f"{title}{label}"
        return reference(mutate)

    def keyed(name, schema):
        return create_model(model.__name__ + name, __base__=(schema, key_schema))

    register("Create", create_schema if key_schema is IdKey else keyed("Create", create_schema), "新增")
    edit = register("Edit", keyed("Edit", edit_schema), "修改")
    delete = register("Delete", key_schema, "删除")

    @bulk_routes.post(f"/bulk-delete/{model.__name__}")
    async def bulk_delete(keys: list[key_schema], session: Session):
        if not keys:
            raise HTTPException(422, "请先勾选记录")
        try:
            async with session.begin():
                for item in keys:
                    key = item.model_dump(mode="json")
                    row = await session.get(model, key, with_for_update=True)
                    if row is None:
                        raise HTTPException(409, "记录已变更，请刷新后重试")
                    await session.delete(row)
        except IntegrityError as exc:
            raise HTTPException(409, "所选记录仍被引用，未执行删除") from exc
        return {"count": len(keys)}

    def row_actions(values):
        key = {field: values[field] for field in key_schema.model_fields}
        fields = {field: values[field] for field in edit_schema.model_fields}
        return [
            {"label": "编辑", "reference": edit, "params": {**key, **fields}},
            {"label": "删除", "reference": delete, "params": key},
        ]

    return row_actions
