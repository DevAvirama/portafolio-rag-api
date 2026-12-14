"""Contratos Pydantic estrictos de entrada/salida para portafolio-rag-api."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="Pregunta del visitante sobre el perfil o proyectos de Santiago.",
    )
    language: Literal["es", "en"] = Field(
        default="es",
        description="Idioma de la página desde la que se pregunta.",
    )


class StructuredGeneration(BaseModel):
    """Esquema determinista para Structured Outputs de Gemini."""

    abstained: bool = Field(
        description="True si la pregunta está fuera de dominio o el contexto no contiene evidencia suficiente."
    )
    answer: str = Field(
        description="Respuesta en texto plano limpio (sin sintaxis Markdown cruda como ** o []())."
    )
    cited_chunk_ids: list[str] = Field(
        default_factory=list,
        description="Lista de IDs exactos de context_chunks utilizados para respaldar la respuesta. Vacía si abstained=True.",
    )


class SourceItem(BaseModel):
    doc_title: str
    section: str
    source: str
    score: float


class ChatResponse(BaseModel):
    answer: str
    sources: list[SourceItem]


class HealthResponse(BaseModel):
    status: str
    chunks_loaded: int
    embedding_model: str
    chat_model: str
