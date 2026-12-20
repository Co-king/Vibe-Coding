"""Store operations panel mounted inside the business API."""

import asyncio
import base64
import binascii
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC
from html import escape
from importlib.resources import files
from typing import Annotated
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from openadmin import spec
from openadmin.fastapi import AdminPage, AdminPanel
from openadmin.fastapi.refs import reference
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.base import RequestResponseEndpoint

from app import storage
from app.admin_forms import STATUS_LABELS, TABLES, bulk_routes, register_forms
from app.config import Settings
from app.database import get_session
from app.models import (
    Appointment,
    AppointmentStatus,
    CallRating,
    Pet,
    Service,
    User,
    VoiceModels,
    WorkingHours,
)
from app.schedule import LOCAL

Session = Annotated[AsyncSession, Depends(get_session)]
dashboard = AdminPage("Dashboard 仪表盘")
records = AdminPage("Records 门店资料")
bookings = AdminPage("Bookings 预约管理")


@dashboard.stat("Users 注册用户")
async def user_count(session: Session) -> spec.Stat:
    return await session.scalar(select(func.count()).select_from(User)) or 0


@dashboard.stat("Pets 登记宠物")
async def pet_count(session: Session) -> spec.Stat:
    return await session.scalar(select(func.count()).select_from(Pet).where(Pet.deleted.is_(False))) or 0


@dashboard.stat("Pending 待确认预约")
async def pending_count(session: Session) -> spec.Stat:
    query = (
        select(func.count())
        .select_from(Appointment)
        .where(Appointment.status == AppointmentStatus.pending)
    )
    return await session.scalar(query) or 0


@dashboard.bar_chart("Status 预约状态分布", data_key="status", config={"count": {"name": "预约数"}})
async def status_chart(session: Session) -> spec.BarChart:
    rows = await session.execute(
        select(Appointment.status, func.count()).group_by(Appointment.status)
    )
    counts = {status: count for status, count in rows}
    return [
        {"status": status.value, "count": counts.get(status, 0)} for status in AppointmentStatus
    ]


@dashboard.bar_chart(
    "Services 各项目有效预约数", data_key="name", config={"count": {"name": "预约数"}}
)
async def service_chart(session: Session) -> spec.BarChart:
    query = (
        select(Service.name, func.count(Appointment.id))
        .outerjoin(
            Appointment,
            (Appointment.service_id == Service.id)
            & (Appointment.status != AppointmentStatus.cancelled),
        )
        .group_by(Service.id, Service.name)
        .order_by(Service.id)
    )
    return [{"name": name, "count": count} for name, count in await session.execute(query)]


@records.table("Reviews 通话评价")
async def call_reviews(session: Session) -> spec.Table:
    reviews = await session.scalars(select(CallRating))
    data = []
    for review in reviews:
        try:
            call_id = UUID(review.call_id)
            available = await asyncio.to_thread(storage.has_recording, review.user_id, call_id)
        except (ValueError, BotoCoreError):
            available = False
        if not available:
            available = (settings.call_recordings_dir / str(review.user_id) / f"{review.call_id}.wav").is_file()
        data.append({
            "用户编号": review.user_id,
            "通话编号": review.call_id,
            "通话录音": f"recordings/{review.user_id}/{review.call_id}" if available else None,
            "星级": review.stars,
            "原因": "、".join(review.tags or []),
            "补充意见": review.comment or "",
            "__actions__": actions[CallRating](vars(review)),
        })
    return {
        "data": data
    }




@records.table("Accounts 用户")
async def accounts(session: Session) -> spec.Table:
    query = select(User.id, User.username, User.name, User.phone, User.gender).order_by(User.id)
    return {"data": [
        {**row, "__actions__": actions[User]({**row, "real_name": row["name"]})}
        for row in (await session.execute(query)).mappings()
    ]}


@records.table("Pets 宠物")
async def pets(session: Session) -> spec.Table:
    query = select(
        Pet.id, Pet.user_id, Pet.name, User.username, Pet.species, Pet.breed, Pet.age_years
    ).join(User).where(Pet.deleted.is_(False))
    return {"data": [
        {**row, "__actions__": actions[Pet](row)}
        for row in (await session.execute(query)).mappings()
    ]}


@records.table("Catalog 服务项目")
async def catalog(session: Session) -> spec.Table:
    query = select(Service.id, Service.name, Service.price, Service.duration_minutes)
    return {"data": [
        {**row, "__actions__": actions[Service](row)}
        for row in (await session.execute(query)).mappings()
    ]}


@records.table("Hours 营业时间")
async def hours(session: Session) -> spec.Table:
    query = select(WorkingHours).order_by(WorkingHours.weekday)
    return {
        "data": [
            {
                "weekday": h.weekday,
                "星期": "一二三四五六日"[h.weekday],
                "开门": str(h.opens_at),
                "关门": str(h.closes_at),
                "__actions__": actions[WorkingHours](vars(h)),
            }
            for h in await session.scalars(query)
        ]
    }


@bookings.table("Appointments 预约记录")
async def appointments(session: Session) -> spec.Table:
    query = (
        select(
            Appointment.id,
            Appointment.pet_id,
            Appointment.service_id,
            User.username,
            Pet.name.label("pet"),
            Service.name.label("service"),
            Appointment.appointment_time,
            Appointment.status,
        )
        .select_from(Appointment)
        .join(Pet, Appointment.pet_id == Pet.id)
        .join(User)
        .join(Service, Appointment.service_id == Service.id)
        .order_by(Appointment.appointment_time.desc())
    )
    return {
        "data": [
            {
                **row,
                "status": STATUS_LABELS[row["status"]],
                "__actions__": actions[Appointment]({
                    **row,
                    "status": STATUS_LABELS[row["status"]],
                    "appointment_time": row["appointment_time"].replace(tzinfo=UTC)
                    .astimezone(LOCAL).replace(tzinfo=None).isoformat(),
                }),
                "appointment_time": row["appointment_time"]
                .replace(tzinfo=UTC)
                .astimezone(LOCAL)
                .strftime("%Y-%m-%d %H:%M"),
            }
            for row in (await session.execute(query)).mappings()
        ]
    }


class StatusChange(BaseModel):
    appointment_id: int = Field(gt=0, title="预约编号")
    status: AppointmentStatus = Field(title="目标状态")


@bookings.form("Update 更新预约状态", is_hidden=True)
async def change_status(payload: StatusChange, session: Session) -> spec.Form:
    appointment = await session.get(Appointment, payload.appointment_id, with_for_update=True)
    if appointment is None:
        raise HTTPException(404, "预约不存在")
    transitions = {
        AppointmentStatus.pending: {AppointmentStatus.confirmed, AppointmentStatus.cancelled},
        AppointmentStatus.confirmed: {AppointmentStatus.completed, AppointmentStatus.cancelled},
    }
    if payload.status != appointment.status and payload.status not in transitions.get(
        appointment.status, set()
    ):
        raise HTTPException(409, "当前预约状态不支持此操作")
    appointment.status = payload.status
    await session.commit()
    return {"toast": "预约状态已更新"}


@dashboard.bar_chart("Volume 业务表数据量", data_key="table", config={"count": {"name": "记录数"}})
async def table_counts(session: Session) -> spec.BarChart:
    counts = select(
        *(select(func.count()).select_from(model).scalar_subquery() for _, model, *_ in TABLES)
    )
    row = (await session.execute(counts)).one()
    return [{"table": table[0], "count": count} for table, count in zip(TABLES, row, strict=True)]


@dashboard.bar_chart(
    "Ratings 通话评价星级分布",
    data_key="rating",
    config={"count": {"name": "评价数"}},
)
async def rating_chart(session: Session) -> spec.BarChart:
    query = select(CallRating.stars, func.count()).group_by(CallRating.stars)
    counts = {stars: count for stars, count in await session.execute(query)}
    return [{"rating": f"{stars}星", "count": counts.get(stars, 0)} for stars in range(1, 6)]


# OpenAdmin 0.7.24 publishes bar-chart endpoints but its bundled page only renders markdown.
def register_chart_view(title: str, key: str, load: Callable[[Session], Awaitable[list]]) -> None:
    @dashboard.markdown(title)
    async def chart_view(session: Session) -> spec.Markdown:
        rows = await load(session)
        if not rows:
            return "暂无数据"
        maximum = max(1, max(row["count"] for row in rows))
        bars = []
        for row in rows:
            label = escape(str(row[key]))
            count = int(row["count"])
            bars.append(
                '<div style="display:grid;grid-template-columns:minmax(5em,1fr) 2fr auto;'
                'align-items:center;gap:0.75em;margin:0.5em 0">'
                f'<span>{label}</span><span style="background:#e2e8f0;height:0.7em">'
                f'<span style="display:block;background:#0f766e;height:100%;'
                f'width:{100 * count / maximum:.4f}%"></span></span><b>{count}</b></div>'
            )
        return "<div>" + "".join(bars) + "</div>"


register_chart_view("Reviews 通话评价星级分布", "rating", rating_chart)


@dashboard.markdown("Bookings 预约状态分布")
async def booking_mix(session: Session) -> spec.Markdown:
    labels = {
        "pending": ("待确认", "#c18023"),
        "confirmed": ("已确认", "#4282b4"),
        "completed": ("已完成", "#168578"),
        "cancelled": ("已取消", "#89929c"),
    }
    rows = await status_chart(session)
    total = sum(row["count"] for row in rows)
    start = 0
    stops, legend = [], []
    for row in rows:
        label, color = labels[row["status"]]
        count = row["count"]
        end = start + count
        if count:
            stops.append(f"{color} {100 * start / total}% {100 * end / total}%")
        start = end
        legend.append(
            f'<div><span style="color:{color}">●</span> {label}　<b>{count}</b></div>'
        )
    fill = f'conic-gradient({", ".join(stops)})' if total else "#e2e8f0"
    # A single color stop is not a valid CSS gradient.
    if len(stops) == 1:
        fill = stops[0].split()[0]
    return (
        '<div style="display:flex;align-items:center;gap:2em;flex-wrap:wrap">'
        f'<div style="background:{fill};border-radius:50%;width:8em;height:8em;'
        'display:grid;place-items:center"><div style="background:Canvas;color:CanvasText;'
        'border-radius:50%;width:6em;height:6em;display:grid;align-content:center;'
        f'text-align:center"><strong>{total}</strong><small>总预约</small></div></div>'
        f'<div>{"".join(legend)}</div></div>'
    )


@dashboard.markdown("Catalog 各项目有效预约数")
async def service_ranking(session: Session) -> spec.Markdown:
    rows = sorted(await service_chart(session), key=lambda r: (-r["count"], r["name"]))
    items = "".join(
        f'<tr><td>{i}</td><td>{escape(row["name"])}</td><td>{row["count"]}</td></tr>'
        for i, row in enumerate(rows, 1)
    )
    if not items:
        return "暂无服务项目"
    return (
        '<table><thead><tr><th>序号</th><th>服务项目</th><th>预约数</th></tr></thead>'
        f'<tbody>{items}</tbody></table>'
    )


@dashboard.markdown("Records 业务表数据量")
async def record_totals(session: Session) -> spec.Markdown:
    cells = "".join(
        '<div style="border-left:2px solid #7294a0;padding-left:0.8em">'
        f'<small>{escape(row["table"])}</small><strong style="display:block;font-size:1.5em">'
        f'{row["count"]}</strong></div>'
        for row in await table_counts(session)
    )
    return (
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(7em,1fr));'
        f'gap:1em">{cells}</div>'
    )


actions = {}
for label, model, key_schema, create_schema, edit_schema in TABLES:
    page = bookings if model is Appointment else records
    actions[model] = register_forms(page, label, model, key_schema, create_schema, edit_schema)

model_page = AdminPage("Models 语音模型")


class ModelForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    stt: str = Field(title="STT 实时识别模型", min_length=1, max_length=128)
    llm: str = Field(title="LLM 对话模型", min_length=1, max_length=128)
    tts: str = Field(title="TTS 合成模型", min_length=1, max_length=128)
    voices: str = Field(title="该 TTS 模型支持的音色 ID（逗号分隔）", min_length=1)


@model_page.action("Save 保存语音模型", is_hidden=True)
async def save_models(payload: ModelForm, session: Session) -> spec.Action:
    voices = list(dict.fromkeys(v.strip() for v in payload.voices.replace("，", ",").split(",") if v.strip()))
    if not voices:
        raise HTTPException(422, "请至少填写一个音色 ID")
    values = {**payload.model_dump(), "voices": voices}
    stmt = insert(VoiceModels).values(id=1, **values)
    await session.execute(stmt.on_duplicate_key_update(**values))
    await session.commit()
    return {"toast": "已保存，新通话将使用此配置"}


@model_page.table("Active 当前模型")
async def current_models(session: Session) -> spec.Table:
    row = await session.get(VoiceModels, 1)
    fields = dict(stt=row.stt, llm=row.llm, tts=row.tts, voices=", ".join(row.voices)) if row else {}
    return {"data": [{
        **(fields or {"状态": "待配置"}),
        "__actions__": [{"label": "配置模型和音色", "reference": reference(save_models), "params": fields}],
    }]}


panel = AdminPanel("Pet Care 门店管理")
panel.app.include_router(bulk_routes)
panel.section("Store 门店", pages=[dashboard, records, bookings, model_page])
settings = Settings()


@panel.app.get("/assets/PageView-CLU0Ui_p.js", response_model=None)
async def records_table_client() -> Response:
    # Place the native action trigger inside the active tab in OpenAdmin 0.7.24.
    asset = files("openadmin").joinpath("__client__", "assets", "PageView-CLU0Ui_p.js")
    script = asset.read_text(encoding="utf-8")
    field = 'e.datetime?(T(),M(ba'
    script = script.replace(field, 't.name==="appointment_time"?appointmentTimeInput(t,e):' + field)
    script = script.replace(
        "function f(e){let n=t.initialValues?.[e];",
        'function f(e){if(e==="appointment_time")return false;let n=t.initialValues?.[e];',
    )
    cell = "cell:({row:r,getValue:i})=>{let a=i();"
    script = script.replace(
        cell, cell + 'if(e==="通话录音")return a?n("audio",{controls:true,preload:"none",'
        'src:a,"aria-label":"播放通话录音",style:"width:112px;height:32px"}):n("span",{},"暂无录音");'
    )
    script = script.replace(
        "c(n).length||c(a).length?",
        "(e.pageId!==\u0027records-\u0027&&c(n).length)||c(a).length?",
    )
    script = script.replace('P(t.$slots,`toolbar-start`)', 'P(t.$slots,`toolbar-start`,{table:c(n)})')
    script = script.replace(
        'setup(e){let t=e,{columns:n,rows:a,isLoading:o',
        'setup(e){const cache=ie(),busy=N(false);let t=e,{columns:n,rows:a,isLoading:o',
    )
    script = script.replace(
        'ee({_:2},[c(l)?{name:`toolbar-start`',
        'ee({_:2},[["records-","bookings-"].includes(e.pageId)?{name:"toolbar-start",'
        'fn:O(({table})=>recordsToolbar(e,table,cache,busy))}:c(l)?{name:`toolbar-start`',
    )
    script += files("app").joinpath("records_toolbar.js").read_text(encoding="utf-8")
    return Response(script, media_type="text/javascript", headers={"Cache-Control": "no-store"})


@panel.app.get("/assets/openadmin-form-BltiSblI.js", response_model=None)
async def admin_form_client() -> Response:
    # The pinned 0.7.24 client lists hidden actions and forms in its page toolbar.
    asset = files("openadmin").joinpath("__client__", "assets", "openadmin-form-BltiSblI.js")
    script = asset.read_text(encoding="utf-8")
    for kind in ("action", "form"):
        predicate = f"e=>e.type===`{kind}`"
        script = script.replace(f".filter({predicate})", f".filter({predicate}&&!e.is_hidden)")
    return Response(script, media_type="text/javascript", headers={"Cache-Control": "no-store"})


@panel.app.get("/recordings/{user_id}/{call_id}", response_model=None)
async def play_recording(user_id: int, call_id: UUID) -> Response:
    if storage.s3 is not None:
        try:
            audio = await asyncio.to_thread(storage.read_recording, user_id, call_id)
            return Response(audio, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})
        except (BotoCoreError, ClientError):
            pass
    path = settings.call_recordings_dir / str(user_id) / f"{call_id}.wav"
    if not path.is_file():
        raise HTTPException(404, "录音不存在")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})


@panel.app.middleware("http")
async def require_admin(request: Request, call_next: RequestResponseEndpoint) -> Response:
    # Guard the entire mount, including generated widget endpoints.
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    try:
        credentials = base64.b64decode(token, validate=True)
    except (ValueError, binascii.Error):
        credentials = b""
    if settings.admin_password and scheme.lower() == "basic":
        expected = (
            f"{settings.admin_username}:{settings.admin_password.get_secret_value()}".encode()
        )
        if secrets.compare_digest(credentials, expected):
            return await call_next(request)
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Pet Care Admin"'})
