import uuid
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.enums import PaymentProvider, PaymentStatus, PaymentCurrency
from app.models.payment_transaction import PaymentTransaction
from app.models.promo_code import PromoCode, PromoCodeRedemption
from app.models.user import User
from app.schemas.promo_code_schema import (
    PromoCodeCreate,
    PromoCodeUpdate,
    PromoCodeRedeemResponse,
)


async def _get_promo_or_404(db: AsyncSession, promo_id: uuid.UUID) -> PromoCode:
    promo = await db.get(PromoCode, promo_id)
    if not promo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Promo code not found")
    return promo


async def _ensure_code_available(db: AsyncSession, code: str, exclude_id: Optional[uuid.UUID] = None) -> None:
    stmt = select(PromoCode.id).where(PromoCode.code == code)
    if exclude_id:
        stmt = stmt.where(PromoCode.id != exclude_id)
    if (await db.execute(stmt)).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A promo code with this name already exists")


async def list_promo_codes(db: AsyncSession) -> List[PromoCode]:
    result = await db.execute(select(PromoCode).order_by(PromoCode.created_at.desc()))
    return list(result.scalars().all())


async def create_promo_code(db: AsyncSession, data: PromoCodeCreate) -> PromoCode:
    await _ensure_code_available(db, data.code)
    promo = PromoCode(
        code=data.code,
        credits=data.credits,
        max_redemptions=data.max_redemptions,
        is_active=data.is_active,
    )
    db.add(promo)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A promo code with this name already exists")
    await db.refresh(promo)
    return promo


async def update_promo_code(db: AsyncSession, promo_id: uuid.UUID, data: PromoCodeUpdate) -> PromoCode:
    promo = await _get_promo_or_404(db, promo_id)
    changes = data.model_dump(exclude_unset=True)

    if "code" in changes and changes["code"] is not None:
        await _ensure_code_available(db, changes["code"], exclude_id=promo.id)
        promo.code = changes["code"]
    if changes.get("credits") is not None:
        promo.credits = changes["credits"]
    if changes.get("max_redemptions") is not None:
        if changes["max_redemptions"] < promo.redemption_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Max users cannot be lower than current redemptions ({promo.redemption_count})",
            )
        promo.max_redemptions = changes["max_redemptions"]
    if changes.get("is_active") is not None:
        promo.is_active = changes["is_active"]

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A promo code with this name already exists")
    await db.refresh(promo)
    return promo


async def delete_promo_code(db: AsyncSession, promo_id: uuid.UUID) -> None:
    promo = await _get_promo_or_404(db, promo_id)
    await db.delete(promo)
    await db.commit()


async def redeem_promo_code(db: AsyncSession, user: User, code: str) -> PromoCodeRedeemResponse:
    """
    Atomically redeems a promo code for a user. The promo row is locked (FOR UPDATE)
    so the max-users cap can never be exceeded under concurrency, and a unique
    constraint guarantees one redemption per user per code.
    """
    invalid = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid or inactive promo code")

    result = await db.execute(select(PromoCode).where(PromoCode.code == code).with_for_update())
    promo = result.scalars().first()
    if not promo or not promo.is_active:
        await db.rollback()
        raise invalid

    already = await db.execute(
        select(PromoCodeRedemption.id).where(
            PromoCodeRedemption.promo_code_id == promo.id,
            PromoCodeRedemption.user_id == user.id,
        )
    )
    if already.first():
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have already used this promo code")

    if promo.redemption_count >= promo.max_redemptions:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=f"This promo code has already been acquired by all {promo.max_redemptions} users",
        )

    tx_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    db.add(PromoCodeRedemption(promo_code_id=promo.id, user_id=user.id, credits=promo.credits))
    db.add(PaymentTransaction(
        id=tx_id,
        user_id=user.id,
        user_email=user.email,
        plan_name=f"Promo code {promo.code}",
        external_id=f"promo_{tx_id.hex}",
        provider=PaymentProvider.PROMO_CODE.value,
        amount=0.0,
        currency=PaymentCurrency.USD.value,
        status=PaymentStatus.SUCCESS.value,
        credits=promo.credits,
        invoice=promo.code,
        settled_at=now,
        audit_trail=[{"event": "promo_code_redeemed", "code": promo.code, "at": now.isoformat()}],
    ))
    promo.redemption_count += 1

    credit_result = await db.execute(
        update(User).where(User.id == user.id).values(credits=User.credits + promo.credits).returning(User.credits)
    )
    new_balance = int(credit_result.scalar_one())

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have already used this promo code")

    return PromoCodeRedeemResponse(
        code=promo.code,
        credits_awarded=promo.credits,
        new_balance=new_balance,
        transaction_id=tx_id,
    )
