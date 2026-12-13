---
title: "Ecosistema PorciTech — Plataforma Integral de Gestión y Biometría Porcina"
summary: "Ecosistema desplegado en Microsoft Azure de 4 módulos (Web Next.js 16, API FastAPI, Visión Artificial YOLOv8n-seg/ArUco y App Móvil Flutter Offline-First con APK) para trazabilidad zootécnica y pesaje sin contacto."
date: "2026-12"
role: "Scrum Master y Desarrollador Full Stack End-to-End"
mobileAppUrl: "https://drive.google.com/drive/folders/1n1IvxP3fVUZj60PIBi_VnUuIzRq7y5DD?usp=sharing"
stack:
  - "Next.js 16"
  - "React 19"
  - "Tailwind CSS v4"
  - "FastAPI"
  - "PostgreSQL 16 / TimescaleDB"
  - "YOLOv8n-seg"
  - "OpenCV / ArUco"
  - "Flutter (Riverpod 3)"
  - "Docker"
  - "Caddy 2 (HTTPS/HTTP3)"
  - "Microsoft Azure"
repos:
  - label: "Orquestación & Docs (CODIGO_FUENTE_PORCITECH)"
    url: "https://github.com/DevAvirama/CODIGO_FUENTE_PORCITECH"
  - label: "Frontend Web (porcitech-nextjs)"
    url: "https://github.com/DevAvirama/porcitech-nextjs"
  - label: "API Core (api_porcitech)"
    url: "https://github.com/DevAvirama/api_porcitech"
  - label: "Visión Artificial (Vision_Artificial)"
    url: "https://github.com/DevAvirama/Vision_Artificial"
  - label: "App Móvil (porcitech_mobile)"
    url: "https://github.com/DevAvirama/porcitech_mobile"
---

## Contexto y Problema

En la industria porcícola tradicional (y particularmente en la unidad productiva beneficiaria, la Granja La Rejoya del Centro Agropecuario SENA Regional Cauca), el control de la ganancia media diaria (GMD), la trazabilidad sanitaria y el seguimiento reproductivo enfrentan dos obstáculos críticos:

1. **Estrés y riesgo biológico en el pesaje manual:** Conducir a los animales hacia básculas mecánicas genera estrés agudo, pérdida temporal de peso, lesiones físicas y riesgos ergonómicos para los operarios.
2. **Desconexión en zonas rurales:** Los galpones de producción suelen carecer de cobertura estable de internet, lo que provoca registros en papel propensos a extravío, duplicación de datos y transcripciones tardías.

**PorciTech (v4.1.0)** digitaliza la operación en granja de extremo a extremo, combinando una plataforma web desplegada en Azure, captura móvil Android **offline-first** en corral e inferencia de visión por computador sin contacto.

## Demo y Descargas

- **Plataforma Web:** demo disponible a solicitud. La VM de Azure (`porcitech.me`) se enciende para las demostraciones.
- **App Móvil Android (APK Release):** [Descargar PorciTech Mobile en Google Drive](https://drive.google.com/drive/folders/1n1IvxP3fVUZj60PIBi_VnUuIzRq7y5DD?usp=sharing) (compilada contra `https://api.porcitech.me/api/v1`, que responde solo con la VM encendida, y con selector de servidor LAN desde la pantalla de inicio de sesión).

## Arquitectura de Despliegue (Microsoft Azure)

El ecosistema opera en una VM de **Microsoft Azure** (`Ubuntu 24.04 LTS`) mediante **Docker Compose** sobre una red puente privada (`porcitech-net`) donde ni la base de datos ni la API ni Next.js exponen puertos públicos directos. **Caddy 2** actúa como único punto de entrada HTTPS/HTTP3 (`porcitech.me` y `api.porcitech.me`), mientras que la API Core carga en memoria los pesos de **YOLOv8n-seg** durante el `lifespan` de FastAPI para optimizar el uso de RAM:

```mermaid
flowchart TD
    subgraph Clientes["Clientes y Operación en Campo"]
        direction TB
        WebUser["Navegador Web<br/>(Admin / Vet / Operario)"]
        QRUser["Pasaporte Sanitario Público<br/>(/trace/id)"]
        Mob["PorciTech Mobile APK<br/>(Flutter Offline-First)"]
        Cam["Cámara IP Dahua en Granja<br/>(RTSP)"]
    end

    subgraph Cloud["Microsoft Azure VM (Red Privada Docker: porcitech-net)"]
        direction TB
        Caddy["Caddy 2 Reverse Proxy<br/>(HTTPS / HTTP3 / Let's Encrypt)"]
        Front["porcitech-frontend<br/>(Next.js 16 Standalone + React 19)"]
        API["porcitech-api<br/>(FastAPI 66 Endpoints + YOLOv8n-seg / ArUco)"]
        DB[("PostgreSQL 16 + TimescaleDB<br/>(17 Tablas + Continuous Aggregates)")]
        Caddy --> Front
        Caddy --> API
        Front <-->|"SSR Interno http://api:8000"| API
        API --> DB
    end

    WebUser -->|"HTTPS porcitech.me"| Caddy
    QRUser -->|"HTTPS porcitech.me/trace/id"| Caddy
    Mob <-->|"HTTPS api.porcitech.me (Outbox FIFO + UUID)"| Caddy
    Cam -->|"Túnel Inverso SSH Cifrado"| API
```

## Decisiones Técnicas Clave

- **Estimación de Peso Multivista (YOLOv8n-seg + ArUco + ecuación de Huxley):** En lugar de depender de una distancia fija de cámara, el motor de visión detecta marcadores fiduciarios **ArUco** multi-diccionario (`DICT_4X4_100`, `DICT_4X4_50`, `DICT_5X5_100`) para calibrar la relación píxel-centímetro. Sobre la máscara de segmentación de **YOLOv8n-seg** mide el área dorsal y estima el peso con la **ecuación alométrica de Huxley**, con corrección de paralaje. Es un ajuste de calibración con **una sola cerda reproductora** (11 fotos), con un error medio (MAPE) de **5.11 %**. No es una validación: falta medir contra báscula en otros animales. El pipeline también extrae **12 descriptores morfométricos** (incluidos 7 Momentos Invariantes de Hu) para un regresor **XGBoost** que permanece **desactivado** hasta validarlo contra báscula. Además, corrige rotación **EXIF** móvil, infiere el ángulo de captura (`cenital`, `oblicuo`, `lateral`) y transmite video anotado mediante **HTTP MJPEG** (`DahuaStreamManager`).
- **Puente Seguro On-Premise ↔ Nube para RTSP:** Mediante `conectar_camara.sh`, la cámara IP Dahua de la granja se enlaza a la instancia de Azure a través de un **túnel inverso SSH cifrado con reconexión automática** sobre la red interna del host, evitando abrir puertos RTSP en el router local o exponer el flujo de video a Internet.
- **Persistencia Híbrida y Analítica Temporal (17 Tablas + TimescaleDB):** El esquema idempotente en **PostgreSQL 16 + TimescaleDB** cubre 17 tablas de negocio (animales, corrales, ciclos sanitarios, planes nutricionales, raciones, inventario/lotes, tratamientos, bioseguridad y reproducción). La tabla `registro_pesos` es una **hipertabla** particionada en chunks de 7 días con índices **BRIN**, alimentando un **Continuous Aggregate** horario (`cagg_pesos_diarios_corral`) y vistas SQL con funciones de ventana `LAG()` para calcular Ganancia Media Diaria (`vista_gmd_diaria_corral`) y auditoría de vacíos sanitarios *Todo Adentro / Todo Afuera* (`vista_auditoria_vacios_corral`).
- **Idempotencia Atómica Offline-First (`pg_advisory_xact_lock`):** Las hipertablas de TimescaleDB no permiten índices únicos sin incluir la columna de partición temporal. Para evitar duplicados ante reintentos simultáneos desde campo, cada mutación móvil incluye un `id_local` (UUID v4) protegido por un bloqueo transaccional asesor (`SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))`), complementado por **índices únicos parciales** en las 7 tablas relacionales mutables offline.
- **Inventario FEFO, FCR y Reportes Oficiales:** El módulo de inventario ejecuta descuentos multi-lote bajo política **FEFO** (*First Expired, First Out*) con bloqueos pesimistas `SELECT ... FOR UPDATE` y bloqueo automático de lotes vencidos; el módulo de alimentación calcula la tasa de conversión alimenticia (**FCR**); y el endpoint `/api/v1/reportes/exportar` genera 7 informes en **Excel (`.xlsx`)** y **PDF (`.pdf`)** con sanitización contra *Formula Injection*.
- **Frontend Web Feature-Driven (`Next.js 16` + `React 19` + `Tailwind CSS v4`):** Estructurado en 10 dominios funcionales, con gráficas analíticas GMD en **SVG nativo interactivo** (metas Porkcolombia), middleware server-side de protección de rutas y un **Pasaporte Sanitario Público QR** (`/trace/[id]`) que calcula en tiempo real los periodos de retiro farmacológico vigentes según normativa ICA/BPP.
- **App Móvil Clean Architecture (`Flutter` + `Riverpod 3` + `fpdart`):** Construida en 3 capas (`domain`, `data`, `presentation`) y 8 módulos (`auth`, `dashboard`, `animals`, `weight_estimation`, `feeding`, `health_record`, `reproduction`, `sync`), con cola **Outbox FIFO** auto-sincronizable al recuperar conectividad, cámara multivista integrada, teclado numérico gigante para uso con guantes y escáner QR.

## Seguridad, Gobernanza y Calidad

- **Aislamiento Cloud y Defensa en Profundidad:** Red Docker interna sin puertos internos expuestos, Azure NSG + firewall UFW (`22/tcp`, `80/tcp`, `443/tcp`, `443/udp`), imagen frontend multi-etapa `standalone` ejecutada como usuario no privilegiado (`UID 1001`) y `ENVIRONMENT=production` exigiendo JWT en todas las mutaciones.
- **Control de Acceso RBAC y Recuperación SMTP Endurecida:** Autorización granular en 3 roles (`administrador`, `veterinario`, `operario`) respaldada por ENUM en PostgreSQL, hashing `bcrypt` en hilos dedicados (`asyncio.to_thread`), tokens de recuperación de un solo uso con huella criptográfica SHA-256 (`pwd_fp`) y validación estricta de `Origin` contra `CORS_ORIGINS` para prevenir *Header Poisoning*.
- **Documentación Docs-as-Code bajo Estándares ISO:** El repositorio integra manuales técnicos y de usuario alineados a **ISO/IEC/IEEE 14764:2022**, **26531:2015** y **26514:2022**, junto con scripts SQL idempotentes (`init.sql` y `seed_demo.sql`) y laboratorios de evaluación de precisión (`Vision_Artificial`, meta `< 5 %` MAPE).

## Repositorios del Ecosistema

- **Orquestación, Infraestructura Azure & Manuales ISO (`CODIGO_FUENTE_PORCITECH`):** [https://github.com/DevAvirama/CODIGO_FUENTE_PORCITECH](https://github.com/DevAvirama/CODIGO_FUENTE_PORCITECH)
- **Frontend Web (`porcitech-nextjs`):** [https://github.com/DevAvirama/porcitech-nextjs](https://github.com/DevAvirama/porcitech-nextjs)
- **API Core + IA Integrada (`api_porcitech`):** [https://github.com/DevAvirama/api_porcitech](https://github.com/DevAvirama/api_porcitech)
- **Laboratorio IA & Worker RTSP (`Vision_Artificial`):** [https://github.com/DevAvirama/Vision_Artificial](https://github.com/DevAvirama/Vision_Artificial)
- **App Móvil Flutter (`porcitech_mobile`):** [https://github.com/DevAvirama/porcitech_mobile](https://github.com/DevAvirama/porcitech_mobile)
