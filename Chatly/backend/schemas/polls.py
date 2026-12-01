"""Esquemas Pydantic de encuestas y votaciones (`docs/api-contracts.md` §3.5 y §8.7–8.12)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from Chatly.backend.schemas.chat import Message

POLL_QUESTION_MIN = 5
POLL_QUESTION_MAX = 200
POLL_OPTIONS_MIN = 2
POLL_OPTIONS_MAX = 5
POLL_OPTION_TEXT_MIN = 1
POLL_OPTION_TEXT_MAX = 80


def normalize_poll_question(value: str) -> str:
    """Valida y recorta extremos de la pregunta de una encuesta (Q88: 5–200)."""
    cleaned = value.strip()
    if not POLL_QUESTION_MIN <= len(cleaned) <= POLL_QUESTION_MAX:
        raise ValueError(
            f"La pregunta debe tener entre {POLL_QUESTION_MIN} y {POLL_QUESTION_MAX} caracteres."
        )
    return cleaned


def normalize_poll_options(options: list[str]) -> list[str]:
    """Valida 2–5 opciones de 1–80 caracteres y sin duplicados case-insensitive (Q88)."""
    if not POLL_OPTIONS_MIN <= len(options) <= POLL_OPTIONS_MAX:
        raise ValueError(
            f"La encuesta debe tener entre {POLL_OPTIONS_MIN} y {POLL_OPTIONS_MAX} opciones."
        )
    cleaned_options: list[str] = []
    seen: set[str] = set()
    for raw in options:
        cleaned = raw.strip()
        if not POLL_OPTION_TEXT_MIN <= len(cleaned) <= POLL_OPTION_TEXT_MAX:
            raise ValueError(
                f"Cada opción debe tener entre {POLL_OPTION_TEXT_MIN} y "
                f"{POLL_OPTION_TEXT_MAX} caracteres."
            )
        key = cleaned.casefold()
        if key in seen:
            raise ValueError("No puedes repetir opciones en la misma encuesta.")
        seen.add(key)
        cleaned_options.append(cleaned)
    return cleaned_options


class PollOption(BaseModel):
    """Opción de encuesta con conteo y lista de votantes (§3.5, Q9)."""

    id: UUID
    text: str
    votes: int = 0
    voter_ids: list[UUID] = Field(default_factory=list)


class Poll(BaseModel):
    """DTO completo de una encuesta (§3.5)."""

    id: UUID
    message_id: UUID
    question: str
    status: Literal["open", "closed"]
    created_by: UUID
    created_at: datetime
    closed_at: datetime | None = None
    options: list[PollOption]
    my_option_id: UUID | None = None
    can_edit: bool = False
    can_close: bool = False
    can_delete: bool = False


class _PollPayloadBase(BaseModel):
    """Validadores compartidos entre creación y edición de encuesta (Q88)."""

    question: str
    options: list[str]

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        return normalize_poll_question(value)

    @field_validator("options")
    @classmethod
    def _validate_options(cls, value: list[str]) -> list[str]:
        return normalize_poll_options(value)


class CreatePollRequest(_PollPayloadBase):
    """Cuerpo de `POST /api/conversations/{id}/polls` (§8.7)."""


class UpdatePollRequest(_PollPayloadBase):
    """Cuerpo de `PATCH /api/polls/{id}` (§8.9)."""


class VoteRequest(BaseModel):
    """Cuerpo de `PUT /api/polls/{id}/vote` (§8.12)."""

    option_id: UUID


class CreatePollResponse(BaseModel):
    """Respuesta `201` de creación de encuesta (§8.7)."""

    message: Message
    poll: Poll
