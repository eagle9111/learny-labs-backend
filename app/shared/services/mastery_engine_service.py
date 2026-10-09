"""
Mastery Engine Service
Implements Bayesian Knowledge Tracing (BKT), Spaced Repetition (FSRS/SM-2),
Concept DAG Prerequisite Traversal, and Relational Student Misconception Tracking.
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Optional
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.concept_mastery import (
    Concept,
    ConceptPrerequisite,
    StudentConceptMastery,
    StudentMisconception,
)
from app.common.enums import MasteryLevel, ConceptReviewStatus

logger = logging.getLogger(__name__)

# Standard Bayesian Knowledge Tracing (BKT) Hyperparameters
DEFAULT_P_TRANSIT = 0.15  # P(T): probability of learning the skill during an exercise
DEFAULT_P_GUESS = 0.20    # P(G): probability of guessing correctly without mastery
DEFAULT_P_SLIP = 0.10     # P(S): probability of slipping (making an error despite mastery)
MASTERY_THRESHOLD = 0.80  # P(L) >= 0.80 implies concept mastery


def update_bkt_probability(
    p_prior: float,
    is_correct: bool,
    p_transit: float = DEFAULT_P_TRANSIT,
    p_guess: float = DEFAULT_P_GUESS,
    p_slip: float = DEFAULT_P_SLIP,
) -> float:
    """
    Computes Bayesian Knowledge Tracing posterior mastery probability P(L_t)
    given observation (correct / incorrect) and state transition P(T).
    """
    p_prior = max(0.01, min(0.99, p_prior))

    if is_correct:
        numerator = p_prior * (1.0 - p_slip)
        denominator = numerator + (1.0 - p_prior) * p_guess
    else:
        numerator = p_prior * p_slip
        denominator = numerator + (1.0 - p_prior) * (1.0 - p_guess)

    # Posterior probability of mastery given current response
    p_posterior = numerator / (denominator + 1e-12)

    # Predict probability of mastery for the NEXT step incorporating learning transition P(T)
    p_next = p_posterior + (1.0 - p_posterior) * p_transit

    return max(0.01, min(0.99, round(p_next, 4)))


def compute_spaced_repetition_schedule(
    stability: float,
    difficulty: float,
    streak: int,
    is_correct: bool,
) -> tuple[float, float, int, datetime]:
    """
    Computes updated stability, difficulty, streak, and next review due date
    based on spaced repetition memory retention curves.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    if is_correct:
        new_streak = streak + 1
        # Stability growth is dampened by higher difficulty
        growth_factor = 1.2 + 0.6 * ((10.0 - difficulty) / 10.0)
        new_stability = max(1.0, stability * growth_factor)
        new_difficulty = max(1.0, min(10.0, difficulty - 0.15))
        interval_days = max(1, round(new_stability))
    else:
        new_streak = 0
        new_stability = max(1.0, stability * 0.4)
        new_difficulty = max(1.0, min(10.0, difficulty + 0.4))
        interval_days = 1

    next_due = now + timedelta(days=interval_days)
    return round(new_stability, 2), round(new_difficulty, 2), new_streak, next_due


class MasteryEngineService:
    """Learner Modeling and Cognitive Mastery Engine."""

    async def get_or_create_concept(
        self,
        db: AsyncSession,
        name: str,
        subject: str = "general",
        description: str | None = None,
        difficulty: float = 0.5,
        difficulty_level: float | None = None,
    ) -> Concept:
        effective_diff = difficulty_level if difficulty_level is not None else difficulty
        slug = name.lower().strip().replace(" ", "_").replace("-", "_")
        stmt = select(Concept).filter(Concept.slug == slug)
        res = await db.execute(stmt)
        concept = res.scalars().first()
        if not concept:
            concept = Concept(
                name=name.strip(),
                slug=slug,
                subject=subject.lower().strip(),
                description=description,
                difficulty_level=effective_diff,
            )
            db.add(concept)
            await db.commit()
            await db.refresh(concept)
        return concept

    async def add_prerequisite(
        self,
        db: AsyncSession,
        concept_id: uuid.UUID,
        prerequisite_id: uuid.UUID,
        weight: float = 1.0,
    ) -> ConceptPrerequisite:
        stmt = select(ConceptPrerequisite).filter(
            and_(
                ConceptPrerequisite.concept_id == concept_id,
                ConceptPrerequisite.prerequisite_id == prerequisite_id,
            )
        )
        res = await db.execute(stmt)
        edge = res.scalars().first()
        if not edge:
            edge = ConceptPrerequisite(
                concept_id=concept_id,
                prerequisite_id=prerequisite_id,
                weight=weight,
            )
            db.add(edge)
            await db.commit()
            await db.refresh(edge)
        return edge

    async def record_attempt(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        concept_id: uuid.UUID,
        is_correct: bool,
    ) -> StudentConceptMastery:
        """
        Updates student BKT mastery probability and calculates spaced repetition review schedule.
        """
        stmt = select(StudentConceptMastery).filter(
            and_(
                StudentConceptMastery.user_id == user_id,
                StudentConceptMastery.concept_id == concept_id,
            )
        )
        res = await db.execute(stmt)
        mastery = res.scalars().first()

        now = datetime.now(timezone.utc).replace(tzinfo=None)

        if not mastery:
            prior_p = 0.10
            init_stab = 1.0
            init_diff = 5.0
            init_streak = 0
            mastery = StudentConceptMastery(
                user_id=user_id,
                concept_id=concept_id,
                p_mastery=prior_p,
                total_attempts=0,
                correct_attempts=0,
                streak=0,
                stability=init_stab,
                difficulty=init_diff,
            )
            db.add(mastery)
        else:
            prior_p = mastery.p_mastery
            init_stab = mastery.stability
            init_diff = mastery.difficulty
            init_streak = mastery.streak

        # 1. Update BKT Probability
        new_p = update_bkt_probability(prior_p, is_correct)
        mastery.p_mastery = new_p
        mastery.total_attempts += 1
        if is_correct:
            mastery.correct_attempts += 1

        # 2. Update Spaced Repetition Schedule
        new_stab, new_diff, new_streak, next_due = compute_spaced_repetition_schedule(
            init_stab, init_diff, init_streak, is_correct
        )
        mastery.stability = new_stab
        mastery.difficulty = new_diff
        mastery.streak = new_streak
        mastery.last_attempt_at = now
        mastery.next_review_due = next_due

        await db.commit()
        await db.refresh(mastery)
        return mastery

    async def check_prerequisites_mastery(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        concept_id: uuid.UUID,
        required_mastery: float = 0.70,
    ) -> dict[str, Any]:
        """
        Traverses prerequisite edges in the Concept DAG and verifies student has acquired
        the required foundation before embarking on the target concept.
        """
        # Load prerequisites for this concept
        stmt = (
            select(ConceptPrerequisite)
            .filter(ConceptPrerequisite.concept_id == concept_id)
            .options(selectinload(ConceptPrerequisite.prerequisite))
        )
        res = await db.execute(stmt)
        edges = res.scalars().all()

        if not edges:
            return {"ready": True, "missing_prerequisites": []}

        missing = []
        for edge in edges:
            prereq = edge.prerequisite
            # Check student's mastery for this prerequisite
            m_stmt = select(StudentConceptMastery).filter(
                and_(
                    StudentConceptMastery.user_id == user_id,
                    StudentConceptMastery.concept_id == prereq.id,
                )
            )
            m_res = await db.execute(m_stmt)
            p_rec = m_res.scalars().first()
            p_val = p_rec.p_mastery if p_rec else 0.0

            if p_val < required_mastery:
                missing.append({
                    "concept_id": str(prereq.id),
                    "name": prereq.name,
                    "current_p_mastery": p_val,
                    "required_p_mastery": required_mastery,
                })

        return {
            "ready": len(missing) == 0,
            "missing_prerequisites": missing,
        }

    async def get_due_spaced_reviews(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        limit: int = 4,
    ) -> list[dict[str, Any]]:
        """
        Retrieves concepts that are overdue for rehearsal (Spaced Repetition review schedule).
        """
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        stmt = (
            select(StudentConceptMastery)
            .filter(
                and_(
                    StudentConceptMastery.user_id == user_id,
                    StudentConceptMastery.next_review_due <= now,
                )
            )
            .options(selectinload(StudentConceptMastery.concept))
            .order_by(StudentConceptMastery.next_review_due.asc())
            .limit(limit)
        )
        res = await db.execute(stmt)
        records = res.scalars().all()

        due_list = []
        for r in records:
            due_list.append({
                "concept_id": str(r.concept_id),
                "concept_name": r.concept.name if r.concept else "Unknown",
                "p_mastery": r.p_mastery,
                "streak": r.streak,
                "next_review_due": r.next_review_due.isoformat() if r.next_review_due else None,
            })
        return due_list

    async def record_misconception(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        misconception_name: str,
        description: str | None = None,
        context_observed: str | None = None,
        session_id: uuid.UUID | None = None,
        concept_id: uuid.UUID | None = None,
    ) -> StudentMisconception:
        """
        Persists a student misconception as a relational record.
        Increments occurrence counter if already logged.
        """
        stmt = select(StudentMisconception).filter(
            and_(
                StudentMisconception.user_id == user_id,
                StudentMisconception.misconception_name == misconception_name.strip(),
                StudentMisconception.is_resolved.is_(False),
            )
        )
        res = await db.execute(stmt)
        misc = res.scalars().first()

        if misc:
            misc.occurrence_count += 1
            if context_observed:
                misc.context_observed = f"{misc.context_observed}\n---\n{context_observed}"[:2000]
        else:
            misc = StudentMisconception(
                user_id=user_id,
                session_id=session_id,
                concept_id=concept_id,
                misconception_name=misconception_name.strip(),
                description=description,
                context_observed=context_observed,
                occurrence_count=1,
                is_resolved=False,
            )
            db.add(misc)

        await db.commit()
        await db.refresh(misc)
        return misc

    async def resolve_misconception(
        self,
        db: AsyncSession,
        misconception_id: uuid.UUID,
    ) -> bool:
        stmt = select(StudentMisconception).filter(StudentMisconception.id == misconception_id)
        res = await db.execute(stmt)
        misc = res.scalars().first()
        if misc:
            misc.is_resolved = True
            misc.resolved_at = datetime.now(timezone.utc).replace(tzinfo=None)
            await db.commit()
            return True
        return False

    async def get_active_misconceptions(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(StudentMisconception)
            .filter(
                and_(
                    StudentMisconception.user_id == user_id,
                    StudentMisconception.is_resolved.is_(False),
                )
            )
            .order_by(StudentMisconception.occurrence_count.desc())
        )
        res = await db.execute(stmt)
        records = res.scalars().all()
        return [
            {
                "id": str(r.id),
                "name": r.misconception_name,
                "description": r.description,
                "context_observed": r.context_observed,
                "occurrence_count": r.occurrence_count,
            }
            for r in records
        ]


# Singleton instance
mastery_engine_service = MasteryEngineService()
