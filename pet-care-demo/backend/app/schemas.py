from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AliasChoices,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.models import AppointmentStatus


class PasswordInput(BaseModel):
    password: SecretStr = Field(min_length=8, max_length=72)

    @field_validator("password")
    @classmethod
    def limit_bcrypt_bytes(cls, password: SecretStr) -> SecretStr:
        value = password.get_secret_value()
        if len(value.encode()) > 72 or "\x00" in value:
            raise ValueError("Invalid password")
        return password


class Login(PasswordInput):
    username: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)
    ] = Field(validation_alias=AliasChoices("username", "email"))


class Profile(BaseModel):
    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[\p{L}\p{N}_-]+$"
        ),
    ]
    real_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9]{7,15}$")]
    gender: Literal["男", "女"]


class Register(PasswordInput, Profile):
    confirm_password: SecretStr = Field(min_length=8, max_length=72)

    @model_validator(mode="after")
    def check_confirmation(self) -> Self:
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        return self


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    gender: Literal["男", "女"]


class PetCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    species: str = Field(min_length=1, max_length=40)
    breed: str | None = Field(default=None, min_length=1, max_length=80)
    age_years: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=1)


class PetUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=100)
    species: str | None = Field(default=None, min_length=1, max_length=40)
    breed: str | None = Field(default=None, min_length=1, max_length=80)
    age_years: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=1)


class PetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    species: str | None
    breed: str | None
    age_years: Decimal | None


class ServiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    price: Decimal
    duration_minutes: int


class AppointmentCreate(BaseModel):
    pet_id: PositiveInt
    service_id: PositiveInt
    appointment_time: AwareDatetime


class RescheduleRequest(BaseModel):
    action: Literal["reschedule"]
    expected_time: AwareDatetime
    appointment_time: AwareDatetime


class CancellationRequest(BaseModel):
    action: Literal["cancel"]
    expected_time: AwareDatetime


class AppointmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    pet_id: int
    service_id: int
    appointment_time: datetime
    status: AppointmentStatus

    @field_validator("appointment_time")
    @classmethod
    def utc_time(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class AppointmentDetail(AppointmentRead):
    pet_name: str
    service: ServiceRead
