"""PostgreSQL async repository for study sessions, messages, submissions, and regeneration."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.errors import rethrow_as_persistence_error
from app.models.study_workspace import StudentSubmission, StudyMessage, StudySession
from app.modules.corpus.text_normalizer import escape_sql_like, normalize_nfc


class SessionRepository:
    """Strictly user-scoped repository for StudySession, StudyMessage, and StudentSubmission."""

    def __init__(self, session: AsyncSession) -> None:
        self._db = session

    async def create_session(
        self,
        *,
        user_id: UUID,
        title: str | None,
        study_mode: str,
    ) -> StudySession:
        now = datetime.now(UTC)
        has_custom_title = bool(title and title.strip())
        obj = StudySession(
            user_id=user_id,
            title=normalize_nfc(title) if has_custom_title and title else "Phiên học tập mới",
            is_title_locked=has_custom_title,
            study_mode=study_mode,
            is_pinned=False,
            structured_state={},
            created_at=now,
            updated_at=now,
        )
        try:
            self._db.add(obj)
            await self._db.commit()
            await self._db.refresh(obj)
            return obj
        except Exception as exc:
            await self._db.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="create_study_session",
                context={"user_id": str(user_id)},
            )

    async def list_sessions(
        self,
        *,
        user_id: UUID,
        q: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[tuple[StudySession, int]], int]:
        msg_counts = (
            select(
                StudyMessage.session_id,
                func.count(StudyMessage.id).label("msg_count"),
            )
            .group_by(StudyMessage.session_id)
            .subquery()
        )
        conditions = [StudySession.user_id == user_id]
        if q and q.strip():
            escaped = escape_sql_like(normalize_nfc(q.strip()))
            conditions.append(StudySession.title.ilike(f"%{escaped}%", escape="\\"))

        total = int(
            (
                await self._db.execute(select(func.count(StudySession.id)).where(*conditions))
            ).scalar_one()
        )
        stmt = (
            select(StudySession, func.coalesce(msg_counts.c.msg_count, 0))
            .outerjoin(msg_counts, StudySession.id == msg_counts.c.session_id)
            .where(*conditions)
            .order_by(StudySession.is_pinned.desc(), StudySession.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await self._db.execute(stmt)).all()
        return [(row[0], int(row[1])) for row in rows], total

    async def get_owned_session(self, *, session_id: UUID, user_id: UUID) -> StudySession:
        stmt = select(StudySession).where(
            StudySession.id == session_id,
            StudySession.user_id == user_id,
        )
        session_obj = (await self._db.execute(stmt)).scalar_one_or_none()
        if session_obj is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error_code": "SESSION_NOT_FOUND",
                    "message": "Study session was not found.",
                },
            )
        return session_obj

    async def get_owned_session_with_messages(
        self,
        *,
        session_id: UUID,
        user_id: UUID,
    ) -> tuple[StudySession, list[StudyMessage]]:
        session_obj = await self.get_owned_session(session_id=session_id, user_id=user_id)
        msgs_stmt = (
            select(StudyMessage)
            .where(StudyMessage.session_id == session_obj.id)
            .order_by(StudyMessage.turn_index.asc())
        )
        messages = list((await self._db.execute(msgs_stmt)).scalars().all())
        return session_obj, messages

    async def update_session(
        self,
        *,
        session_id: UUID,
        user_id: UUID,
        title: str | None,
        is_pinned: bool | None,
        study_mode: str | None,
    ) -> tuple[StudySession, int]:
        session_obj = await self.get_owned_session(session_id=session_id, user_id=user_id)
        if title is not None:
            session_obj.title = normalize_nfc(title)
            session_obj.is_title_locked = True
        if is_pinned is not None:
            session_obj.is_pinned = is_pinned
        if study_mode is not None:
            session_obj.study_mode = study_mode
        session_obj.updated_at = datetime.now(UTC)

        try:
            await self._db.commit()
            await self._db.refresh(session_obj)
            cnt = int(
                (
                    await self._db.execute(
                        select(func.count(StudyMessage.id)).where(
                            StudyMessage.session_id == session_obj.id
                        )
                    )
                ).scalar_one()
            )
            return session_obj, cnt
        except Exception as exc:
            await self._db.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="update_study_session",
                context={"session_id": str(session_id)},
            )

    async def delete_owned_session(self, *, session_id: UUID, user_id: UUID) -> None:
        session_obj = await self.get_owned_session(session_id=session_id, user_id=user_id)
        try:
            await self._db.delete(session_obj)
            await self._db.commit()
        except Exception as exc:
            await self._db.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="delete_study_session",
                context={"session_id": str(session_id)},
            )

    async def append_turn_pair(
        self,
        *,
        session_obj: StudySession,
        user_turn_index: int,
        user_content: str,
        assistant_content: str,
        reasoning_trace: str | None,
        provenance: dict[str, Any],
        telemetry: dict[str, Any],
        new_structured_state: dict[str, Any],
        study_mode: str,
        suggested_title: str | None = None,
    ) -> tuple[StudyMessage, StudyMessage]:
        now = datetime.now(UTC)
        user_msg = StudyMessage(
            session_id=session_obj.id,
            turn_index=user_turn_index,
            role="user",
            content=user_content,
            reasoning_trace=None,
            provenance={},
            telemetry={},
            created_at=now,
        )
        assistant_msg = StudyMessage(
            session_id=session_obj.id,
            turn_index=user_turn_index + 1,
            role="assistant",
            content=assistant_content,
            reasoning_trace=reasoning_trace,
            provenance=provenance,
            telemetry=telemetry,
            created_at=now,
        )
        session_obj.structured_state = new_structured_state
        session_obj.study_mode = study_mode
        session_obj.updated_at = now
        if not session_obj.is_title_locked and suggested_title:
            session_obj.title = normalize_nfc(suggested_title)[:180]
            session_obj.is_title_locked = True

        sid = session_obj.id
        try:
            self._db.add(user_msg)
            self._db.add(assistant_msg)
            await self._db.commit()
            return user_msg, assistant_msg
        except Exception as exc:
            await self._db.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="append_study_turn_pair",
                context={"session_id": str(sid), "turn_index": user_turn_index},
            )

    async def append_turn_pair_by_session_id(
        self,
        *,
        session_id: UUID,
        user_id: UUID,
        user_turn_index: int,
        user_content: str,
        assistant_content: str,
        reasoning_trace: str | None,
        provenance: dict[str, Any],
        telemetry: dict[str, Any],
        new_structured_state: dict[str, Any],
        study_mode: str,
        suggested_title: str | None = None,
    ) -> str:
        """Load owned session in a fresh short-lived session, persist turn pair, return title."""
        session_obj = await self.get_owned_session(session_id=session_id, user_id=user_id)
        await self.append_turn_pair(
            session_obj=session_obj,
            user_turn_index=user_turn_index,
            user_content=user_content,
            assistant_content=assistant_content,
            reasoning_trace=reasoning_trace,
            provenance=provenance,
            telemetry=telemetry,
            new_structured_state=new_structured_state,
            study_mode=study_mode,
            suggested_title=suggested_title,
        )
        return session_obj.title

    async def prepare_regenerate_at_turn(
        self,
        *,
        session_id: UUID,
        user_id: UUID,
        requested_turn_index: int,
        edited_content: str | None,
    ) -> tuple[StudySession, int, str, list[StudyMessage], dict[str, Any]]:
        """Atomically truncate turns >= anchor_user_turn and restore prior structured_state."""
        session_obj, messages = await self.get_owned_session_with_messages(
            session_id=session_id,
            user_id=user_id,
        )
        by_idx = {m.turn_index: m for m in messages}
        target_msg = by_idx.get(requested_turn_index)
        if target_msg is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error_code": "TURN_NOT_FOUND",
                    "message": f"Message turn_index={requested_turn_index} was not found.",
                },
            )

        if target_msg.role == "user":
            anchor_turn = target_msg.turn_index
            anchor_user_msg = target_msg
        else:
            prior_users = [
                m for m in messages if m.role == "user" and m.turn_index < target_msg.turn_index
            ]
            if not prior_users:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "error_code": "INVALID_REGENERATE_TURN",
                        "message": "Cannot regenerate assistant turn without preceding user turn.",
                    },
                )
            anchor_user_msg = prior_users[-1]
            anchor_turn = anchor_user_msg.turn_index

        effective_prompt = (
            normalize_nfc(edited_content)
            if edited_content is not None and edited_content.strip()
            else anchor_user_msg.content
        )

        kept_messages = [m for m in messages if m.turn_index < anchor_turn]
        restored_state: dict[str, Any] = {}
        for m in reversed(kept_messages):
            if m.role == "assistant" and isinstance(m.provenance, dict):
                snap = m.provenance.get("state_snapshot_after")
                if isinstance(snap, dict):
                    restored_state = snap
                    break

        try:
            await self._db.execute(
                delete(StudyMessage).where(
                    StudyMessage.session_id == session_obj.id,
                    StudyMessage.turn_index >= anchor_turn,
                )
            )
            session_obj.structured_state = restored_state
            session_obj.updated_at = datetime.now(UTC)
            await self._db.commit()
            await self._db.refresh(session_obj)
            return session_obj, anchor_turn, effective_prompt, kept_messages, restored_state
        except Exception as exc:
            await self._db.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="prepare_regenerate_at_turn",
                context={"session_id": str(session_id), "anchor_turn": anchor_turn},
            )

    async def create_submission(
        self,
        *,
        submission_id: UUID | None = None,
        user_id: UUID,
        session_id: UUID | None,
        question_text: str,
        student_draft: str,
        rubric_hint: str | None,
        archetype_code: str,
        total_score: float,
        rubric_breakdown: dict[str, Any],
        citation_audit: dict[str, Any],
        feedback_markdown: str,
        telemetry: dict[str, Any],
    ) -> StudentSubmission:
        obj = StudentSubmission(
            id=submission_id or uuid4(),
            user_id=user_id,
            session_id=session_id,
            question_text=question_text,
            student_draft=student_draft,
            rubric_hint=rubric_hint,
            archetype_code=archetype_code,
            total_score=total_score,
            rubric_breakdown=rubric_breakdown,
            citation_audit=citation_audit,
            feedback_markdown=feedback_markdown,
            telemetry=telemetry,
            created_at=datetime.now(UTC),
        )
        try:
            self._db.add(obj)
            await self._db.commit()
            await self._db.refresh(obj)
            return obj
        except Exception as exc:
            await self._db.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="create_student_submission",
                context={"user_id": str(user_id)},
            )
