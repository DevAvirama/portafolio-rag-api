---
title: "portafolio-rag-api — Microservicio RAG Asíncrono Serverless en Google Cloud Run"
summary: "Arquitectura RAG en memoria desplegada en Google Cloud Run con escala a cero ($0 en reposo), búsqueda vectorial NumPy sub-milisegundo, cliente Gemini asíncrono con Structured Outputs, mínimo privilegio en Secret Manager e interfaz accesible en Next.js 16."
date: "2026-12"
role: "Arquitecto Cloud & Desarrollador Full Stack / AI Engineering"
liveUrl: "https://santiagoavirama.dev"
stack:
  - "Python 3.12"
  - "FastAPI Async"
  - "Gemini API (google-genai)"
  - "Gemini Embeddings (768d)"
  - "Structured Outputs"
  - "NumPy (Cosine Similarity)"
  - "Google Cloud Run"
  - "Artifact Registry"
  - "GCP Secret Manager & IAM"
  - "Docker Multi-Stage (uv)"
  - "Pytest & Ruff"
  - "Next.js 16 / Framer Motion"
repos:
  - label: "Microservicio Backend (portafolio-rag-api)"
    url: "https://github.com/DevAvirama/portafolio-rag-api"
  - label: "Widget Frontend & Portafolio (santiagoavirama.dev)"
    url: "https://github.com/DevAvirama/santiagoavirama.dev"
---

## Contexto y Criterio de Ingeniería (KISS / YAGNI)

Integrar un asistente técnico conversacional en un portafolio profesional suele caer en dos extremos defectuosos: wrappers ingenuos que envían todo el texto en cada prompt sin control de costos ni verificación de fuentes, o arquitecturas sobredimensionadas con bases de datos vectoriales dedicadas (Pinecone, Qdrant, Cloud SQL pgvector) y clústeres Redis que cuestan decenas de dólares mensuales para apenas unas decenas de documentos.

**portafolio-rag-api** se diseñó aplicando criterio **KISS / YAGNI** y **FinOps serverless**:

1. **Cero costo fijo en reposo (`Scale-to-Zero`):** Para un corpus técnico curado (~25 fragmentos semánticos), el índice precalculado con vectores de `768` dimensiones ocupa ~300 KB en JSON. Cargarlo en RAM durante el `lifespan` de FastAPI permite resolver la búsqueda por similitud coseno en **menos de 1 milisegundo** con NumPy y escalar el servicio a `0` instancias en **Google Cloud Run** cuando no hay visitantes.
2. **Respuestas auditables sin alucinaciones:** Cada respuesta exige evidencia explícita del corpus mediante umbral vectorial calibrado, aislamiento JSON contra *prompt injection* y validación con *Structured Outputs* de Pydantic que filtra únicamente los fragmentos realmente citados.

## Arquitectura Serverless en Google Cloud Platform

El pipeline separa estrictamente la **indexación offline** (ejecutada solo cuando cambia la documentación del portafolio) de la **inferencia online asíncrona** en Cloud Run bajo principio de mínimo privilegio:

```mermaid
flowchart TD
    subgraph Offline["1. Pipeline de Indexación Offline (Local / CI)"]
        MD["Corpus Técnico Curado (corpus/*.md)"]
        IDX["build_index.py (Ficha YAML + Chunking <= 1800 chars)"]
        EMB_OFF["Gemini Embedding API (RETRIEVAL_DOCUMENT · 768d)"]
        JSON[("data/index.json (~300 KB versionado)")]
        MD --> IDX --> EMB_OFF --> JSON
    end

    subgraph GCP["2. Google Cloud Platform (us-central1)"]
        AR["Artifact Registry (Imagen Multi-Stage No-Root UID 1001)"]
        SM["Secret Manager (GEMINI_API_KEY versionada)"]
        SA["Service Account Dedicada (secretAccessor solo sobre GEMINI_API_KEY)"]
        CR["Cloud Run: portafolio-rag-api (min=0, max=2, FastAPI Async + NumPy RAM)"]
        JSON --> AR --> CR
        SM -.->|"Inyección en Runtime"| CR
        SA -.->|"Mínimo Privilegio IAM"| CR
    end

    subgraph Client["3. Experiencia en santiagoavirama.dev"]
        UI["PortfolioChatWidget (Next.js 16 · WAI-ARIA · Animación Progresiva)"]
        GEMINI["Gemini 3.5 Flash-Lite (client.aio + Structured Outputs)"]
        UI <-->|"HTTPS JSON + CORS + AbortController"| CR
        CR <-->|"Async TLS (timeout <= 18s)"| GEMINI
    end
```

## Decisiones Técnicas Clave

- **Contextual Chunking e Indexación Asimétrica (`gemini-embedding-001`):** El indexador `scripts/build_index.py` extrae metadatos estructurados del frontmatter YAML (`title`, `role`, `summary`, `stack`, `liveUrl`) como un fragmento dedicado de **Ficha Técnica y Rol**, limpia bloques sintácticos ruidosos (como diagramas Mermaid) y subdivide secciones extensas respetando un tope de `1.800` caracteres por párrafo o viñeta. Cada bloque conserva su prefijo jerárquico `[Documento > Sección]` y utiliza `task_type="RETRIEVAL_DOCUMENT"` al indexar frente a `task_type="RETRIEVAL_QUERY"` al consultar, maximizando la precisión coseno en `768` dimensiones.
- **No Bloqueo del Event Loop y Plazos Acotados (`client.aio`):** En FastAPI/Uvicorn, invocar clientes HTTP síncronos dentro de rutas `async def` congela el *event loop* completo del worker, bloqueando incluso `/health`. El adaptador `GeminiClient` utiliza exclusivamente el cliente asíncrono nativo `client.aio.models` con `HttpOptions(timeout=12_000)` por llamada y una barrera global `asyncio.timeout(18.0)` en el endpoint, manteniéndose siempre por debajo del timeout de `25 s` del frontend y de los `30 s` de Cloud Run.
- **Grounding Estricto, Aislamiento JSON y Citas Verificadas:** En lugar de interpolar texto del visitante dentro de etiquetas XML vulnerables a cierre prematuro, `build_user_prompt` serializa `context_chunks` (con sus IDs) y `untrusted_user_question` como un documento JSON válido. El modelo generativo responde bajo contrato Pydantic (`StructuredGeneration`: `abstained`, `answer`, `cited_chunk_ids`). Si la similitud coseno no alcanza el umbral calibrado (`0.58`) o el modelo declara `abstained=true`, la API responde sin gastar generación innecesaria o limpia `sources=[]`; cuando responde, filtra `cited_chunk_ids` contra los fragmentos recuperados para impedir citas fantasma.
- **Distinción entre Bloqueos de Seguridad y Fallos Transitorios:** El cliente inspecciona `prompt_feedback.block_reason` y `finish_reason` (`SAFETY`, `RECITATION`, `BLOCKLIST`, `PROHIBITED_CONTENT`). Un bloqueo de política retorna una abstención controlada (`HTTP 200` sin fuentes), mientras que una respuesta vacía o truncada transitoria lanza `UpstreamGenerationError` mapeado a `HTTP 502`, activando el flujo de **Reintentar** en la interfaz.

## Seguridad, Hardening y Calidad

- **IAM de Mínimo Privilegio a Nivel de Recurso:** El servicio en Cloud Run no utiliza la cuenta predeterminada de Compute Engine; opera con una *Service Account* dedicada (`portafolio-cloudrun-sa`) cuyo único permiso en GCP es `roles/secretmanager.secretAccessor` vinculado exclusivamente al recurso `GEMINI_API_KEY` (con rotación de versiones y destrucción criptográfica de versiones antiguas).
- **Defensa en Profundidad HTTP y Contenedores:**
  - `BodySizeLimitMiddleware` ASGI que inspecciona `Content-Length` y cuenta bytes en *streaming*, abortando con `HTTP 413` cualquier cuerpo superior a `4 KB` sin acumular memoria.
  - Validación Pydantic con `str_strip_whitespace=True`, `extra="forbid"` y rango `3..500` caracteres (evitando que cadenas de espacios consuman cuota de *embeddings*).
  - *Rate limiting* por IP real detrás del balanceador *Google Front End* (`X-Forwarded-For` evaluado cuando `K_SERVICE` está presente) y preservación explícita de cabeceras `Access-Control-Allow-Origin` incluso en respuestas de error (`413`, `429`, `500`, `502`, `504`).
  - `Dockerfile` *multi-stage* reproducible con `uv sync --frozen --no-dev`, ejecutado bajo usuario sin privilegios (`UID 1001`) y `exec uvicorn` como PID 1 para manejo limpio de señales `SIGTERM`.
- **Suite Determinista y Frontend Accesible (`WAI-ARIA`):** El backend cuenta con pruebas unitarias y de integración en `pytest` sobre un proveedor asíncrono simulado (`0` consumo de cuota en CI) validando citas, abstenciones, límites `413` y cabeceras CORS en errores `500/502`. En el frontend, `PortfolioChatWidget` implementa gestión completa de foco por teclado, regiones `role="log"` y `role="alert"`, separación entre cierre voluntario del panel y timeout real en `AbortController`, y revelado progresivo por palabras respetando `prefers-reduced-motion`.

## Repositorios

- **Microservicio RAG Backend (`portafolio-rag-api`):** [https://github.com/DevAvirama/portafolio-rag-api](https://github.com/DevAvirama/portafolio-rag-api)
- **Portafolio e Integración Frontend (`santiagoavirama.dev`):** [https://github.com/DevAvirama/santiagoavirama.dev](https://github.com/DevAvirama/santiagoavirama.dev)
