"""Cliente asíncrono encapsulado de Gemini API (google-genai) con timeouts y Structured Outputs."""

from typing import Protocol

from google import genai
from google.genai import types

from app.schemas import StructuredGeneration

SAFETY_BLOCK_REASONS = {
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MODEL_ARMOR",
}

SAFETY_FALLBACK_MESSAGE = (
    "La consulta no pudo procesarse por políticas de seguridad. "
    "Formula una pregunta técnica sobre el perfil o los proyectos de Santiago Avirama."
)


class UpstreamGenerationError(RuntimeError):
    """Fallo transitorio o respuesta vacía/inválida del proveedor LLM (mapeado a HTTP 502)."""


class LLMProvider(Protocol):
    async def embed_query(self, text: str) -> list[float]: ...
    async def generate_answer(
        self, system_prompt: str, user_prompt: str
    ) -> StructuredGeneration: ...


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        embedding_model: str = "gemini-embedding-001",
        embedding_dim: int = 768,
        chat_model: str = "gemini-3.5-flash-lite",
        max_output_tokens: int = 600,
        http_timeout_ms: int = 12_000,
    ) -> None:
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=http_timeout_ms),
        )
        self.embedding_model = embedding_model
        self.embedding_dim = embedding_dim
        self.chat_model = chat_model
        self.max_output_tokens = max_output_tokens

    async def embed_query(self, text: str) -> list[float]:
        response = await self._client.aio.models.embed_content(
            model=self.embedding_model,
            contents=text,
            config=types.EmbedContentConfig(
                task_type="RETRIEVAL_QUERY",
                output_dimensionality=self.embedding_dim,
            ),
        )
        if not response.embeddings or not response.embeddings[0].values:
            raise UpstreamGenerationError("El servicio de embeddings devolvió un vector vacío.")
        return list(response.embeddings[0].values)

    async def generate_answer(
        self, system_prompt: str, user_prompt: str
    ) -> StructuredGeneration:
        response = await self._client.aio.models.generate_content(
            model=self.chat_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.2,
                max_output_tokens=self.max_output_tokens,
                response_mime_type="application/json",
                response_schema=StructuredGeneration,
            ),
        )

        # 1. Verificar bloqueo de seguridad en prompt o candidato
        if response.prompt_feedback and response.prompt_feedback.block_reason:
            return StructuredGeneration(
                abstained=True,
                answer=SAFETY_FALLBACK_MESSAGE,
                cited_chunk_ids=[],
            )

        candidates = response.candidates or []
        if candidates:
            finish_reason = candidates[0].finish_reason
            reason_name = getattr(finish_reason, "name", str(finish_reason or ""))
            if reason_name in SAFETY_BLOCK_REASONS:
                return StructuredGeneration(
                    abstained=True,
                    answer=SAFETY_FALLBACK_MESSAGE,
                    cited_chunk_ids=[],
                )

        # 2. Validar salida estructurada no vacía
        if isinstance(response.parsed, StructuredGeneration):
            parsed = response.parsed
        elif response.text and response.text.strip():
            try:
                parsed = StructuredGeneration.model_validate_json(response.text)
            except Exception as exc:
                raise UpstreamGenerationError(
                    "Respuesta JSON inválida del modelo generativo."
                ) from exc
        else:
            raise UpstreamGenerationError(
                "El modelo generativo devolvió una respuesta vacía."
            )

        clean_answer = parsed.answer.strip()
        if not clean_answer:
            raise UpstreamGenerationError("El campo answer llegó vacío.")

        return StructuredGeneration(
            abstained=parsed.abstained,
            answer=clean_answer,
            cited_chunk_ids=parsed.cited_chunk_ids,
        )
