from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth import COOKIE, SESSION_SECONDS, Identity, issue_token, passwords
from app.database import get_session
from app.models import Pet, User
from app.schemas import Login, PetCreate, PetRead, PetUpdate, Profile, Register, UserRead

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]


def sign_in(response: Response, request: Request, user_id: int) -> None:
    response.set_cookie(
        COOKIE,
        issue_token(user_id, "session", SESSION_SECONDS),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )


@router.post("/auth/register", response_model=UserRead, status_code=201)
async def register(payload: Register, session: Session) -> User:
    password_hash = await run_in_threadpool(passwords.hash, payload.password.get_secret_value())
    user = User(
        name=payload.real_name,
        username=payload.username,
        phone=payload.phone,
        gender=payload.gender,
        password_hash=password_hash,
    )
    try:
        async with session.begin():
            session.add(user)
            await session.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "Username already registered") from exc
    return user


@router.post("/auth/login", response_model=UserRead)
async def login(payload: Login, response: Response, request: Request, session: Session) -> User:
    account = payload.username
    identity = User.email == account.lower() if "@" in account else User.username == account
    user = await session.scalar(select(User).where(identity))
    valid, _ = await run_in_threadpool(
        passwords.verify_and_update,
        payload.password.get_secret_value(),
        user.password_hash if user else None,
    )
    if user is None or not valid:
        raise HTTPException(401, "Invalid username or password")
    sign_in(response, request, user.id)
    return user


@router.post("/auth/logout", status_code=204)
async def logout() -> Response:
    response = Response(status_code=204)
    response.delete_cookie(COOKIE)
    return response


@router.get("/auth/me", response_model=UserRead)
async def me(identity: Identity, session: Session) -> User:
    user = await session.get(User, identity[0])
    if user is None:
        raise HTTPException(401, "Please sign in")
    return user


async def profile_owner(identity: Identity, session: Session) -> User:
    if identity[1] != "session":
        raise HTTPException(403, "Browser session required")
    return await me(identity, session)


Owner = Annotated[User, Depends(profile_owner)]


@router.get("/account/profile")
async def read_profile(owner: Owner) -> Profile:
    return Profile.model_validate(
        {
            "username": owner.username,
            "real_name": owner.name,
            "phone": owner.phone,
            "gender": owner.gender,
        }
    )


@router.put("/account/profile")
async def update_profile(payload: Profile, owner: Owner, session: Session) -> Profile:
    owner.username = payload.username
    owner.name = payload.real_name
    owner.phone = payload.phone
    owner.gender = payload.gender
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "Username already registered") from exc
    return payload


@router.post("/auth/voice-token")
async def voice_token(identity: Identity, response: Response) -> dict[str, str]:
    user_id, scope = identity
    if scope != "session":
        raise HTTPException(403, "Browser session required")
    response.headers["Cache-Control"] = "no-store"
    return {"token": issue_token(user_id, "voice", 30 * 60)}


@router.get("/pets", response_model=list[PetRead])
async def list_pets(identity: Identity, session: Session) -> list[Pet]:
    pets = await session.scalars(select(Pet).where(Pet.user_id == identity[0], Pet.deleted.is_(False)).order_by(Pet.id))
    return list(pets)


@router.post("/pets", response_model=PetRead, status_code=201)
async def register_pet(payload: PetCreate, identity: Identity, session: Session) -> Pet:
    async with session.begin():
        owner = await session.get(User, identity[0], with_for_update=True)
        if owner is None:
            raise HTTPException(401, "Please sign in")
        # A retry returns the original record when the registration details match.
        pets = await session.scalars(
            select(Pet).where(
                Pet.user_id == owner.id,
                Pet.deleted.is_(False),
                Pet.name == payload.name,
                Pet.species == payload.species,
                Pet.breed == payload.breed,
                Pet.age_years == payload.age_years,
            )
        )
        existing = pets.first()
        if existing is not None:
            return existing
        pet = Pet(user_id=owner.id, **payload.model_dump())
        session.add(pet)
        await session.flush()
    return pet


@router.patch("/pets/{pet_id}", response_model=PetRead)
async def update_pet(pet_id: int, payload: PetUpdate, identity: Identity, session: Session) -> Pet:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "At least one pet field must be provided")
    async with session.begin():
        pet = await session.scalar(
            select(Pet).where(Pet.id == pet_id, Pet.user_id == identity[0], Pet.deleted.is_(False)).with_for_update()
        )
        if pet is None:
            raise HTTPException(404, "Pet not found")
        for field, value in changes.items():
            setattr(pet, field, value)
        await session.flush()
    return pet


@router.delete("/pets/{pet_id}", status_code=204)
async def delete_pet(pet_id: int, identity: Identity, session: Session) -> Response:
    async with session.begin():
        pet = await session.scalar(
            select(Pet).where(Pet.id == pet_id, Pet.user_id == identity[0]).with_for_update()
        )
        if pet is None:
            raise HTTPException(404, "找不到该宠物登记。")
        pet.deleted = True
    return Response(status_code=204)
