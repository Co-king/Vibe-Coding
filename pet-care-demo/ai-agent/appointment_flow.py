import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

LOCAL = ZoneInfo("Asia/Hong_Kong")
CONFIRMATION = re.compile(
    r"(?:(?:好(?:的)?|嗯|是的)[，,、 ]*)?"
    r"(?:确认(?:预约|提交)?|同意(?:预约|提交)?|可以(?:预约|提交)?|"
    r"就(?:这个时间|这样)(?:吧)?|请(?:帮我)?(?:预约|提交))(?:[。！!，, ]*)"
)
REPEAT_CONFIRMATION = re.compile(
    r"(?:(?:好(?:的)?|嗯|是的)[，,、 ]*)?(?:确认继续预约|继续预约|还要预约|"
    r"仍然预约|确认继续|确认预约|要预约|可以预约|继续|是|确认)[。！!，, ]*"
)
PET_CONFIRMATION = re.compile(
    r"(?:(?:好(?:的)?|嗯)[，,、 ]*)?(?:确认登记|同意登记|可以登记|请(?:帮我)?登记)[。！!，, ]*"
)
PET_UPDATE_CONFIRMATION = re.compile(
    r"(?:(?:好(?:的)?|嗯|是的)[，,、 ]*)?(?:确认修改|确认|同意修改|可以修改|没问题|就这样)[。！!，, ]*"
)


class AppointmentFlow:
    def __init__(self, api: httpx.AsyncClient):
        self.api = api
        self.draft: dict | None = None
        self.confirm_after = 0
        self.pending_pet_update: dict | None = None
        self.pet_update_after = 0
        self.receipt: dict | None = None
        self.pending_change: dict | None = None
        self.pending_pet_deletion: tuple[int, int, str] | None = None
        self.pending_repeat_booking: dict | None = None
        self.repeat_booking_after = 0

    async def prepare_pet_deletion(self, pet_id: int, *, turn: int) -> dict:
        self.pending_pet_deletion = None
        pets = (await self.list_pets())["pets"]
        pet = next((p for p in pets if p["id"] == pet_id), None)
        if pet is None:
            return {"error": "找不到该宠物登记，请重新查询。"}
        self.pending_pet_deletion = (turn, pet_id, pet["name"])
        return {"confirmation_required": True, "pet": pet}

    async def confirm_pet_deletion(self, *, turn: int, utterance: str) -> dict:
        draft = self.pending_pet_deletion
        if draft is None or turn != draft[0] + 1 or not re.fullmatch(
            r"(?:好的?[，,、 ]*)?确认删除(?:宠物登记|登记)?[。！!，, ]*", utterance.strip()
        ):
            return {"error": "请重新核对宠物，并请用户明确说确认删除。"}
        self.pending_pet_deletion = None
        response = await self.api.delete(f"/pets/{draft[1]}")
        if response.status_code == 404:
            return {"error": "找不到该宠物登记，请重新查询。"}
        response.raise_for_status()
        return {"deleted_pet": draft[2]}

    async def list_appointments(self) -> dict:
        response = await self.api.get("/account/appointments")
        response.raise_for_status()
        return {"appointments": response.json()}

    async def prepare_appointment_change(
        self, appointment_id: int, action: str, *, turn: int, time: str | None = None,
    ) -> dict:
        self.pending_change = None
        if action not in ("cancel", "reschedule") or (action == "cancel" and time):
            return {"error": "invalid_arguments"}
        records = (await self.list_appointments())["appointments"]
        item = next((r for r in records if r["id"] == appointment_id), None)
        if item is None:
            return {"error": "找不到该预约。"}
        if item["status"] == "confirmed":
            return {"error": "预约已确认，请联系门店改期或取消。"}
        if item["status"] != "pending":
            return {"error": "这笔预约已结束，无法改期或取消。"}
        body = {"action": action, "expected_time": item["appointment_time"]}
        if action == "reschedule":
            start = datetime.fromisoformat(time or "")
            if start.tzinfo is None or start <= datetime.now(LOCAL):
                return {"error": "请选择带香港时区的未来时间。"}
            body["appointment_time"] = start.astimezone(LOCAL).isoformat()
        self.pending_change = {"id": appointment_id, "turn": turn, "body": body}
        return {"confirmation_required": True, "appointment": item, **body}

    async def confirm_appointment_change(self, *, turn: int, utterance: str) -> dict:
        draft = self.pending_change
        if draft is None or turn != draft["turn"] + 1:
            return {"error": "请先核对要操作的预约。"}
        body = draft["body"]
        phrase = "确认改期" if body["action"] == "reschedule" else "确认取消"
        if not re.fullmatch(rf"(?:好的?[，,、 ]*)?{phrase}(?:预约)?[。！!，, ]*", utterance.strip()):
            return {"error": f"尚未提交，请重新核对后请用户说{phrase}。"}
        self.pending_change = None
        response = await self.api.patch(f"/account/appointments/{draft['id']}", json=body)
        if response.status_code in (404, 409):
            return {"error": response.json()["detail"]}
        response.raise_for_status()
        return {"updated_appointment": response.json()}

    async def list_pets(self) -> dict:
        response = await self.api.get("/pets")
        response.raise_for_status()
        return {"pets": response.json()}

    async def update_pet(
        self, pet_id: int, name=None, species=None, breed=None, age_years=None,
        *, turn: int, utterance: str, changed_fields: list[str] | None = None
    ) -> dict:
        if self.pending_pet_update is None:
            pets = await self.list_pets()
            current = next((pet for pet in pets["pets"] if pet["id"] == pet_id), None)
            if current is None:
                return {"error": "pet_not_found"}
            supplied = {
                "name": name,
                "species": species,
                "breed": breed,
                "age_years": age_years,
            }
            changed = set(changed_fields or ())
            if not changed:
                return {"error": "pet_update_field_required"}
            self.pending_pet_update = {
                "pet_id": pet_id,
                "changes": {key: supplied[key] for key in changed},
            }
            self.pet_update_after = turn
            return {"confirmation_required": True, **current, **self.pending_pet_update["changes"]}
        if (
            self.pending_pet_update["pet_id"] != pet_id
            or self.pet_update_after + 1 != turn
            or not PET_UPDATE_CONFIRMATION.fullmatch(utterance.strip())
        ):
            self.pending_pet_update = None
            return {"error": "explicit_pet_update_confirmation_required"}
        details = self.pending_pet_update
        self.pending_pet_update = None
        response = await self.api.patch(
            f"/pets/{pet_id}",
            json=details["changes"],
        )
        if response.status_code == 404:
            return {"error": "pet_not_found"}
        if response.status_code == 422:
            return {"error": "invalid_pet_details"}
        response.raise_for_status()
        return {"pet": response.json()}

    async def register_pet(
        self, name: str, species: str, breed=None, age_years=None, *, utterance: str
    ) -> dict:
        if not PET_CONFIRMATION.fullmatch(utterance.strip()):
            return {"error": "pet_registration_confirmation_required"}
        self.draft = None
        response = await self.api.post(
            "/pets",
            json={
                "name": name,
                "species": species,
                "breed": breed,
                "age_years": age_years,
            },
        )
        if response.status_code == 422:
            return {"error": "invalid_pet_details"}
        response.raise_for_status()
        return {"pet": response.json()}

    async def check_availability(self, date: str, pet_id: int | None = None) -> dict:
        params = {"date": date}
        if pet_id is not None:
            params["pet_id"] = pet_id
        response = await self.api.get("/availability", params=params)
        if response.status_code == 422:
            return {"error": "invalid_date"}
        response.raise_for_status()
        return response.json()

    async def prepare_appointment(
        self, pet_id: int, service_id: int, time: str, *, turn: int,
        utterance: str = "",
    ) -> dict:
        # A successful receipt belongs to the previous booking. Allow the next
        # appointment in this call to start with a fresh confirmation state.
        if self.receipt is not None and self.receipt.get("id"):
            self.receipt = None
        self.draft = None
        start = datetime.fromisoformat(time)
        if start.tzinfo is None:
            self.pending_repeat_booking = None
            return {"error": "timezone_required"}
        start = start.astimezone(LOCAL)
        requested = {"pet_id": pet_id, "service_id": service_id, "time": start.isoformat()}
        if self.pending_repeat_booking != requested:
            self.pending_repeat_booking = None
        repeat_confirmed = (
            self.pending_repeat_booking == requested and self._accepted_repeat(turn, utterance)
        )
        pets = await self.list_pets()
        pet = next((p for p in pets["pets"] if p["id"] == pet_id), None)
        if pet is None:
            return {"error": "pet_not_found"}
        response = await self.api.get(f"/services/{service_id}")
        if response.status_code == 404:
            return {"error": "service_not_found"}
        response.raise_for_status()
        service = response.json()
        records = (await self.list_appointments())["appointments"]
        repeats = [
            item for item in records
            if item["pet_id"] == pet_id
            and item["service"]["id"] == service_id
            and item["status"] in ("pending", "confirmed")
        ]
        if repeats and not repeat_confirmed:
            if self.pending_repeat_booking is None:
                self.pending_repeat_booking = requested
                self.repeat_booking_after = turn
            return {
                "repeat_confirmation_required": True,
                "pet_name": pet["name"], "service": service,
                "existing_count": len(repeats),
            }
        windows = await self.check_availability(start.date().isoformat(), pet_id)
        end = start + timedelta(minutes=service["duration_minutes"])
        if not any(
            datetime.fromisoformat(w["start"]) <= start
            and end <= datetime.fromisoformat(w["end"])
            for w in windows["windows"]
        ):
            conflicts = []
            for item in records:
                if item["pet_id"] != pet_id or item["status"] == "cancelled":
                    continue
                existing_start = datetime.fromisoformat(item["appointment_time"]).astimezone(LOCAL)
                existing_end = existing_start + timedelta(
                    minutes=item["service"]["duration_minutes"]
                )
                if start < existing_end and existing_start < end:
                    conflicts.append({
                        "service_name": item["service"]["name"],
                        "duration_minutes": item["service"]["duration_minutes"],
                    })
            return {
                **windows,
                "error": "slot_unavailable",
                "pet_name": pet["name"],
                "conflicting_appointments": conflicts,
            }
        self.pending_repeat_booking = None
        self.draft = {
            "pet_id": pet_id,
            "service_id": service_id,
            "appointment_time": start.isoformat(),
        }
        self.confirm_after = turn
        return {
            **self.draft,
            "pet_name": pet["name"],
            "service": service,
            "confirmation_required": True,
        }

    def _accepted_repeat(self, turn: int, utterance: str) -> bool:
        return turn > self.repeat_booking_after and bool(REPEAT_CONFIRMATION.fullmatch(utterance.strip()))

    async def confirm_repeat_booking(self, *, turn: int, utterance: str) -> dict:
        pending = self.pending_repeat_booking
        if pending is None or not self._accepted_repeat(turn, utterance):
            return {"error": "repeat_booking_confirmation_required"}
        return await self.prepare_appointment(**pending, turn=turn, utterance=utterance)

    async def book_appointment(self, *, turn: int, utterance: str) -> dict:
        if self.receipt is not None:
            return self.receipt
        if (
            self.draft is None
            or turn != self.confirm_after + 1
            or not CONFIRMATION.fullmatch(utterance.strip())
        ):
            return {"error": "explicit_confirmation_required"}
        # Retry or parallel tool calls must never repeat an uncertain write.
        self.receipt = {"error": "submission_unknown_do_not_retry"}
        try:
            response = await self.api.post("/appointments", json=self.draft)
            if 400 <= response.status_code < 500:
                self.receipt = None
                self.draft = None
                return {
                    "error": "slot_unavailable"
                    if response.status_code == 409
                    else "appointment_rejected"
                }
            response.raise_for_status()
            body = response.json()
            if (
                response.status_code == 201
                and body.get("id")
                and body.get("status") == "pending"
            ):
                self.receipt = {"id": body["id"], "status": "pending"}
                self.draft = None
        except (httpx.HTTPError, ValueError):
            pass
        return self.receipt
