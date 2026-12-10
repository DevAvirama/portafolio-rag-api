---
title: "doc-scan-monorepo — Extracción Inteligente de Documentos bajo Arquitectura Hexagonal"
summary: "Monorepo distribuido con API transaccional bajo Arquitectura Hexagonal, microservicio de control de calidad óptica con OpenCV e inferencia estructurada con Gemini API, y frontend reactivo en Next.js."
date: "2026-09"
role: "Arquitecto de Software y Desarrollador Backend/Full Stack"
stack:
  - "Python 3.11+"
  - "FastAPI"
  - "Arquitectura Hexagonal"
  - "SQLAlchemy 2.0 Async"
  - "PostgreSQL (Supabase)"
  - "OpenCV"
  - "Gemini Vision API"
  - "Next.js / TypeScript"
  - "Pytest & Ruff"
  - "Docker Compose"
repos:
  - label: "Monorepo Principal (doc-scan-monorepo)"
    url: "https://github.com/DevAvirama/doc-scan-monorepo"
---

## Contexto y Problema

La digitalización contable de recibos y facturas físicas suele fallar en producción por dos razones recurrentes:

1. **Costos innecesarios de inferencia:** Enviar fotografías desenfocadas, movidas o ilegibles directamente a modelos de visión multimodal consume cuota de API sin producir datos útiles.
2. **Acoplamiento entre reglas de negocio e infraestructura:** Cuando la lógica de persistencia, los clientes de IA y los controladores HTTP están mezclados en un solo servicio monolítico, sustituir el proveedor de visión o probar la lógica de dominio en aislamiento se vuelve costoso y frágil.

**doc-scan-monorepo** resuelve ambos desafíos separando responsabilidades en un monorepo políglota con un filtro determinista de calidad óptica en OpenCV previo a la inferencia estructurada, orquestado desde un núcleo de dominio bajo Arquitectura Hexagonal.

## Arquitectura del Sistema

El monorepo integra tres aplicaciones contenerizadas (`web`, `core_api` y `cv_service`) que se comunican mediante contratos HTTP estrictamente tipados:

```mermaid
flowchart LR
    subgraph Cliente["Frontend (apps/web)"]
        UI["Next.js + TypeScript UI"]
    end

    subgraph Core["Núcleo de Dominio (apps/core_api)"]
        API["FastAPI Adapter (/api/v1/documents)"]
        UC["Use Cases (ScanDocument / GetDocument)"]
        Ports["Domain Ports (IDocumentRepository / ICVClient)"]
        Repo["SQLAlchemy Async Repository"]
        HTTP["HTTPX CV Adapter"]
        UI -->|"POST multipart/form-data"| API
        API --> UC
        UC --> Ports
        Ports --> Repo
        Ports --> HTTP
    end

    subgraph Vision["Microservicio CV (apps/cv_service)"]
        CV_API["FastAPI (/api/v1/extract)"]
        Lap["OpenCV Blur Check (Varianza Laplaciana)"]
        Gem["Gemini Vision API (Structured Outputs)"]
        HTTP -->|"Imagen binaria"| CV_API
        CV_API --> Lap
        Lap -->|"blur_score >= umbral"| Gem
    end

    subgraph Datos["Persistencia Relacional"]
        PG[("PostgreSQL / Supabase")]
        Repo -->|"Transacción Atómica"| PG
    end
```

## Decisiones Técnicas Clave

- **Arquitectura Hexagonal (Puertos y Adaptadores) en `core_api`:** El paquete `src/domain/` contiene únicamente entidades puras y contratos abstractos (`IDocumentRepository`, `ICVClient`) sin ninguna dependencia de FastAPI, SQLAlchemy ni HTTPX. Los casos de uso en `src/application/` orquestan el flujo y delegan los detalles técnicos a `src/infrastructure/`.
- **Filtro Óptico Previo con OpenCV en `cv_service`:** Antes de invocar la API de Gemini, el microservicio calcula la varianza del operador Laplaciano (`cv2.Laplacian`) sobre la imagen en escala de grises y normaliza sus dimensiones (máximo 1920px). Si el puntaje de nitidez es inferior al umbral configurado, rechaza inmediatamente la petición con `422 Unprocessable Content (IMAGE_TOO_BLURRY)`, ahorrando latencia y costos de tokens.
- **Salidas Estructuradas y Transacciones Atómicas:** `cv_service` fuerza un esquema JSON tipado (*Structured Outputs*) para extraer comercio, NIT, fecha, moneda, impuestos e ítems. Al recibir la respuesta, `core_api` abre una transacción asíncrona con `asyncpg` e inserta de forma atómica la cabecera en `documents` y el lote en `document_items`.
- **Consultas sin Problema N+1:** La recuperación de documentos individuales y listados paginados utiliza cargas ansiosas optimizadas (`selectinload` / `JOIN`) e índices sobre `created_at` y `document_id`.

## Seguridad y Calidad

- **Contenedores Multi-Etapa sin Privilegios (Non-Root):** En el monorepo local, `core_api` emplea builds multi-etapa con `uv` sobre `python:3.11-slim` (`UID 10001`), mientras que `cv_service` (`doc-scan-api` en Cloud Run) compila su entorno reproducible en `/app/.venv` sobre `python:3.12-slim-bookworm` bajo `appuser` (`UID 1001`) con escucha dinámica en `$PORT` (`PORT=8001` en `docker-compose.yml`).
- **Validación Defensiva de Archivos:** Corte streaming HTTP `413` (`> 5 MB`) a nivel ASGI, inspección de *magic bytes* reales (`JPEG`, `PNG`, `WEBP`, `PDF`), verificación previa de dimensiones en cabecera binaria (`<= 25 MP` y `<= 8192 px` antes de decodificar con OpenCV) y validación estructural/cifrado real de PDF con `pypdf`, sin persistir documentos procesados.
- **Automatización de Calidad (CI):** Pipeline en GitHub Actions y hooks de `pre-commit` que ejecutan análisis estático y formateo con **Ruff**, además de suites de pruebas unitarias y asíncronas con **Pytest** (`pytest-asyncio`).

## ADR — Despliegue Serverless de la Demo Pública (`doc-scan-api` en Cloud Run)

- **Servicio en producción:** `doc-scan-api` (`https://doc-scan-api-11151434707.us-central1.run.app`, imagen `:v2` multi-stage en Python 3.12 no-root UID `1001`) desplegado en Google Cloud Run (`us-central1`) como microservicio independiente de `portafolio-rag-api`, calibrado para cargas multimodales (`1 GiB RAM`, `1 vCPU`, `concurrency=10`, `timeout=45s`, `min-instances=0`, `max-instances=2`).
- **Demo interactiva en el portafolio:** El widget `DocScanDemo` en `https://www.santiagoavirama.dev/proyectos/doc-scan` permite probar el pipeline en 1 clic con una factura sintética o subir imágenes (`JPEG`, `PNG`, `WEBP`) y documentos `PDF` reales (máx. `5 MB`), aplicando coerción numérica defensiva para campos `Decimal` serializados como texto.
- **Defensa en profundidad sobre binarios y memoria:** Un middleware ASGI corta cuerpos mayores a `5 MB` con HTTP `413` (tanto por `Content-Length` como en *streaming* multipart) antes de acumular el archivo; luego se validan *magic bytes* reales, dimensiones en cabecera (`<= 25 MP`) antes de `cv2.imdecode`, redimensionado previo al Laplaciano en `asyncio.to_thread` con semáforo de concurrencia, y validación estructural/cifrado de PDF con `pypdf`.
- **Separación probabilística vs. determinista:** Gemini Multimodal (`gemini-3.5-flash-lite` vía `client.aio`, timeout `22 s` y *Structured Outputs*) extrae los campos del documento, y un validador determinista en Python con aritmética `Decimal` acotada (`<= 10^12`) verifica cada línea (`quantity * unit_price`), suma subtotales, contrasta contra `total_amount` y distingue explícitamente recibos sin desglose de ítems (`verification_performed=false`).
- **Observabilidad y privacidad por diseño:** Procesamiento efímero sin persistencia de facturas (cerrando de inmediato cualquier buffer temporal), Uvicorn con `--no-access-log` y *logging* de aplicación estructurado en JSON hacia Cloud Logging (`blur_score`, `media_type`, `latency_ms`, `has_discrepancy`, `tax_mode`, plantillas de ruta) sin registrar PII (nombres, NITs ni ítems). En pruebas reales sobre Cloud Run, la extracción de facturas en PDF nativo e imagen registró latencias de `1.3 s – 2.5 s` con `HTTP/2 200` y costo neto `$0` cubierto al 100 % por créditos de GCP.

## Repositorios del Ecosistema

- **Monorepo Completo (`doc-scan-monorepo`):** [https://github.com/DevAvirama/doc-scan-monorepo](https://github.com/DevAvirama/doc-scan-monorepo)
  - Especificación `cv_service`: `docs/specs/01_cv_service_spec.md`
  - Especificación `core_api`: `docs/specs/02_core_api_spec.md`
