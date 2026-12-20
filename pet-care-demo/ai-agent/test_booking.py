import json

import httpx
import pytest

from appointment_flow import AppointmentFlow


async def test_delete_only_the_confirmed_pet():
    deleted = []
    def backend(request):
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": 9, "name": "豆豆"}])
        assert request.method == "DELETE"
        deleted.append(request.url.path)
        return httpx.Response(204)
    async with httpx.AsyncClient(transport=httpx.MockTransport(backend), base_url="http://test") as api:
        flow = AppointmentFlow(api)
        assert "error" in await flow.prepare_pet_deletion(7, turn=1)
        assert (await flow.prepare_pet_deletion(9, turn=1))["confirmation_required"]
        assert "error" in await flow.confirm_pet_deletion(turn=1, utterance="确认删除")
        assert "error" in await flow.confirm_pet_deletion(turn=2, utterance="别删除")
        assert deleted == []
        assert (await flow.confirm_pet_deletion(turn=2, utterance="确认删除。"))["deleted_pet"] == "豆豆"
        assert "error" in await flow.confirm_pet_deletion(turn=2, utterance="确认删除")
        assert deleted == ["/pets/9"]


@pytest.mark.parametrize(("action","phrase"), [("cancel","确认取消"), ("reschedule","确认改期")])
async def test_change_existing_appointment(action, phrase):
    original = "2099-01-01T02:00:00Z"
    revised = "2099-01-02T10:30:00+08:00"
    appointment = {"id": 8, "status": "confirmed", "appointment_time": original}
    writes = []

    def backend(request):
        if request.method == "GET":
            return httpx.Response(200, json=[appointment])
        assert request.method == "PATCH" and request.url.path == "/account/appointments/8"
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={"id": 8})

    async with httpx.AsyncClient(transport=httpx.MockTransport(backend), base_url="http://test") as api:
        flow = AppointmentFlow(api)
        args = {"time": revised} if action == "reschedule" else {}
        result = await flow.prepare_appointment_change(8, action, turn=1, **args)
        assert "联系门店" in result["error"]
        appointment["status"] = "pending"
        assert (await flow.prepare_appointment_change(8, action, turn=2, **args))["confirmation_required"]
        for turn, words in ((2, phrase), (3, "确认预约"), (3, phrase + "，但换到星期三")):
            assert "error" in await flow.confirm_appointment_change(turn=turn, utterance=words)
        assert not writes
        assert "updated_appointment" in await flow.confirm_appointment_change(turn=3, utterance=phrase)
        assert "error" in await flow.confirm_appointment_change(turn=3, utterance=phrase)
        expected = {"action": action, "expected_time": original}
        if action == "reschedule":
            expected["appointment_time"] = revised
        assert writes == [expected]


@pytest.mark.parametrize("timeout", [False, True])
async def test_registered_pet_requires_separate_appointment_confirmation(timeout):
    pet = {"id": 42, "name": "豆豆", "species": "狗"}
    registered = []
    calls = []

    def backend(request):
        assert request.headers["Authorization"] == "Bearer test-token"
        match request.url.path:
            case "/pets":
                if request.method == "POST":
                    registered.append(json.loads(request.content))
                    return httpx.Response(201, json=pet)
                return httpx.Response(200, json=[pet] if registered else [])
            case "/services/3":
                return httpx.Response(
                    200,
                    json={
                        "id": 3,
                        "name": "毛发护理",
                        "price": "128.50",
                        "duration_minutes": 45,
                    },
                )
            case "/account/appointments":
                return httpx.Response(200, json=[])
            case "/availability":
                assert request.url.params["pet_id"] == "42"
                return httpx.Response(
                    200,
                    json={
                        "windows": [
                            {
                                "start": "2030-01-02T09:00:00+08:00",
                                "end": "2030-01-02T18:00:00+08:00",
                            }
                        ]
                    },
                )
            case "/appointments":
                calls.append(json.loads(request.content))
                if timeout:
                    raise httpx.ReadTimeout("lost response")
                return httpx.Response(201, json={"id": 17, "status": "pending"})
            case _:
                raise AssertionError(request.url.path)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(backend),
        base_url="http://test",
        headers={"Authorization": "Bearer test-token"},
    ) as api:
        flow = AppointmentFlow(api)
        assert "error" in await flow.register_pet("豆豆", "狗", utterance="豆豆是狗")
        assert not registered
        assert (await flow.register_pet("豆豆", "狗", utterance="确认登记"))[
            "pet"
        ] == pet
        draft = await flow.prepare_appointment(
            42, 3, "2030-01-02T17:30:00+08:00", turn=2
        )
        assert draft["error"] == "slot_unavailable"
        time = "2030-01-02T10:00:00+08:00"
        draft = await flow.prepare_appointment(42, 3, time, turn=3)
        assert draft["pet_name"] == "豆豆"
        for turn, words in [
            (3, "确认预约"),
            (4, "确认登记"),
            (4, "确认预约，但改到四点"),
            (5, "确认预约"),
        ]:
            assert (await flow.book_appointment(turn=turn, utterance=words))[
                "error"
            ] == "explicit_confirmation_required"
        assert not [request for request in calls if request.method == "PATCH"]
        result = await flow.book_appointment(turn=4, utterance="好的，确认预约。")
        assert result == await flow.book_appointment(turn=4, utterance="确认预约")
    assert result == (
        {"error": "submission_unknown_do_not_retry"}
        if timeout
        else {"id": 17, "status": "pending"}
    )
    assert calls == [{"pet_id": 42, "service_id": 3, "appointment_time": time}]


async def test_repeat_service_booking_requires_confirmation_then_resumes_normal_flow():
    pet = {"id": 42, "name": "小黑", "species": "狗"}
    appointment = {
        "pet_id": 42, "status": "pending", "service": {"id": 3},
    }

    def backend(request):
        if request.url.path == "/pets":
            return httpx.Response(200, json=[pet])
        if request.url.path == "/services/3":
            return httpx.Response(200, json={
                "id": 3, "name": "洗护", "price": "100.00", "duration_minutes": 30,
            })
        if request.url.path == "/account/appointments":
            return httpx.Response(200, json=[appointment])
        if request.url.path == "/availability":
            assert request.url.params["pet_id"] == "42"
            return httpx.Response(200, json={"windows": [{
                "start": "2030-01-02T09:00:00+08:00",
                "end": "2030-01-02T18:00:00+08:00",
            }]})
        raise AssertionError(request.url.path)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(backend), base_url="http://test"
    ) as api:
        flow = AppointmentFlow(api)
        reminder = await flow.prepare_appointment(
            42, 3, "2030-01-02T10:00:00+08:00", turn=1,
        )
        assert reminder["repeat_confirmation_required"] is True
        rejected = await flow.confirm_repeat_booking(turn=2, utterance="我想问一下")
        assert rejected["error"] == "repeat_booking_confirmation_required"
        assert (await flow.confirm_repeat_booking(
            turn=3, utterance="继续预约。",
        ))["confirmation_required"] is True
        reminder = await flow.prepare_appointment(
            42, 3, "2030-01-02T10:00:00+08:00", turn=5,
        )
        assert reminder["repeat_confirmation_required"] is True
        assert (await flow.confirm_repeat_booking(
            turn=8, utterance="确认继续。",
        ))["confirmation_required"] is True
        assert (await flow.confirm_repeat_booking(
            turn=9, utterance="确认继续。",
        ))["error"] == "repeat_booking_confirmation_required"
        requested = "2030-01-02T10:00:00+08:00"
        assert (await flow.prepare_appointment(42, 3, requested, turn=10))["repeat_confirmation_required"]
        changed = "2030-01-02T11:00:00+08:00"
        assert (await flow.prepare_appointment(
            42, 3, changed, turn=11, utterance="继续预约。",
        ))["repeat_confirmation_required"]
        review = await flow.prepare_appointment(42, 3, changed, turn=12, utterance="继续预约。")
        assert review["confirmation_required"] and review["appointment_time"] == changed


async def test_conflicting_pet_booking_returns_existing_service_and_duration():
    pet = {"id": 42, "name": "豆豆", "species": "狗"}
    appointment = {
        "id": 17,
        "pet_id": 42,
        "pet_name": "豆豆",
        "appointment_time": "2030-01-02T17:00:00+08:00",
        "status": "pending",
        "service": {"id": 8, "name": "基础洗护", "duration_minutes": 60},
    }

    def backend(request):
        if request.url.path == "/pets":
            return httpx.Response(200, json=[pet])
        if request.url.path == "/services/9":
            return httpx.Response(200, json={
                "id": 9, "name": "耳部清洁护理", "price": "50.00", "duration_minutes": 20,
            })
        if request.url.path == "/account/appointments":
            return httpx.Response(200, json=[appointment])
        if request.url.path == "/availability":
            return httpx.Response(200, json={"windows": []})
        raise AssertionError(request.url.path)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(backend), base_url="http://test"
    ) as api:
        flow = AppointmentFlow(api)
        result = await flow.prepare_appointment(
            42, 9, "2030-01-02T17:30:00+08:00", turn=1,
        )

    assert result["error"] == "slot_unavailable"
    assert result["pet_name"] == "豆豆"
    assert result["conflicting_appointments"] == [{
        "service_name": "基础洗护", "duration_minutes": 60,
    }]


async def test_pet_update_requires_confirmation_and_preserves_owner_scope():
    pet = {"id": 42, "name": "小黑", "species": "狗", "breed": None, "age_years": "2.0"}
    calls = []

    def backend(request):
        calls.append(request)
        if request.method == "GET" and request.url.path == "/pets":
            return httpx.Response(200, json=[pet])
        if request.method == "PATCH" and request.url.path == "/pets/42":
            return httpx.Response(200, json={**pet, **json.loads(request.content)})
        return httpx.Response(404)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(backend),
        base_url="http://test",
        headers={"Authorization": "Bearer test-token"},
    ) as api:
        flow = AppointmentFlow(api)
        prepared = await flow.update_pet(
            42, species="猫", age_years=1, turn=5, utterance="小黑是一只猫",
            changed_fields=["species", "age_years"],
        )
        assert prepared["confirmation_required"]
        assert not [request for request in calls if request.method == "PATCH"]
        rejected = await flow.update_pet(
            42, species="猫", age_years=1, turn=6, utterance="改成两岁",
            changed_fields=["species", "age_years"],
        )
        assert rejected["error"] == "explicit_pet_update_confirmation_required"
        assert not [request for request in calls if request.method == "PATCH"]

        await flow.update_pet(
            42, species="猫", age_years=1, turn=7, utterance="",
            changed_fields=["species", "age_years"],
        )
        updated = await flow.update_pet(
            42, turn=8, utterance="确认修改。",
        )
    assert updated["pet"]["species"] == "猫" and updated["pet"]["age_years"] == 1
    patch_calls = [request for request in calls if request.method == "PATCH"]
    assert len(patch_calls) == 1
    assert patch_calls[0].headers["Authorization"] == "Bearer test-token"
    assert json.loads(patch_calls[0].content) == {
        "species": "猫", "age_years": 1
    }
