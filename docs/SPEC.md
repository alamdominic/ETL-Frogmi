# ETL Base — Spec Driven Development

> Plantilla genérica para construir un ETL nuevo desde cero. No depende de ningún proyecto, dominio de negocio ni fuente de datos específica — describe la arquitectura, los módulos y los contratos que cualquier ETL de este patrón debe implementar.

---

## 0. Primer paso: elegir variante de extracción

Antes de escribir código, el agente debe preguntar al usuario **qué variante de extracción** aplica a este ETL nuevo:

| Variante | Cuándo usarla | Fuente de datos |
|---|---|---|
| **A — Excel / SharePoint** | La fuente de verdad es un archivo Excel que vive en SharePoint Online y se actualiza operativamente | Microsoft Graph API → descarga de `.xlsx` |
| **B — API REST** | La fuente de verdad es un sistema con API propia (SaaS, ERP, CRM, etc.) | Llamadas HTTP paginadas a un servicio externo |

Ambas variantes comparten **exactamente la misma columna vertebral**: transformación, carga idempotente en PostgreSQL, registro de auditoría por ejecución, y correo de alerta solo si algo falla. Lo único que cambia entre variante A y B es la capa de **extracción** (cómo se obtienen los datos crudos) — todo lo demás (secciones 2 a 8 de este documento) es idéntico sin importar la variante elegida.

> **Regla para el agente:** una vez que el usuario elige la variante, usa la sección 9 (Excel/SharePoint) o la sección 10 (API REST) para construir la capa de extracción, y las secciones 2-8 para todo lo demás. No mezcles ambas variantes en el mismo proyecto salvo que el usuario lo pida explícitamente (un ETL puede tener más de una fuente).

---

## 1. Propósito del sistema

Pipeline ETL diseñado para ejecutarse como contenedor **Docker** sobre **AWS Lambda**, disparado por una regla de **EventBridge** en un horario fijo (diario, semanal o mensual según el negocio). Cada corrida:

1. Extrae datos crudos de la fuente (Excel/SharePoint o API REST — según variante).
2. Los transforma en tablas limpias listas para carga.
3. Los inserta en PostgreSQL de forma **idempotente** (re-correr nunca duplica filas).
4. Registra **una fila de auditoría por corrida** en una tabla de tracking, pase lo que pase.
5. Envía un **correo de alerta solo si algo falló** — nunca notifica en corridas exitosas.

**Problema que resuelve:** automatizar una carga de datos recurrente sin depender de que una persona la ejecute a mano, con trazabilidad completa de cada corrida y aviso inmediato cuando algo se rompe.

---

## 2. Stack y dependencias comunes

| Tecnología | Rol |
|---|---|
| Python 3.13 | Runtime (imagen base de Lambda) |
| `pandas` | Manipulación de DataFrames |
| `SQLAlchemy` 2.0 | Engine de conexión a PostgreSQL |
| `psycopg2-binary` | Driver PostgreSQL |
| `python-dotenv` | Carga de variables de entorno desde `.env` |
| `requests` | Cliente HTTP (variante B; también usado por variante A para llamar Graph API) |

**Dependencias adicionales solo para variante A (Excel/SharePoint):**

| Tecnología | Rol |
|---|---|
| `msal` | Autenticación contra Azure Entra ID (flujo `client_credentials`) |
| `openpyxl` | Lectura de archivos `.xlsx` |

**Imagen Docker base:** `public.ecr.aws/lambda/python:3.13` (ya incluye el Lambda Runtime Interface Client — no requiere paquetes adicionales para ser invocable).

> Mantén dos archivos de requerimientos: `requirements.txt` (todo, incluye herramientas de desarrollo) y `requirements-prod.txt` (solo lo que realmente importa el código — es lo que se instala dentro de la imagen).

---

## 3. Estructura de archivos (genérica)

```
etl_<nombre>/
├── lambda_handler.py            # Entry point de AWS Lambda
├── Dockerfile                   # Imagen para ECR/Lambda
├── .dockerignore                 # Excluye .env, docs, dev tools de la imagen
├── requirements.txt              # Dependencias completas (dev incluido)
├── requirements-prod.txt         # Dependencias mínimas de producción
├── .env                          # Variables de entorno — nunca se sube ni viaja en la imagen
└── app/
    ├── __init__.py
    ├── orchestrator.py           # Punto de entrada del pipeline — arma execution_id, corre todo, siempre audita
    ├── log_config.py             # setup_logging() — stdout en Lambda, archivo rotativo en local
    ├── exceptions.py             # Jerarquía de excepciones propia del ETL
    │
    ├── extract/                  # === Capa de extracción — varía según variante (ver sección 9 o 10) ===
    │   ├── __init__.py
    │   └── ...                   # módulos específicos de la variante elegida
    │
    ├── transform/
    │   ├── __init__.py
    │   ├── transformer.py        # Normaliza el crudo (Excel o JSON de API) en DataFrames limpios
    │   └── exceptions.py
    │
    ├── load/
    │   ├── __init__.py
    │   ├── loader.py             # Inserta en PostgreSQL, estrategia idempotente
    │   └── exceptions.py
    │
    ├── data_access/
    │   ├── __init__.py
    │   ├── engine.py              # build_engine() — única fuente de verdad del Engine de SQLAlchemy
    │   ├── postgres_config.py     # Lee POSTGRES_HOST/PORT/USER/PASSWORD/DATABASE
    │   ├── execution_tracker.py   # record_execution() — inserta la fila de auditoría, nunca lanza excepción
    │   └── config/sql_config.py   # Carga .env y helper _require() para variables obligatorias
    │
    ├── notify/
    │   ├── __init__.py
    │   └── email_notifier.py     # send_failure_email() — solo se llama si status="error"
    │
    └── docs/
        └── SPEC.md                # Este documento (o una copia adaptada al ETL concreto)
```

**Piezas que cambian según la variante elegida:** solo el contenido de `app/extract/`. El resto de la estructura es idéntica en los dos caminos.

---

## 4. Variables de entorno comunes (independientes de la variante)

Todas se cargan con `load_dotenv()`. En Lambda las provee el entorno de la función; en local, un archivo `.env` en la raíz.

### 4.1 Base de datos (PostgreSQL / RDS)

| Variable | Requerida | Default | Descripción |
|---|---|---|---|
| `POSTGRES_HOST` | Sí | — | Host del servidor PostgreSQL |
| `POSTGRES_PORT` | Sí | `5432` | Puerto PostgreSQL |
| `POSTGRES_DATABASE` | Sí | — | Nombre de la base de datos |
| `POSTGRES_USER` | Sí | — | Usuario de conexión |
| `POSTGRES_PASSWORD` | Sí | — | Contraseña |

### 4.2 Auditoría de ejecuciones

| Variable | Requerida | Descripción |
|---|---|---|
| `ETL_TRACKING_TABLE` | No (puede ir hardcodeado como constante en `execution_tracker.py`) | Tabla de auditoría con schema completo, e.g. `etl_execution_aws.etl_<nombre>` |

### 4.3 Email (SMTP) — solo se usa si hay fallo

| Variable | Requerida | Descripción |
|---|---|---|
| `SMTP_HOST` | Sí (si se quiere alerta por correo) | Servidor SMTP |
| `SMTP_PORT` | No | Default `587` (STARTTLS) |
| `SMTP_USER` | Sí (si se quiere alerta por correo) | Usuario de autenticación SMTP |
| `SMTP_PASSWORD` | Sí (si se quiere alerta por correo) | Contraseña SMTP |
| `EMAIL_FROM` | Sí (si se quiere alerta por correo) | Dirección remitente, e.g. `"ETL Nombre <etl@dominio.com>"` |
| `EMAIL_TO` | Sí (si se quiere alerta por correo) | Destinatario(s) separados por coma |

> Si las variables SMTP no están configuradas, el ETL igual corre — el envío de correo solo se intenta cuando hay un error, y si falla el envío, se loggea y se ignora (nunca tumba el pipeline).

Las variables específicas de cada variante de extracción están en la sección 9.2 (Excel/SharePoint) o 10.2 (API REST).

---

## 5. Flujo end-to-end (genérico, ambas variantes)

```
EventBridge (regla programada)
        │
        ▼
AWS Lambda (contenedor Docker)
        │
        ▼
lambda_handler.handler(event, context)
        │  arma el rango de fechas o parámetros del evento
        ▼
app/orchestrator.py → run(...)
        │  valida entrada, crea execution_id único, abre engine PostgreSQL
        │
        ├─ 1. Extract   → módulo de app/extract/ (variante A o B)
        │                 descarga los datos crudos de la fuente
        │
        ├─ 2. Raw Save  → persiste el crudo exacto recibido (JSON o Excel)
        │                 antes de transformar nada — permite reprocesar sin
        │                 volver a golpear la fuente si algo falla después
        │
        ├─ 3. Transform → app/transform/transformer.py
        │                 normaliza a DataFrame limpio, valida columnas obligatorias
        │
        ├─ 4. Load      → app/load/loader.py
        │                 INSERT ... ON CONFLICT DO NOTHING (idempotente)
        │
        └─ finally (siempre corre, falle o no falle lo anterior):
               1. record_execution(...)     → tabla de auditoría (nunca lanza excepción)
               2. si status == "error":
                     send_failure_email(...) → correo con capa que falló + traceback
                     (tampoco lanza excepción si el envío falla)
```

**Regla de oro:** los pasos 1-4 pueden fallar y deben propagar la excepción hacia arriba (para que el orquestador la capture). Los pasos de auditoría y notificación **nunca** deben lanzar — son efectos secundarios, no pueden ser un punto único de falla.

---

## 6. Especificación de módulos comunes

### 6.1 `lambda_handler.py`

**Responsabilidad:** puente entre el runtime de Lambda y `orchestrator.run()`.

**Contrato de entrada:** `event` (dict — payload de EventBridge, normalmente vacío en corridas programadas; puede traer parámetros opcionales para correr manualmente un subconjunto), `context` (objeto de Lambda, generalmente no se usa).

**Contrato de salida:**
```python
{
    "status": "ok",
    # + cualquier metadato útil para quien invoque manualmente (fechas procesadas, endpoint corrido, etc.)
}
```

**Detección de entorno Lambda:** todo módulo que necesite comportarse distinto en Lambda (rutas de escritura, logging) debe revisar la variable de entorno `AWS_LAMBDA_FUNCTION_NAME` — está presente automáticamente en Lambda y ausente en local.

---

### 6.2 `app/orchestrator.py`

**Responsabilidad única:** recibir los parámetros de la corrida, generar un `execution_id` único (`str(uuid.uuid4())`), abrir el `Engine` de base de datos, y coordinar extracción → guardado crudo → transformación → carga → auditoría → notificación.

**Debe garantizar:**
- El `Engine` se cierra siempre en un bloque `finally` (`engine.dispose()`), incluso si algo falla.
- Si el ETL procesa varias "unidades" independientes en una sola corrida (ej. varios endpoints, varias tablas), una unidad que falla **no debe bloquear** a las demás — captura la excepción por unidad, la registra, y continúa con la siguiente.
- Cada unidad procesada llama a `record_execution(...)` en su propio bloque `finally`.

---

### 6.3 `app/transform/transformer.py`

**Responsabilidad:** convertir el dato crudo (JSON anidado o DataFrame de Excel, según la variante) en un DataFrame limpio y listo para cargar.

**Transformaciones típicas a aplicar:**
- Normalizar nombres de columnas (`strip`, minúsculas, sin espacios).
- Limpiar campos de texto (`strip`, colapsar espacios múltiples).
- Convertir fechas a un formato único y sin ambigüedad de zona horaria.
- Validar que las columnas obligatorias existan — si falta una, lanzar una excepción de transformación específica (no una genérica).
- Si la fuente puede traer columnas que no existen en la tabla destino, decidir explícitamente: ¿se dropean con warning, o es un error fatal? (Depende del negocio — documentarlo como decisión de diseño.)

---

### 6.4 `app/load/loader.py`

**Responsabilidad:** insertar el DataFrame transformado en PostgreSQL de forma idempotente.

**Estrategia recomendada:** `INSERT ... ON CONFLICT DO NOTHING` sobre la llave primaria o de negocio de la tabla destino. Alternativa para volúmenes grandes: `COPY` a una tabla temporal (`CREATE TEMP TABLE ... ON COMMIT DROP`) seguido de `INSERT ... ON CONFLICT DO NOTHING` desde la temporal — evita mandar cientos de miles de `INSERT` individuales.

**Debe garantizar:**
- Cada carga ocurre en su propia transacción (`engine.begin()`) — si algo falla a mitad, se revierte solo, no arrastra a otras cargas de la misma corrida.
- Retorna el número de filas efectivamente insertadas (no cuenta los duplicados ignorados por `ON CONFLICT`).

---

### 6.5 `app/data_access/engine.py`

**Función:** `build_engine() -> Engine`

**Responsabilidad:** única fuente de verdad para crear el `Engine` de SQLAlchemy. Construye la connection string `postgresql+psycopg2://user:password@host:port/database` a partir de `PostgreSQLConfig`, con timeout de conexión razonable (~10s).

---

### 6.6 `app/data_access/execution_tracker.py`

**Función:** `record_execution(engine, execution_id, unit_name, status, start_time, end_time, records_extracted=0, records_loaded=0, records_rejected=0, source_file=None, error_message=None, error_stacktrace=None, request_id=None) -> None`

**Responsabilidad:** insertar una fila de auditoría por cada unidad procesada en cada corrida.

**Reglas no negociables (idénticas sin importar la variante de extracción):**
1. **Nunca lanza excepción.** Si falla el INSERT (BD caída, columna faltante, `engine is None`), loguea el error y retorna — el pipeline principal no debe caerse por un fallo de auditoría.
2. `status` es uno de `"success"`, `"empty"` (la fuente no trajo datos — resultado válido, no un error) o `"error"`.
3. `duration_seconds` se calcula como `(end_time - start_time).total_seconds()`.
4. El nombre de la tabla destino (`schema.tabla`) vive como constante en el módulo, fácil de cambiar al reutilizar el patrón.

**Tabla destino:** ver DDL de referencia en la sección 7.

---

### 6.7 `app/notify/email_notifier.py`

**Función:** `send_failure_email(exc, execution_id, unit_name, start_time, end_time) -> None`

**Responsabilidad:** armar y enviar un correo HTML (+ texto plano como fallback) cuando una unidad termina en `status="error"`.

**Contenido recomendado del correo:**
- Severidad (ej. crítico si es fallo de conexión a BD, alto si es fallo de pipeline genérico, medio si es advertencia).
- En qué capa ocurrió el fallo (extracción, transformación, carga, base de datos, notificación) — se puede inferir de la jerarquía de excepciones (`app/exceptions.py`) o de un mapeo tipo-de-excepción → capa.
- Mensaje de la excepción y traceback completo (truncado a un tamaño razonable, ej. últimos 3000 caracteres, para no generar correos gigantes).
- Lista de acciones sugeridas según la capa que falló (ej. "verificar el token de la API", "revisar permisos de escritura en la BD").
- `execution_id` para poder correlacionar con la fila de auditoría.

**Reglas no negociables:**
1. **Nunca lanza excepción** — igual que `execution_tracker`, es un efecto secundario, no un punto de falla.
2. Lee las credenciales SMTP desde variables de entorno **en el momento del envío**, no al importar el módulo — así una rotación de secretos no requiere reiniciar el contenedor.
3. Solo se invoca cuando `status == "error"`. Nunca se envía un correo de "todo salió bien" — genera ruido operativo innecesario.

---

### 6.8 `app/exceptions.py`

**Responsabilidad:** jerarquía de excepciones propia del ETL, para poder distinguir en qué capa ocurrió un fallo sin tener que parsear el mensaje de texto.

**Jerarquía mínima recomendada:**
```
ETLError (base, tiene atributo .stage)
├── ExtractionError       — falló la extracción de la fuente
├── TransformError        — falló la normalización de datos
│   ├── MissingColumnError
│   └── TypeCastError
├── LoadError             — falló la inserción en BD
│   └── UpsertError
├── DatabaseError
│   └── DatabaseConnectionError
└── NotificationError     — falló el envío de correo (nunca debe interrumpir el pipeline)
```

---

## 7. DDL de referencia — tabla de auditoría

Ejecutar manualmente contra la base de datos destino (el ETL no tiene permisos de DDL, solo de `INSERT`/`SELECT`/`UPDATE`):

```sql
CREATE SCHEMA IF NOT EXISTS etl_execution_aws;

CREATE TABLE IF NOT EXISTS etl_execution_aws.etl_<nombre> (
    execution_id VARCHAR(50),
    etl_version VARCHAR(50),
    execution_type VARCHAR(20),
    source_file TEXT,
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ,
    duration_seconds INTEGER,
    records_extracted INTEGER NOT NULL DEFAULT 0,
    records_loaded INTEGER NOT NULL DEFAULT 0,
    records_rejected INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(30) NOT NULL,
    error_message TEXT,
    error_stacktrace TEXT,
    request_id VARCHAR(100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

GRANT SELECT, INSERT, UPDATE
    ON TABLE etl_execution_aws.etl_<nombre> TO <rol_de_la_aplicacion>;

CREATE INDEX IF NOT EXISTS idx_etl_<nombre>_start_time
    ON etl_execution_aws.etl_<nombre> (start_time DESC);
```

- `execution_id` no lleva `PRIMARY KEY` físico — si se necesita una fila por unidad dentro de la misma corrida, componer el valor como `f"{execution_id}_{unit_name}"` desde el código.
- Un solo schema `etl_execution_aws` puede alojar la tabla de auditoría de **varios ETLs** distintos — cada uno con su propia tabla (`etl_<nombre_a>`, `etl_<nombre_b>`, ...) para no mezclar auditorías.

---

## 8. Dockerfile y despliegue (genérico)

```dockerfile
FROM public.ecr.aws/lambda/python:3.13

# Instalar dependencias antes de copiar el código — reutiliza cache de capas
COPY requirements-prod.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r requirements-prod.txt

# Código de la aplicación
COPY app/ ${LAMBDA_TASK_ROOT}/app/
COPY lambda_handler.py ${LAMBDA_TASK_ROOT}/

CMD ["lambda_handler.handler"]
```

**Reglas:**
- Las credenciales (`.env`) nunca se copian a la imagen — se excluyen vía `.dockerignore` y se inyectan como variables de entorno de la función Lambda.
- El único directorio con permisos de escritura dentro de Lambda es `/tmp` — cualquier archivo temporal (Excel descargado, JSON crudo) debe escribirse ahí cuando `AWS_LAMBDA_FUNCTION_NAME` esté presente.
- Para los comandos exactos de creación de rol IAM, repositorio ECR, build/push de la imagen, función Lambda y schedule de EventBridge, usar la guía genérica de despliegue (`docs/aws/Deploy_Docker_AWS.md`) — es agnóstica de proyecto y aplica igual a ambas variantes.

---

## 9. Variante A — Extracción desde Excel / SharePoint

Usar esta sección cuando la fuente de verdad es un archivo Excel gestionado operativamente en SharePoint Online.

### 9.1 Módulos de la capa de extracción

```
app/extract/
├── __init__.py
├── sharepoint_auth.py     # Autentica contra Azure Entra ID (MSAL, client_credentials)
├── sharepoint_client.py   # Descarga el archivo desde Microsoft Graph API
└── excel_reader.py        # Lee el Excel descargado → DataFrame
```

### 9.2 Variables de entorno específicas

| Variable | Requerida | Descripción |
|---|---|---|
| `SHAREPOINT_TENANT_ID` | Sí | ID de directorio (tenant) de Azure Entra ID |
| `SHAREPOINT_CLIENT_ID` | Sí | ID de aplicación (cliente) registrada en Entra ID |
| `SHAREPOINT_CLIENT_SECRET` | Sí | **Valor** del secreto de cliente (no el ID del secreto) |
| `SHAREPOINT_DRIVE_ID` | Sí | ID del drive en SharePoint donde vive el Excel |
| `SHAREPOINT_ITEM_ID` | Sí | ID del item (archivo Excel) dentro del drive |
| `EXCEL_LOCAL_PATH` | No | Ruta donde se guarda el Excel descargado — `/tmp/<archivo>.xlsx` en Lambda, ruta local en desarrollo |
| `EXCEL_SHEET` | No | Hoja a leer: índice entero (`0`-based) o nombre de hoja. Default `0` |
| `REQUIRED_COLUMNS` | No | Columnas obligatorias, separadas por coma |
| `SYNC_KEY` | Solo si la incrementalidad es por ID | Columna usada como clave incremental (debe ser numérica y monotónicamente creciente) |

### 9.3 `sharepoint_auth.py` — autenticación

**Función:** `get_access_token() -> str`

- Usa `msal.ConfidentialClientApplication` con flujo `client_credentials` (sin usuario interactivo).
- Scope: `["https://graph.microsoft.com/.default"]`.
- Si falta alguna variable de entorno requerida → excepción con la lista exacta de variables faltantes.
- Si la respuesta de Azure no incluye `access_token` → excepción con el `error_description` que devuelve Azure.

### 9.4 `sharepoint_client.py` — descarga

**Función:** `download_file() -> str` (retorna la ruta local donde quedó el archivo)

**Endpoint:**
```
GET https://graph.microsoft.com/v1.0/drives/{SHAREPOINT_DRIVE_ID}/items/{SHAREPOINT_ITEM_ID}/content
Authorization: Bearer {access_token}
```

**Reintentos HTTP recomendados:** `total=3`, `backoff_factor=1`, `status_forcelist=[429, 500, 502, 503, 504]`, solo método `GET`. Timeouts: connect=10s, read=120s.

**Escritura:** streaming por chunks (evita cargar el archivo entero en memoria). Crea el directorio destino si no existe.

**Ruta de destino (prioridad):**
1. `EXCEL_LOCAL_PATH` si está definida.
2. `/tmp/<archivo>.xlsx` si `AWS_LAMBDA_FUNCTION_NAME` está presente (entorno Lambda).
3. Una ruta local de desarrollo (ej. `app/extract/source_file.xlsx`).

### 9.5 `excel_reader.py` — lectura

**Función:** `read_excel(file_path: str) -> pd.DataFrame`

- Motor de lectura: siempre `engine="openpyxl"`.
- Selección de hoja según `EXCEL_SHEET` (índice entero o nombre).
- Si el archivo no existe → excepción explícita de "archivo no encontrado".
- Si el DataFrame resultante está vacío o sin columnas → listar las hojas disponibles con `openpyxl` y lanzar una excepción con ese diagnóstico (evita el "misterio" de una hoja vacía sin contexto).

### 9.6 Incrementalidad (si aplica)

Si la tabla destino crece por `SYNC_KEY` numérico creciente:
1. Antes de leer el Excel completo, consultar `MAX(sync_key)` en la tabla destino.
2. Filtrar el DataFrame para quedarse solo con filas donde `sync_key > último_valor`.
3. Si la tabla está vacía o no existe todavía, procesar todas las filas del Excel.

> Esta estrategia **no funciona** con claves UUID o alfanuméricas sin orden determinístico — en ese caso, usar una estrategia de deduplicación por `ON CONFLICT DO NOTHING` sobre la llave de negocio en vez de un filtro incremental por MAX.

---

## 10. Variante B — Extracción desde API REST

Usar esta sección cuando la fuente de verdad es un sistema con su propia API HTTP (SaaS, ERP, plataforma de terceros).

### 10.1 Módulos de la capa de extracción

```
app/extract/
├── __init__.py
├── api_client.py     # Arma URLs, pagina, autentica, reintenta con backoff
├── raw_storage.py     # Guarda el JSON crudo de cada corrida antes de transformar
└── exceptions.py      # Excepción específica de fallos de la API (ej. ApiError)
```

### 10.2 Variables de entorno específicas

| Variable | Requerida | Default | Descripción |
|---|---|---|---|
| `BASE_URL` | Sí | — | URL base de la API |
| `API_TOKEN` | Sí | — | Token de autenticación (Bearer) |
| `PER_PAGE` | No | `100` | Tamaño de página por request |
| `REQUEST_TIMEOUT_SECONDS` | No | `30` | Timeout por request |
| `MAX_RETRIES` | No | `3` | Reintentos ante error transitorio |

### 10.3 `api_client.py` — cliente HTTP

**Funciones:**

- `build_url(resource: str, date_from: str | None = None, date_to: str | None = None) -> str` — arma la URL de la primera página. Si el recurso requiere filtro de fecha, exigirlo aquí (fallar explícito si falta).
- `fetch_page(url: str) -> dict` — hace un GET, reintenta con backoff exponencial (`2 ** intento` segundos) ante códigos `{429, 500, 502, 503, 504}`, hasta `MAX_RETRIES` veces. Agota los reintentos → lanza una excepción propia (no la excepción cruda de `requests`).
- `fetch_all(initial_url: str) -> list[dict]` — sigue la paginación (por `links.next` o por cursor/`scroll_id`, según lo que exponga la API) hasta agotar las páginas. Espera un tiempo fijo entre páginas (ej. 1 segundo) para no saturar la API.
- `_headers()` — arma los headers de autenticación **en cada request**, nunca hardcodeados ni escritos en el código fuente.

**Dos estilos de paginación a soportar según el recurso:**
| Estilo | Cuándo se usa | Cómo avanza |
|---|---|---|
| Offset / `links.next` | Catálogos sin filtro de fecha (ej. listas maestras) | La respuesta trae la URL de la siguiente página |
| Cursor / `scroll_id` + filtro de fecha | Recursos transaccionales grandes (ej. eventos, transacciones) | La respuesta trae un cursor opaco; requiere rango de fechas obligatorio |

### 10.4 `raw_storage.py` — respaldo del crudo

**Función:** `save(resource: str, pages: list[dict], execution_id: str) -> Path`

- Guarda el JSON exacto recibido en `raw_data/<resource>/<fecha>/<execution_id>.json` (local) o `/tmp/raw_data/<resource>/<fecha>/<execution_id>.json` (Lambda — detecta `AWS_LAMBDA_FUNCTION_NAME`).
- Este respaldo permite reprocesar transform+load sin volver a golpear la API si algo falla después de la extracción.

### 10.5 Orden de procesamiento entre recursos

Si la API expone varios recursos con dependencias lógicas entre sí (ej. un recurso de "catálogo" del que dependen otros "transaccionales"), procesar primero los catálogos y después los que dependen de ellos — documentar el orden explícitamente como un diagrama de dependencias, igual que se hace con cualquier grafo de tareas.

---

## 11. Checklist para el agente antes de dar por completo el scaffold

- [ ] Se preguntó al usuario y se registró la variante elegida (A, B, o ambas).
- [ ] `app/extract/` contiene solo los módulos de la variante elegida (sección 9 o 10) — no mezclar ambas salvo pedido explícito.
- [ ] `app/data_access/execution_tracker.py` existe, nunca lanza excepción, y apunta a una tabla `etl_execution_aws.etl_<nombre>` real (DDL de la sección 7 ejecutado manualmente).
- [ ] `app/notify/email_notifier.py` existe, nunca lanza excepción, y solo se invoca cuando `status == "error"`.
- [ ] `app/orchestrator.py` cierra el `Engine` en un `finally`, y si procesa varias unidades, una falla no bloquea a las demás.
- [ ] `Dockerfile` usa la imagen base de Lambda para Python 3.13, copia `requirements-prod.txt` antes que el código (cache de capas), y no incluye `.env`.
- [ ] Variables de entorno documentadas en un `.env.example` (sin valores reales) para quien retome el proyecto.
