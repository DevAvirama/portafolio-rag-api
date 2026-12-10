# Portafolio RAG API (`portafolio-rag-api`)

Microservicio **RAG (Retrieval-Augmented Generation)** liviano y asíncrono desplegado en **Google Cloud Run**, diseñado para responder consultas técnicas verificadas sobre el portafolio profesional de [Santiago Avirama (`santiagoavirama.dev`)](https://www.santiagoavirama.dev/).

## Arquitectura y Decisiones de Ingeniería

- **RAG en memoria sin base vectorial externa (KISS / YAGNI):** Para un corpus curado (~22 fragmentos), `scripts/build_index.py` extrae metadatos YAML + secciones acotadas (`<= 1.800` caracteres), genera vectores de `768` dimensiones con `gemini-embedding-001` y serializa `data/index.json` (~248 KB). Al iniciar FastAPI (`lifespan`), la matriz NumPy se pre-normaliza (norma L2 = 1) resolviendo similitud coseno en `< 1 ms` y permitiendo escalar a `0` instancias en Cloud Run (`$0` en reposo).
- **No bloqueo del *event loop* y plazos acotados:** Uso exclusivo del cliente asíncrono `google-genai` (`client.aio`) con `HttpOptions(timeout=12_000)` y `asyncio.timeout(18.0)` extremo a extremo.
- **Grounding estricto y *Structured Outputs*:** Contexto y consulta no confiable serializados como JSON aislado; respuesta validada contra esquema Pydantic (`abstained`, `answer` en texto plano, `cited_chunk_ids`) filtrando únicamente las fuentes realmente citadas y distinguiendo bloqueos de seguridad frente a errores transitorios (`HTTP 502`).
- **Defensa en profundidad:**
  - `ChatRequest` con `str_strip_whitespace=True`, `extra="forbid"` y longitud `3..500`.
  - `BodySizeLimitMiddleware` ASGI (`HTTP 413` a `> 4 KB` sin acumular memoria).
  - Rate limiting por IP real detrás del proxy GFE de Cloud Run (`X-Forwarded-For`) con `slowapi` y CORS preservado incluso en respuestas de error (`413`, `429`, `500`, `502`, `504`).
  - Contenedor Docker *multi-stage* con `uv`, usuario sin privilegios (`UID 1001`) y `GEMINI_API_KEY` inyectada en *runtime* desde **GCP Secret Manager** bajo *Service Account* de mínimo privilegio.

## Desarrollo y Pruebas Locales

```bash
# Ejecutar suite determinista (0 llamadas reales a Gemini API)
uv run pytest -v
uv run ruff check .

# Regenerar índice vectorial leyendo el secreto en memoria desde GCP Secret Manager
GEMINI_API_KEY="$(gcloud secrets versions access latest --secret=GEMINI_API_KEY)" \
  uv run python scripts/build_index.py

# Levantar servidor local
GEMINI_API_KEY="$(gcloud secrets versions access latest --secret=GEMINI_API_KEY)" \
  uv run uvicorn app.main:app --reload --port 8000
```
