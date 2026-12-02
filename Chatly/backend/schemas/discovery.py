"""Modelos Pydantic de Descubrir (`docs/api-contracts.md` §16).

DTOs de personas, grupos descubribles, detalle de grupo, configuración de
descubribilidad y perfil público. Los nombres de los campos siguen el contrato
en inglés; las tablas persistidas usan español (AGENTS.md).

Reglas que los DTOs no imponen por sí solas (las aplica el repositorio):
- `PersonRecommendation` no incluye `alias` ni contador de coincidencias (Q119).
- `DiscoverableGroupSummary` nunca incluye integrantes ni mensajes (Q132).
- El estado online no viaja aquí: se obtiene por Presence (Q173).
"""

from uuid import UUID

from pydantic import BaseModel, Field

from Chatly.backend.schemas.profile import InterestTagDTO


class SharedInterest(BaseModel):
    """Interés coincidente tal como se muestra en tarjetas y solicitudes."""

    id: UUID
    name: str


# ---------- Personas (§16.4) ----------
class PersonRecommendation(BaseModel):
    """Una persona recomendada por intereses compartidos (§16.4, Q119)."""

    id: UUID
    display_name: str
    avatar_url: str | None = None
    shared_interests: list[SharedInterest] = Field(default_factory=list)


class PeopleRecommendationList(BaseModel):
    """Página de personas recomendadas con cursor firmado opaco (§16.4)."""

    items: list[PersonRecommendation] = Field(default_factory=list)
    next_cursor: str | None = None


# ---------- Grupos (§16.5) ----------
class DiscoverableGroupSummary(BaseModel):
    """Resumen público de un grupo descubrible (§16.5, Q132, Q123)."""

    id: UUID
    name: str
    description: str | None = None
    interests: list[SharedInterest] = Field(default_factory=list)
    members_count: int
    available_places: int
    is_full: bool
    my_request_status: str | None = None
    can_request_to_join: bool = False


class DiscoverableGroupList(BaseModel):
    """Página de grupos recomendados (o buscados) con cursor firmado."""

    items: list[DiscoverableGroupSummary] = Field(default_factory=list)
    next_cursor: str | None = None


class DiscoverabilityUpdateRequest(BaseModel):
    """Cuerpo de `PUT /api/conversations/{id}/discoverability` (§16.6).

    Al publicar, `description` (10–300) e `interest_ids` (1–5) son obligatorios;
    al despublicar solo se envía `is_discoverable = false`. Las longitudes y el
    recuento se validan también en el repositorio para devolver
    `invalid_discovery_profile` en lugar de un `validation_error` genérico.
    """

    is_discoverable: bool
    description: str | None = None
    interest_ids: list[UUID] | None = None


# ---------- Perfil público (§3.2, §5.5) ----------
class PublicProfile(BaseModel):
    """Perfil público de otro usuario (§3.2). Nunca incluye el correo.

    `interests` llega vacío cuando `is_public` es falso (Q120, Q139); nombre,
    alias y fotografía siguen disponibles por búsqueda directa.
    """

    id: UUID
    alias: str
    display_name: str
    avatar_url: str | None = None
    age: int | None = None
    gender: str | None = None
    is_public: bool
    interests: list[InterestTagDTO] = Field(default_factory=list)
