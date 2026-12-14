"""Aplicación FastAPI asíncrona para el RAG técnico de santiagoavirama.dev."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.gemini_client import GeminiClient, LLMProvider, UpstreamGenerationError
from app.prompt import abstention_for, build_user_prompt, system_prompt_for
from app.retrieval import VectorIndex
from app.schemas import ChatRequest, ChatResponse, HealthResponse, SourceItem

logger = logging.getLogger("portafolio_rag_api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

INDEX_PATH = Path(os.environ.get("INDEX_PATH", "data/index.json"))
CHAT_MODEL = os.environ.get("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
MAX_BODY_BYTES = int(os.environ.get("MAX_BODY_BYTES", "4096"))
CHAT_TOTAL_TIMEOUT_S = float(os.environ.get("CHAT_TOTAL_TIMEOUT_S", "18.0"))
MIN_SIMILARITY_SCORE = float(os.environ.get("MIN_SIMILARITY_SCORE", "0.58"))

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "ALLOWED_ORIGINS",
        "https://www.santiagoavirama.dev,https://santiagoavirama.dev,http://localhost:3000",
    ).split(",")
    if origin.strip()
]


def get_client_ip(request: Request) -> str:
    """En Cloud Run (K_SERVICE definido), toma la última IP añadida por el proxy GFE de Google en X-Forwarded-For."""
    if os.environ.get("K_SERVICE"):
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            parts = [ip.strip() for ip in xff.split(",") if ip.strip()]
            if parts:
                return parts[-1]
    return get_remote_address(request)


def apply_cors_headers(request: Request, response: JSONResponse) -> JSONResponse:
    """Garantiza cabeceras CORS en respuestas de error (413, 429, 500, 502, 504) para orígenes permitidos."""
    origin = request.headers.get("origin")
    if origin and origin in ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    return response


class BodySizeLimitMiddleware:
    """Middleware ASGI que corta cuerpos HTTP mayores a max_bytes devolviendo 413 sin acumular memoria."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > self.max_bytes:
                    res = apply_cors_headers(
                        request,
                        JSONResponse(
                            status_code=413,
                            content={"detail": f"Payload supera el límite de {self.max_bytes} bytes."},
                        ),
                    )
                    await res(scope, receive, send)
                    return
            except ValueError:
                pass

        received = 0
        exceeded = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                received += len(body)
                if received > self.max_bytes:
                    exceeded = True
                    raise _PayloadTooLargeError()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _PayloadTooLargeError:
            if exceeded:
                res = apply_cors_headers(
                    request,
                    JSONResponse(
                        status_code=413,
                        content={"detail": f"Payload supera el límite de {self.max_bytes} bytes."},
                    ),
                )
                await res(scope, receive, send)


class _PayloadTooLargeError(Exception):
    pass


limiter = Limiter(key_func=get_client_ip)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Carga el índice vectorial en RAM y configura el cliente Gemini al iniciar."""
    if not hasattr(app.state, "vector_index") or app.state.vector_index is None:
        app.state.vector_index = VectorIndex(INDEX_PATH)
        logger.info("Índice cargado: %d chunks", app.state.vector_index.size)

    if not hasattr(app.state, "llm") or app.state.llm is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if not api_key:
            raise RuntimeError("Falta la variable de entorno GEMINI_API_KEY.")
        app.state.llm = GeminiClient(
            api_key=api_key,
            embedding_model=app.state.vector_index.embedding_model,
            embedding_dim=app.state.vector_index.embedding_dim,
            chat_model=CHAT_MODEL,
        )
    yield


app = FastAPI(
    title="Portafolio RAG API",
    version="1.1.0",
    lifespan=lifespan,
)
app.state.limiter = limiter

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_BODY_BYTES)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return apply_cors_headers(
        request,
        JSONResponse(
            status_code=429,
            content={"detail": "Demasiadas consultas seguidas. Espera unos segundos e intenta de nuevo."},
        ),
    )


@app.exception_handler(UpstreamGenerationError)
async def upstream_error_handler(
    request: Request, exc: UpstreamGenerationError
) -> JSONResponse:
    logger.warning("Fallo transitorio del proveedor LLM: %s", exc)
    return apply_cors_headers(
        request,
        JSONResponse(
            status_code=502,
            content={"detail": "El asistente no pudo completar la respuesta temporalmente. Intenta de nuevo."},
        ),
    )


@app.exception_handler(TimeoutError)
async def timeout_error_handler(request: Request, exc: TimeoutError) -> JSONResponse:
    logger.warning("Timeout excedido en %s %s", request.method, request.url.path)
    return apply_cors_headers(
        request,
        JSONResponse(
            status_code=504,
            content={"detail": "La consulta al modelo excedió el tiempo límite. Intenta de nuevo."},
        ),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Evita filtrar stack traces o secretos y conserva cabeceras CORS."""
    logger.exception("Error no controlado en %s %s", request.method, request.url.path)
    return apply_cors_headers(
        request,
        JSONResponse(
            status_code=500,
            content={"detail": "Error interno al procesar la solicitud."},
        ),
    )


@app.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    index: VectorIndex = request.app.state.vector_index
    return HealthResponse(
        status="ok",
        chunks_loaded=index.size,
        embedding_model=index.embedding_model,
        chat_model=CHAT_MODEL,
    )


@app.post("/api/chat", response_model=ChatResponse)
@limiter.limit("10/minute")
async def chat(request: Request, body: ChatRequest) -> ChatResponse:
    index: VectorIndex = request.app.state.vector_index
    llm: LLMProvider = request.app.state.llm

    async with asyncio.timeout(CHAT_TOTAL_TIMEOUT_S):
        query_vector = await llm.embed_query(body.question)
        chunks = index.search(query_vector, top_k=4, min_score=MIN_SIMILARITY_SCORE)

        if not chunks:
            return ChatResponse(answer=abstention_for(body.language), sources=[])

        user_prompt = build_user_prompt(body.question, chunks)
        generation = await llm.generate_answer(system_prompt_for(body.language), user_prompt)

    if generation.abstained:
        # El aviso de bloqueo del cliente está en español.
        answer = abstention_for("en") if body.language == "en" else generation.answer
        return ChatResponse(answer=answer, sources=[])

    chunks_by_id = {c.id: c for c in chunks}
    cited_chunks = [
        chunks_by_id[cid]
        for cid in dict.fromkeys(generation.cited_chunk_ids)
        if cid in chunks_by_id
    ]
    if not cited_chunks:
        cited_chunks = chunks[:1]

    sources = [
        SourceItem(
            doc_title=c.doc_title,
            section=c.section,
            source=c.source,
            score=c.score,
        )
        for c in cited_chunks
    ]
    return ChatResponse(answer=generation.answer, sources=sources)
