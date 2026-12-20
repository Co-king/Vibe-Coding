import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from botocore.exceptions import BotoCoreError
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import cache, storage
from app.accounts import router as accounts
from app.admin import panel
from app.auth import Identity
from app.database import engine, get_session
from app.models import (
    Appointment,
    AppointmentStatus,
    CallRating,
    Pet,
    Service,
    VoiceModels,
    WorkingHours,
)
from app.schedule import LOCAL, bounds, free_windows, utc_naive
from app.schemas import (
    AppointmentCreate,
    AppointmentDetail,
    AppointmentRead,
    CancellationRequest,
    RescheduleRequest,
    ServiceRead,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        try:
            await asyncio.to_thread(storage.ensure_bucket)
        except BotoCoreError:
            pass
        yield
    finally:
        await cache.close()
        await engine.dispose()


app = FastAPI(title="Pet Care API", lifespan=lifespan)
app.include_router(accounts)
app.mount("/admin", panel.app)
Session = Annotated[AsyncSession, Depends(get_session)]


@app.get("/voice/models")
async def voice_models(identity: Identity, session: Session) -> dict[str, object]:
    if identity[1] != "voice":
        raise HTTPException(403, "Voice token required")
    row = await session.get(VoiceModels, 1)
    if row is None:
        raise HTTPException(503, "Configure voice models in the admin panel")
    return {"stt": row.stt, "llm": row.llm, "tts": row.tts, "voices": row.voices}


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> Response:
    if request.url.path in ("/auth/register", "/auth/login"):
        return JSONResponse(status_code=422, content={"detail": "Invalid account fields"})
    return await request_validation_exception_handler(request, exc)


@app.get("/services", response_model=list[ServiceRead])
async def list_services(session: Session) -> list[ServiceRead]:
    cached = await cache.get_json("catalog:services")
    if cached is not None:
        return cached
    services = (await session.scalars(select(Service).order_by(Service.id))).all()
    result = [ServiceRead.model_validate(service) for service in services]
    await cache.set_json("catalog:services", [service.model_dump(mode="json") for service in result])
    return result


@app.get("/services/{id}", response_model=ServiceRead)
async def get_service(id: int, session: Session) -> Service:
    service = await session.get(Service, id)
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    return service


@app.get("/working-hours")
async def working_hours(session: Session) -> dict[str, object]:
    cached = await cache.get_json("schedule:working-hours")
    if cached is not None:
        return cached
    rows = await session.scalars(select(WorkingHours).order_by(WorkingHours.weekday))
    result = {
        "timezone": LOCAL.key,
        "week": [
            {
                "day": "周" + "一二三四五六日"[row.weekday],
                "opens": row.opens_at.isoformat(),
                "closes": row.closes_at.isoformat(),
            }
            for row in rows
        ],
    }
    await cache.set_json("schedule:working-hours", result)
    return result


@app.get("/availability")
async def availability(date: date, session: Session, pet_id: int | None = None) -> dict[str, object]:
    hours = await bounds(session, date)
    return {
        "timezone": LOCAL.key,
        "opening": hours[0].isoformat() if hours else None,
        "closing": hours[1].isoformat() if hours else None,
        "windows": [
            {"start": start.isoformat(), "end": end.isoformat()}
            for start, end in await free_windows(session, hours, pet_id=pet_id)
        ],
    }


@app.get("/account/appointments", response_model=list[AppointmentDetail])
async def account_appointments(identity: Identity, session: Session) -> list[AppointmentDetail]:
    rows = await session.execute(
        select(Appointment, Pet.name, Service)
        .join(Pet, Appointment.pet_id == Pet.id)
        .join(Service, Appointment.service_id == Service.id)
        .where(Pet.user_id == identity[0])
        .order_by(Appointment.appointment_time.desc(), Appointment.id.desc())
    )
    return [
        AppointmentDetail(
            **AppointmentRead.model_validate(appointment).model_dump(),
            pet_name=name,
            service=ServiceRead.model_validate(service),
        )
        for appointment, name, service in rows
    ]


@app.post("/appointments", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
async def create_appointment(
    payload: AppointmentCreate,
    identity: Identity,
    session: Session,
) -> Appointment:
    async with session.begin():
        # All bookings share one workstation. Lock the same catalog row before querying slots.
        await session.scalar(select(Service.id).order_by(Service.id).limit(1).with_for_update())
        pet = await session.get(Pet, payload.pet_id, with_for_update={"read": True})
        if pet is None or pet.user_id != identity[0] or pet.deleted:
            raise HTTPException(status_code=404, detail="Pet not found")
        service = await session.get(Service, payload.service_id, with_for_update={"read": True})
        if service is None:
            raise HTTPException(status_code=404, detail="Service not found")
        start = payload.appointment_time.astimezone(LOCAL)
        hours = await bounds(session, start.date())
        if hours is None or not max(hours[0], datetime.now(LOCAL)) <= start < hours[1]:
            raise HTTPException(409, "Appointment must start during future business hours")
        end = start + timedelta(minutes=service.duration_minutes)
        if not any(a <= start and end <= b for a, b in await free_windows(session, hours, pet_id=pet.id)):
            raise HTTPException(409, "Slot unavailable for this service duration")
        appointment = Appointment(
            pet_id=payload.pet_id,
            service_id=payload.service_id,
            appointment_time=utc_naive(start),
        )
        session.add(appointment)
        await session.flush()
        await session.refresh(appointment)
    return appointment


@app.patch("/account/appointments/{appointment_id}", response_model=AppointmentRead)
async def change_appointment(
    appointment_id: int, payload: RescheduleRequest | CancellationRequest,
    identity: Identity, session: Session,
) -> Appointment:
    async with session.begin():
        await session.scalar(select(Service.id).order_by(Service.id).limit(1).with_for_update())
        appointment = await session.scalar(
            select(Appointment).join(Pet)
            .where(Appointment.id == appointment_id, Pet.user_id == identity[0])
            .with_for_update()
        )
        if appointment is None:
            raise HTTPException(404, "找不到该预约。")
        if appointment.status == AppointmentStatus.confirmed:
            raise HTTPException(409, "预约已确认，请联系门店改期或取消。")
        if appointment.status != AppointmentStatus.pending:
            raise HTTPException(409, "这笔预约已结束，无法改期或取消。")
        if utc_naive(payload.expected_time) != appointment.appointment_time:
            raise HTTPException(409, "预约时间已变更，请核对最新记录后再操作。")
        if isinstance(payload, RescheduleRequest):
            start = payload.appointment_time.astimezone(LOCAL)
            hours = await bounds(session, start.date())
            service = await session.get_one(Service, appointment.service_id)
            end = start + timedelta(minutes=service.duration_minutes)
            windows = await free_windows(session, hours, exclude_id=appointment.id, pet_id=appointment.pet_id)
            if not any(a <= start and end <= b for a, b in windows):
                raise HTTPException(409, "该时段无法安排整个项目，请选择其他时间。")
            appointment.appointment_time = utc_naive(start)
        else:
            appointment.status = AppointmentStatus.cancelled
    return appointment


class RatingInput(BaseModel):
    stars: int = Field(ge=1, le=5, strict=True)
    tags: list[Literal["听得准", "回复及时", "语音自然", "预约省心", "识别不准确",
                       "回复太慢", "容易被打断", "语音不自然", "预约流程不清楚"]] = Field(default_factory=list, max_length=5)
    comment: str | None = Field(default=None, max_length=300)


@app.put("/account/call-ratings/{call_id}", status_code=204)
async def rate_call(call_id: UUID, payload: RatingInput, identity: Identity, session: Session) -> Response:
    stmt = insert(CallRating).values(user_id=identity[0], call_id=str(call_id), **payload.model_dump())
    await session.execute(stmt.on_duplicate_key_update(**payload.model_dump()))
    await session.commit()
    return Response(status_code=204)
