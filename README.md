# ETL Frogmi

> De las auditorías de tienda que hacen los agentes de campo en la app de Frogmi, a tablas limpias en PostgreSQL listas para Power BI — sin intervención manual, corriendo solo en la nube.

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-RDS_AWS-336791?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00?logo=sqlalchemy&logoColor=white)
![pandas](https://img.shields.io/badge/pandas-3.x-150458?logo=pandas&logoColor=white)
![AWS Lambda](https://img.shields.io/badge/AWS-Lambda-FF9900?logo=awslambda&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)
![Power BI](https://img.shields.io/badge/Power_BI-analytics-F2C811?logo=powerbi&logoColor=black)

|  |  |  |  |
|---|---|---|---|
| **4** endpoints sincronizados | **0** intervención manual | **90 días** de ventana máxima por corrida | **100%** idempotente (re-correr nunca duplica) |

---

## Correrlo ya (quick start)

```bash
# Los 4 endpoints, desde una fecha hasta hoy
python app/orchestrator.py 01/06/2026

# Rango explícito de fechas
python app/orchestrator.py 01/06/2026 22/06/2026

# Un solo endpoint
python app/orchestrator.py 01/06/2026 --endpoint stores
```

> Formato de fecha `DD/MM/YYYY`, ventana máxima 90 días. Requiere un `.env` con las variables de la [sección de configuración](#2-configurar-variables-de-entorno) — si no lo tienes armado, salta directo ahí. Para probar solo la conexión a base de datos sin correr nada más: `python app/data_access/test_db.py`.

---

## ¿Qué hace este proyecto?

Los agentes de campo hacen auditorías de tiendas usando la app móvil de Frogmi. Este pipeline se conecta a la API de Frogmi, descarga esa información (tiendas, usuarios, visitas realizadas y respuestas de cuestionarios), la limpia y normaliza, y la guarda en una base de datos PostgreSQL. Desde ahí, Power BI la consume para generar reportes.

Corre una vez al mes, de forma automática, dentro de un contenedor Docker desplegado en AWS Lambda — nadie tiene que ejecutarlo a mano.

| Endpoint | Qué trae | Cómo pagina |
|---|---|---|
| `stores` | Catálogo de tiendas (código, nombre, ubicación, marca, zona) | Offset |
| `users` | Directorio de agentes de campo | Offset |
| `store_beat_events` | Visitas de campo completadas | Cursor + filtro de fecha |
| `store_beat_results` | Respuestas de los cuestionarios de cada visita | Cursor + filtro de fecha |

### Por qué es confiable

- **Idempotente** — `INSERT ... ON CONFLICT DO NOTHING` en cada carga: correr el pipeline dos veces con los mismos datos nunca duplica una fila.
- **Resiliente a fallas de red** — reintentos con backoff exponencial ante errores `429/500/502/503/504` de la API.
- **Auditable** — cada corrida, por endpoint, queda registrada en base de datos (`success` / `empty` / `error`), con el JSON crudo que llegó ese día guardado como respaldo.
- **Aislado por endpoint** — si `results` falla, `stores` y `users` igual se cargan; una falla nunca bloquea al resto.
- **Se avisa solo** — cuando algo se rompe, llega un correo con la capa donde falló, el traceback completo y pasos sugeridos para resolverlo.

---

## Índice

- [Cómo está conectado todo](#cómo-está-conectado-todo)
- [Modelo de datos](#modelo-de-datos)
- [Tecnologías usadas](#tecnologías-usadas)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Cómo correrlo en tu máquina](#cómo-correrlo-en-tu-máquina)
- [Cómo funciona cada paso internamente](#cómo-funciona-cada-paso-internamente)
- [Qué pasa cuando algo falla](#qué-pasa-cuando-algo-falla)
- [Despliegue: Docker + AWS Lambda](#despliegue-docker--aws-lambda)
- [Decisiones de diseño importantes](#decisiones-de-diseño-importantes)
- [Esquema de base de datos](#esquema-de-base-de-datos)

---

## Cómo está conectado todo

```mermaid
flowchart TD
    A["API Frogmi<br/>autenticación por token + UUID de compañía"] --> B

    subgraph Pipeline
        B["Extract<br/>descarga páginas, reintenta si falla, respeta límite de 1 req/seg"]
        B --> C["Raw Storage<br/>guarda el JSON crudo de cada corrida"]
        C --> D["Transform<br/>convierte el JSON anidado en tablas planas"]
        D --> E["Load<br/>inserta en PostgreSQL, sin duplicar filas"]
        E --> T["Execution Tracker<br/>registra la corrida en la tabla de auditoría"]
    end

    T --> F[("PostgreSQL<br/>esquema frogmi + esquema etl_execution_aws")]
    F --> G["Power BI"]
    T -.->|"si status = error"| N["Email de alerta"]
```

Cada corrida procesa los cuatro endpoints en este orden, porque unos dependen de otros:

```mermaid
flowchart LR
    S[stores] --> U[users]
    U --> EV[store_beat_events]
    EV --> R[store_beat_results]
    R --> RA[result_alternatives]
```

Primero los catálogos (tiendas, usuarios), que no dependen de nada más. Después las visitas, que sí dependen de tiendas y usuarios. Al final, las respuestas de los cuestionarios, que dependen de las visitas.

Cuando se corren "todos los endpoints" (el modo por defecto), si uno falla, los demás siguen — el orquestador no se detiene en la primera falla, sigue con el resto y reporta al final cuáles fallaron.

### Quién orquesta qué

- `app/orchestrator.py` es el punto de entrada. Recibe las fechas y el endpoint a correr, arma un `execution_id` único para la corrida, abre la conexión a la base de datos, y llama al "mini-orquestador" de cada endpoint.
- Cada endpoint tiene su propio mini-orquestador en `app/pipelines/` (`stores.py`, `users.py`, `events.py`, `results.py`). Cada uno hace lo mismo: extraer → guardar el JSON crudo → transformar → cargar → registrar el resultado en la tabla de auditoría.
- Si un endpoint falla, los demás siguen corriendo — una falla en `results` no bloquea `stores`. Cada falla queda registrada en base de datos y dispara un correo de alerta.

---

## Modelo de datos

```mermaid
erDiagram
    stores {
        uuid id PK
        string code
        string name
        bool active
        string full_address
        float latitude
        float longitude
        uuid brand_id
        uuid zone_id
    }

    users {
        uuid id PK
        string name
        string last_name
        string email
        bool active
        string role
    }

    store_beat_events {
        uuid id PK
        uuid store_id "FK lógico"
        uuid user_id "FK lógico"
        string store_code
        string activity_name
        timestamp started_at
        timestamp finished_at
        float geolocation_lat
        float geolocation_lon
    }

    store_beat_results {
        uuid id PK
        uuid event_id "FK lógico"
        string question_name
        string question_type
        string answer_text
        timestamp execution_date
    }

    result_alternatives {
        uuid result_id FK
        uuid alternative_id PK
        string name
        string accomplishment
        bool is_selected
    }

    stores ||--o{ store_beat_events : "visitada en"
    users ||--o{ store_beat_events : "ejecutada por"
    store_beat_events ||--o{ store_beat_results : "tiene respuestas"
    store_beat_results ||--o{ result_alternatives : "tiene opciones"
```

> **Sobre los "FK lógicos":** `store_beat_events → stores/users` y `store_beat_results → events` no tienen restricción física en la base de datos, porque cada endpoint se extrae con su propia ventana de fechas y podrían no coincidir exactamente. Solo `result_alternatives → store_beat_results` es una FK física real. El razonamiento completo está en `app/docs/agents/claude_decisions/ADR-003-fk-logicas-sin-constraint.md`.

---

## Tecnologías usadas

| Capa | Tecnología | Para qué |
|---|---|---|
| Lenguaje | Python 3.13 | Todo el pipeline |
| Cliente HTTP | `requests` | Llamadas a la API de Frogmi |
| Procesamiento de datos | `pandas` | Limpiar y transformar tablas |
| ORM / conexión a BD | `SQLAlchemy` + `psycopg2-binary` | Insertar en PostgreSQL |
| Configuración | `python-dotenv` | Leer variables de entorno |
| Base de datos | PostgreSQL en AWS RDS | Almacenamiento final |
| Cómputo | AWS Lambda (contenedor Docker) | Ejecución automática mensual |
| Visualización | Power BI | Reportes para el negocio |

---

## Estructura del proyecto

```
app/
├── orchestrator.py           # Punto de entrada: recibe fechas/endpoint y coordina todo
├── log_config.py             # Configura logs (a archivo local o a CloudWatch en Lambda)
├── date_utils.py             # Parseo y validación de fechas de entrada
├── exceptions.py             # Jerarquía de excepciones del proyecto
├── transform_and_load.py     # Script manual: re-corre transform+load desde un JSON ya guardado
│
├── pipelines/                # Un mini-orquestador por endpoint
│   ├── stores.py
│   ├── users.py
│   ├── events.py
│   └── results.py
│
├── extract/
│   ├── frogmi_client.py      # Arma URLs, pagina, reintenta con backoff
│   ├── raw_storage.py        # Guarda el JSON crudo de cada corrida
│   └── exceptions.py
│
├── transform/
│   ├── transformer.py        # Convierte JSON anidado en DataFrames limpios
│   └── exceptions.py
│
├── load/
│   ├── loader.py             # Inserta en PostgreSQL (sin duplicar filas)
│   └── exceptions.py
│
├── data_access/
│   ├── engine.py                 # Crea la conexión (Engine) a PostgreSQL
│   ├── postgres_config.py        # Configuración de conexión (variables POSTGRES_*)
│   ├── execution_tracker.py      # Registra cada corrida en etl_execution_aws.etl_frogmi
│   ├── test_db.py                # Script manual para probar la conexión a la BD
│   ├── base/base_repository.py
│   ├── common/sql_repository.py  # Capa genérica de acceso a SQL (no usada aún por el pipeline)
│   ├── config/sql_config.py
│   └── error/exceptions.py
│
├── notify/
│   └── email_notifier.py         # Envía correo de alerta cuando algo falla
│
└── docs/
    ├── ssd.md                    # Documento de diseño del sistema
    ├── field_catalog.md          # Catálogo de campos
    ├── system_requirements.md
    └── agents/claude_decisions/  # Decisiones de arquitectura (ADRs)

lambda_handler.py      # Punto de entrada cuando corre en AWS Lambda
Dockerfile              # Imagen del contenedor para Lambda
.dockerignore           # Qué se excluye de la imagen (secretos, docs, dev tools)
requirements-prod.txt   # Dependencias mínimas para producción (usadas en la imagen)
requirements.txt        # Dependencias completas (incluye herramientas de desarrollo)
sql/                    # Scripts DDL de creación de tablas y esquemas
raw_data/               # JSON crudo de cada corrida (no viaja en la imagen)
logs/                   # Logs locales (no viaja en la imagen)
```

---

## Cómo correrlo en tu máquina

### 1. Instalar dependencias

```bash
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
```

### 2. Configurar variables de entorno

Crea un archivo `.env` en la raíz del proyecto (nunca se incluye en la imagen ni se comparte):

```env
BASE_URL=https://neo.frogmi.com
API_TOKEN=tu_token_aqui
UUID_COMPANY=tu_uuid_de_compania
PER_PAGE=100
REQUEST_TIMEOUT_SECONDS=30
MAX_RETRIES=3

POSTGRES_HOST=tu-host-rds.amazonaws.com
POSTGRES_PORT=5432
POSTGRES_DATABASE=tu_base_de_datos
POSTGRES_USER=tu_usuario
POSTGRES_PASSWORD=tu_password

SMTP_HOST=tu-servidor-smtp
SMTP_PORT=587
SMTP_USER=tu_usuario_smtp
SMTP_PASSWORD=tu_password_smtp
EMAIL_FROM="ETL Frogmi <etl@tudominio.com>"
EMAIL_TO=destinatario1@dominio.com,destinatario2@dominio.com
```

### 3. Ejecutar

```bash
# Los 4 endpoints, desde una fecha hasta hoy
python app/orchestrator.py 01/06/2026

# Rango explícito de fechas
python app/orchestrator.py 01/06/2026 22/06/2026

# Un solo endpoint
python app/orchestrator.py 01/06/2026 --endpoint stores
python app/orchestrator.py 01/06/2026 --endpoint users
python app/orchestrator.py 01/06/2026 --endpoint events
python app/orchestrator.py 01/06/2026 --endpoint results
```

> **Formato de fecha:** `DD/MM/YYYY`. Ventana máxima: **90 días** (límite de la API de Frogmi).

---

## Cómo funciona cada paso internamente

### Extracción

- Descarga todas las páginas del endpoint hasta que la API deja de mandar `links.next`.
- Espera 1 segundo entre cada página para no saturar la API.
- Si la API responde con error `429, 500, 502, 503, 504`, reintenta con espera exponencial (2, 4, 8... segundos), hasta `MAX_RETRIES` veces.
- Los headers de autenticación se arman en cada request — nunca quedan escritos en el código.

### Guardado del JSON crudo

Antes de transformar nada, se guarda la respuesta exacta de la API:

```
raw_data/<endpoint>/<fecha>/<execution_id>.json
```

Esto permite volver a correr transform+load sin tener que llamar a la API otra vez, y sirve como respaldo para auditar qué llegó exactamente ese día. Cada corrida tiene un identificador único (`execution_id`) que queda escrito en cada fila de la base de datos.

> En AWS Lambda el sistema de archivos es de solo lectura, excepto la carpeta `/tmp`. El código detecta automáticamente si está corriendo en Lambda (variable `AWS_LAMBDA_FUNCTION_NAME`) y ajusta la ruta de guardado a `/tmp/raw_data` en ese caso.

### Transformación

- Convierte el JSON anidado (formato JSON:API) en tablas planas.
- Todos los campos de texto se limpian: se les quita espacios sobrantes y se pasan a minúsculas.
- Las fechas se convierten a formato de hora UTC.
- El endpoint `results` genera dos tablas: `store_beat_results` (la respuesta en sí) y `result_alternatives` (las opciones marcadas, solo para preguntas de opción múltiple).

### Carga

- Estrategia: `INSERT ... ON CONFLICT DO NOTHING` — si la corrida se repite, no duplica filas. Se puede volver a correr sin miedo.
- Cada endpoint se carga en su propia transacción; si algo falla, se revierte solo esa parte, no todo.
- La conexión a la base de datos siempre se cierra al final (bloque `finally`), incluso si algo falla.

---

## Qué pasa cuando algo falla

Cada corrida por endpoint queda registrada en la tabla `etl_execution_aws.etl_frogmi` con uno de tres estados:

| Estado | Significado |
|---|---|
| `success` | Todo salió bien, se transformó y cargó normal |
| `empty` | La API no devolvió datos para ese periodo — no es un error, es un resultado válido |
| `error` | Algo se rompió a mitad del proceso |

El registro de auditoría (`app/data_access/execution_tracker.py`) nunca lanza excepciones — si falla al escribir en base de datos, solo lo registra en el log y deja seguir el pipeline. Auditar la corrida no puede ser, en sí mismo, un punto de falla.

Cuando hay un `error`, además se envía un correo con el detalle (en qué capa falló — extracción, transformación, carga o base de datos —, el mensaje de la excepción, el traceback completo, y una lista de pasos sugeridos para resolverlo). El correo lo arma `app/notify/email_notifier.py` y, igual que la auditoría, nunca tumba el pipeline si el envío falla.

---

## Despliegue: Docker + AWS Lambda

El proyecto corre empaquetado en un contenedor Docker sobre AWS Lambda, disparado por una regla de EventBridge una vez al mes (o de forma manual pasando un evento con `{"endpoint": "stores"}` para correr solo uno).

- `Dockerfile` usa la imagen base oficial de Lambda para Python 3.13 (`public.ecr.aws/lambda/python:3.13`), que ya incluye el Runtime Interface Client — no hace falta instalar nada adicional para que Lambda pueda invocar el contenedor.
- `lambda_handler.py` es el punto de entrada: recibe el evento de Lambda, calcula el rango de fechas (ayer → hoy) y llama a `orchestrator.run()`.
- `requirements-prod.txt` contiene solo las dependencias necesarias en producción (más liviano que `requirements.txt`, que incluye herramientas de desarrollo).
- Las variables de entorno (`API_TOKEN`, `POSTGRES_*`, `SMTP_*`, etc.) se inyectan como variables de entorno de la función Lambda — nunca viajan dentro de la imagen.
- Los logs, en Lambda, van directo a CloudWatch (no se escribe nada en disco, excepto el JSON crudo que va a `/tmp`).

---

## Decisiones de diseño importantes

| Decisión | Elección | Por qué |
|---|---|---|
| Estrategia de carga | `INSERT ON CONFLICT DO NOTHING` | Permite re-correr el pipeline sin duplicar datos |
| Relaciones entre tablas | FK lógicos, sin restricción física (excepto `result_alternatives`) | Las ventanas de extracción pueden diferir entre endpoints |
| Guardado del JSON crudo | Un archivo por corrida, en disco (o `/tmp` en Lambda) | Auditoría completa, se puede reprocesar sin llamar a la API otra vez |
| Formato de fecha de entrada | `DD/MM/YYYY` | Más natural para el equipo que opera el pipeline |
| Auditoría y notificación | Nunca lanzan excepciones, son "fire and forget" | Un fallo al registrar o notificar no debe tumbar el pipeline principal |

---

## Esquema de base de datos

Las tablas de negocio viven en el esquema `frogmi`. La auditoría de ejecuciones vive en un esquema separado, `etl_execution_aws`, compartido potencialmente con otros ETLs.

| Tabla | Llave primaria |
|---|---|
| `frogmi.stores` | `id` (UUID) |
| `frogmi.users` | `id` (UUID) |
| `frogmi.store_beat_events` | `id` (UUID) |
| `frogmi.store_beat_results` | `id` (UUID) |
| `frogmi.result_alternatives` | `(result_id, alternative_id)` |
| `etl_execution_aws.etl_frogmi` | sin PK física — unicidad la garantiza el código (`execution_id` + endpoint) |

Scripts de creación de tablas de negocio: `sql/`. DDL de la tabla de auditoría: `app/sql/ddl_etl_frogmi.sql` (se ejecuta manualmente, el pipeline no tiene permisos de DDL).

---

## Licencia

Proyecto interno — Lazarza. No es de distribución pública.
