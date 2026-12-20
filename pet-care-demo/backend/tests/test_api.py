import os
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.auth import COOKIE, issue_token, passwords
from app.database import get_session
from app.main import app
from app.models import Appointment, AppointmentStatus, Pet, Service, User, WorkingHours
from app.schedule import LOCAL, utc_naive


def appointment_start(hour: int = 10, minute: int = 30) -> datetime:
    return (datetime.now(LOCAL) + timedelta(days=7)).replace(
        hour=hour,
        minute=minute,
        second=0,
        microsecond=123456,
    )


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a MySQL database migrated to head")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                async with AsyncSession(
                    connection, join_transaction_mode="create_savepoint", expire_on_commit=False
                ) as db_session:
                    yield db_session
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def client(session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def request_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(
            session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as db_session:
            yield db_session

    app.dependency_overrides[get_session] = request_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            yield http
    finally:
        del app.dependency_overrides[get_session]


@pytest.mark.asyncio
async def test_booking(client: AsyncClient, session: AsyncSession) -> None:
    pet = Pet(name="Momo", owner=User(name="Lin", gender="女"))
    service = Service(name="Coat care", price=Decimal("128.50"), duration_minutes=45)
    session.add_all([pet, service])
    await session.commit()

    expected = {"id": service.id, "name": "Coat care", "price": "128.50", "duration_minutes": 45}
    assert expected in (await client.get("/services")).json()
    assert (await client.get(f"/services/{service.id}")).json() == expected
    start = appointment_start()
    payload = {
        "pet_id": pet.id,
        "service_id": service.id,
        "appointment_time": start.isoformat(),
    }
    assert (await client.post("/appointments", json=payload)).status_code == 401
    client.cookies.set(COOKIE, issue_token(pet.user_id, "session", 60))
    outside = dict(payload, appointment_time=appointment_start(17, 30).isoformat())
    assert (await client.post("/appointments", json=outside)).status_code == 409
    response = await client.post("/appointments", json=payload)
    assert response.status_code == 201
    assert (await client.post("/appointments", json=payload)).status_code == 409
    body = response.json()
    assert body["status"] == "pending"
    assert utc_naive(datetime.fromisoformat(body["appointment_time"])) == utc_naive(start)
    row = await session.get(Appointment, body["id"])
    assert row is not None
    assert row.appointment_time == utc_naive(start)
    detail = (await client.get("/account/appointments")).json()
    assert detail == [{**body, "pet_name": "Momo", "service": expected}]
    other = User(name="Other", gender="女")
    other_pet = Pet(name="Momo", owner=other)
    session.add(other_pet)
    await session.commit()
    client.cookies.set(COOKIE, issue_token(other.id, "session", 60))
    assert (await client.get("/account/appointments")).json() == []
    other_payload = {**payload, "pet_id": other_pet.id}
    assert (await client.post("/appointments", json=other_payload)).status_code == 201
    client.cookies.set(COOKIE, issue_token(pet.user_id, "session", 60))
    overlap = dict(payload, appointment_time=(start + timedelta(minutes=10)).isoformat())
    assert (await client.post("/appointments", json=overlap)).status_code == 409
    consecutive = dict(payload, appointment_time=(start + timedelta(minutes=45)).isoformat())
    assert (await client.post("/appointments", json=consecutive)).status_code == 201


@pytest.mark.asyncio
async def test_change_appointment(client: AsyncClient, session: AsyncSession) -> None:
    from datetime import time

    start = appointment_start() + timedelta(days=3650)
    await session.merge(WorkingHours(weekday=start.weekday(), opens_at=time(8), closes_at=time(18)))
    pet = Pet(name="豆豆", owner=User(name="Lin", gender="女"))
    other = User(name="Other", gender="男")
    service = Service(name="护理", price=Decimal("100"), duration_minutes=45)
    session.add_all([pet, other, service])
    await session.flush()
    def booking(when: datetime) -> Appointment:
        return Appointment(pet_id=pet.id, service_id=service.id, appointment_time=utc_naive(when))
    original = booking(start)
    busy = booking(start + timedelta(hours=1))
    session.add_all([original, busy])
    await session.commit()
    url = f"/account/appointments/{original.id}"
    cancel = {"action": "cancel", "expected_time": start.isoformat()}
    move = {**cancel, "action": "reschedule", "appointment_time": start.isoformat()}
    assert (await client.patch(url, json=cancel)).status_code == 401
    client.cookies.set(COOKIE, issue_token(other.id, "session", 60))
    assert (await client.patch(url, json=move)).status_code == 404
    client.cookies.set(COOKIE, issue_token(pet.user_id, "session", 60))
    for when in [start + timedelta(minutes=30), start.replace(hour=17, minute=50)]:
        assert (await client.patch(url, json={**move, "appointment_time": when.isoformat()})).status_code == 409
    revised = start + timedelta(minutes=10)
    move["appointment_time"] = revised.isoformat()
    response = await client.patch(url, json=move)
    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["appointment_time"]) == revised
    assert (await client.patch(url, json=cancel)).status_code == 409
    cancel["expected_time"] = revised.isoformat()
    auth = {"Authorization": "Bearer " + issue_token(pet.user_id, "voice", 60)}
    assert (await client.patch(url, json=cancel, headers=auth)).json()["status"] == "cancelled"
    assert (await client.patch(url, json=move)).status_code == 409
    assert (await client.post("/appointments", json={
        "pet_id": pet.id, "service_id": service.id, "appointment_time": revised.isoformat(),
    })).status_code == 201
    busy.status = AppointmentStatus.confirmed
    await session.commit()
    for body in (cancel, move):
        response = await client.patch(f"/account/appointments/{busy.id}", json=body)
        assert response.status_code == 409 and "联系门店" in response.json()["detail"]


@pytest.mark.asyncio
async def test_delete_registered_pet(client: AsyncClient, session: AsyncSession) -> None:
    pet = Pet(name="豆豆", species="猫", owner=User(name="Lin", gender="女"))
    outsider = User(name="Other", gender="男")
    service = Service(name="护理", price=Decimal("100"), duration_minutes=45)
    session.add_all([pet, outsider, service])
    await session.flush()
    start = appointment_start()
    booking = Appointment(pet_id=pet.id, service_id=service.id, appointment_time=utc_naive(start))
    session.add(booking)
    await session.commit()
    path = f"/pets/{pet.id}"
    assert (await client.delete(path)).status_code == 401
    client.cookies.set(COOKIE, issue_token(outsider.id, "session", 60))
    assert (await client.delete(path)).status_code == 404
    auth = {"Authorization": "Bearer " + issue_token(pet.user_id, "voice", 60)}
    assert (await client.delete(path, headers=auth)).status_code == 204
    client.cookies.set(COOKIE, issue_token(pet.user_id, "session", 60))
    assert (await client.delete(path)).status_code == 204
    assert (await client.get("/pets")).json() == []
    assert (await client.patch(path, json={"name":"新名字"})).status_code == 404
    assert (await client.post("/appointments", json={
        "pet_id": pet.id, "service_id": service.id, "appointment_time": start.isoformat(),
    })).status_code == 404
    history = (await client.get("/account/appointments")).json()
    assert history[0]["id"] == booking.id and history[0]["pet_name"] == "豆豆"
    fresh = await client.post("/pets", json={"name":"豆豆", "species":"猫"})
    assert fresh.status_code == 201 and fresh.json()["id"] != pet.id


@pytest.mark.asyncio
async def test_missing_references(client: AsyncClient, session: AsyncSession) -> None:
    pet = Pet(name="Momo", owner=User(name="Lin", gender="女"))
    session.add(pet)
    await session.commit()
    client.cookies.set(COOKIE, issue_token(pet.user_id, "session", 60))
    payload = {
        "pet_id": pet.id,
        "service_id": 2147483647,
        "appointment_time": appointment_start().isoformat(),
    }
    assert (await client.post("/appointments", json=payload)).status_code == 404
    payload["pet_id"] = 2147483647
    assert (await client.post("/appointments", json=payload)).status_code == 404
    assert (await client.get("/services/2147483647")).status_code == 404


@pytest.mark.asyncio
async def test_requires_timezone(client: AsyncClient) -> None:
    client.cookies.set(COOKIE, issue_token(1, "session", 60))
    payload = {"pet_id": 1, "service_id": 1, "appointment_time": "2027-01-03T10:30:00"}
    assert (await client.post("/appointments", json=payload)).status_code == 422


@pytest.mark.asyncio
async def test_account_and_voice_pet_registration(
    client: AsyncClient, session: AsyncSession
) -> None:
    credentials = {"username": "voice-owner", "password": " demo-test-password "}
    outsider = User(
        gender="男",
        name="Other owner",
        email="legacy-owner@example.com",
        password_hash=passwords.hash("legacy-password"),
    )
    other_pet = Pet(name="Private pet", owner=outsider)
    session.add(other_pet)
    await session.commit()
    registration = {
        **credentials,
        "real_name": "Voice owner",
        "phone": "+85223456789",
        "gender": "女",
    }
    mismatch = await client.post(
        "/auth/register",
        json={**registration, "confirm_password": "different-password"},
    )
    assert mismatch.status_code == 422
    assert credentials["password"] not in mismatch.text
    registration["confirm_password"] = credentials["password"]
    for phone in ("", "invalid-number"):
        invalid = await client.post("/auth/register", json={**registration, "phone": phone})
        assert invalid.status_code == 422
    response = await client.post("/auth/register", json=registration)
    assert response.status_code == 201
    assert response.json()["name"] == "Voice owner"
    owner = await session.get(User, response.json()["id"])
    assert owner is not None and owner.phone == registration["phone"]
    assert (await client.get("/auth/me")).status_code == 401
    assert (
        await client.post(
            "/auth/register",
            json={**registration, "username": "VOICE-OWNER"},
        )
    ).status_code == 409
    assert (
        await client.post(
            "/auth/login",
            json={
                "username": outsider.email,
                "password": "legacy-password",
            },
        )
    ).json()["id"] == outsider.id
    assert (await client.post("/auth/logout")).status_code == 204
    assert (await client.get("/pets")).status_code == 401
    assert (await client.post("/auth/login", json=credentials)).status_code == 200
    token = (await client.post("/auth/voice-token")).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    profile = (await client.get("/account/profile")).json()
    assert profile["gender"] == "女"
    changed = {
        **profile,
        "username": "updated-owner",
        "real_name": "Updated owner",
        "phone": "+85212345678",
        "gender": "男",
    }
    assert (await client.put("/account/profile", headers=headers, json=changed)).status_code == 403
    assert (await client.put("/account/profile", json=changed)).status_code == 200
    assert (await client.get("/account/profile")).json() == changed
    assert (await client.post("/auth/voice-token", headers=headers)).status_code == 403
    assert (await client.get("/pets")).json() == []
    assert (await client.post("/pets", json={"name": "Momo", "species": "Dog"})).status_code == 201
    voice_pet = await client.post(
        "/pets",
        headers=headers,
        json={
            "name": "Doudou",
            "species": "Cat",
            "breed": "British shorthair",
            "age_years": 2.5,
        },
    )
    assert voice_pet.status_code == 201
    assert voice_pet.json()["age_years"] == "2.5"
    assert {pet["name"] for pet in (await client.get("/pets")).json()} == {"Momo", "Doudou"}
    voice_list = await client.get("/pets", headers=headers, params={"user_id": outsider.id})
    assert voice_list.status_code == 200
    assert {pet["name"] for pet in voice_list.json()} == {"Momo", "Doudou"}
    updated = await client.patch(
        f"/pets/{voice_pet.json()['id']}",
        headers=headers,
        json={"name": "Doudou", "species": "Dog", "breed": "Poodle", "age_years": 3},
    )
    assert updated.status_code == 200
    assert updated.json()["species"] == "Dog"
    assert (
        await client.patch(
            f"/pets/{other_pet.id}",
            headers=headers,
            json={"name": "Private pet", "species": "Cat"},
        )
    ).status_code == 404
    assert (
        await client.get("/pets", headers={"Authorization": "Bearer invalid"})
    ).status_code == 401
    forbidden = {
        "pet_id": other_pet.id,
        "service_id": 1,
        "appointment_time": appointment_start().isoformat(),
    }
    assert (await client.post("/appointments", headers=headers, json=forbidden)).status_code == 404
