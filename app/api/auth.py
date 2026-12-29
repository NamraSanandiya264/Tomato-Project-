"""Authentication routes: POST /api/auth/register, POST /api/auth/login, GET /api/auth/me."""

from uuid import uuid4

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import ConflictError, UnauthorizedError
from app.core.security import (
    UserRole,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.tables import Restaurant, Rider, User
from app.schemas.contracts import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    UserProfile,
)

router = APIRouter()

DEFAULT_LAT = 23.0225
DEFAULT_LNG = 72.5714


def _build_prefix(role: str) -> str:
    if role == UserRole.RIDER.value:
        return "rid"
    if role == UserRole.RESTAURANT.value:
        return "rest"
    return "cust"


async def _serialize_user_profile(db: AsyncSession, user: User) -> UserProfile:
    capacity: int | None = None
    active_order_count: int | None = None
    lat: float | None = None
    lng: float | None = None

    if user.role == UserRole.RIDER.value:
        rider = await db.get(Rider, user.id)
        if rider is not None:
            capacity = rider.capacity
            active_order_count = rider.active_order_count
    elif user.role == UserRole.RESTAURANT.value:
        rest = await db.get(Restaurant, user.id)
        if rest is not None:
            lat = rest.lat
            lng = rest.lng

    return UserProfile(
        id=user.id,
        name=user.name,
        email=user.email,
        role=user.role,
        capacity=capacity,
        active_order_count=active_order_count,
        lat=lat,
        lng=lng,
    )


@router.post(
    "/auth/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a customer, rider, or restaurant account",
)
async def register_user(
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Create a new user account (+ role profile) and return a signed JWT."""
    normalized_email = payload.email.strip().lower()
    existing = (
        await db.execute(
            select(User.id).where(func.lower(User.email) == normalized_email)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(
            "An account with this email already exists.",
            code="CONFLICT",
            details={"email": normalized_email},
        )

    user_id = f"{_build_prefix(payload.role)}_{uuid4().hex[:12]}"
    user = User(
        id=user_id,
        role=payload.role,
        name=payload.name.strip(),
        email=normalized_email,
        password_hash=hash_password(payload.password),
    )

    try:
        db.add(user)
        await db.flush()
        if payload.role == UserRole.RIDER.value:
            db.add(
                Rider(
                    id=user_id,
                    capacity=payload.capacity,
                    active_order_count=0,
                )
            )
        elif payload.role == UserRole.RESTAURANT.value:
            db.add(
                Restaurant(
                    id=user_id,
                    name=payload.name.strip(),
                    lat=payload.lat if payload.lat is not None else DEFAULT_LAT,
                    lng=payload.lng if payload.lng is not None else DEFAULT_LNG,
                )
            )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError(
            "An account with this email already exists.",
            code="CONFLICT",
            details={"email": normalized_email},
        ) from exc
    except Exception:
        await db.rollback()
        raise

    token = create_access_token(user_id=user.id, role=user.role, settings=settings)
    profile = await _serialize_user_profile(db, user)
    return AuthResponse(token=token, user=profile)


@router.post(
    "/auth/login",
    response_model=AuthResponse,
    status_code=status.HTTP_200_OK,
    summary="Sign in with email and password",
)
async def login_user(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Authenticate an existing account and return a signed JWT."""
    normalized_email = payload.email.strip().lower()
    user = (
        await db.execute(
            select(User).where(func.lower(User.email) == normalized_email)
        )
    ).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise UnauthorizedError(
            "Invalid email or password.",
            code="UNAUTHORIZED",
        )

    token = create_access_token(user_id=user.id, role=user.role, settings=settings)
    profile = await _serialize_user_profile(db, user)
    return AuthResponse(token=token, user=profile)


@router.get(
    "/auth/me",
    response_model=UserProfile,
    status_code=status.HTTP_200_OK,
    summary="Return the currently authenticated user profile",
)
async def get_me(
    current_user: dict[str, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    """Return profile details for the JWT bearer user."""
    user = await db.get(User, current_user["id"])
    if user is None:
        raise UnauthorizedError("User account not found.", code="UNAUTHORIZED")
    return await _serialize_user_profile(db, user)
