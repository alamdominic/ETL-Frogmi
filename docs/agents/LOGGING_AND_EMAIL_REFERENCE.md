# Guía genérica: módulo de auditoría (logs de ejecución en BD) + módulo de email de fallo

Patrón reusable para cualquier ETL. No depende de nombres de archivo de un proyecto específico —
describe QUÉ construir, CÓMO se compone, y CÓMO interactúa con el resto del pipeline.

---

## 1. Módulo de auditoría — inserta 1 registro por ejecución, SIEMPRE (éxito o fallo)

### Propósito

Dejar traza en BD de cada corrida del ETL: cuándo corrió, cuántos registros procesó/insertó/rechazó,
y si falló, por qué. Es el módulo de "logging estructurado en base de datos" — complementa (no reemplaza)
al logging de archivo/consola.

### Dónde vive en el flujo

Se llama desde el bloque `finally` del orquestador de pipeline (la función que corre el ETL de punta a
punta: leer fuente → validar → insertar). Al estar en `finally`, se ejecuta **sin importar si el `try`
tuvo éxito o lanzó excepción** — esto es lo que garantiza "siempre se loguea, falle o no falle".

```
orquestador_pipeline():
    try:
        ... leer fuente, validar, insertar ...
        exito = True
    except Exception as e:
        error_msg = str(e)
        error_trace = traceback.format_exc()
    finally:
        registrar_auditoria(...)   # <- SIEMPRE corre, aquí va la insercion de logs
        enviar_email_si_aplica(...)  # <- solo si hubo fallo (ver sección 2)
```

### Destino: schema y tabla

- Schema dedicado a auditoría etl_execution_aws
- Cada ETL puede tener **su propia tabla** dentro de ese schema (ej. `etl_execution_aws.etl_ventas`,
  `etl_execution_aws.etl_inventario`) para no mezclar auditorías de ETLs distintos, o compartir una
  tabla única si se agrega una columna `execution_type` que identifique el ETL.
- El nombre de tabla debe quedar como **constante en el módulo** (ej. `ETL_TRACKING_TABLE = "schema.tabla"`),
  fácil de cambiar al replicar el patrón en un ETL nuevo.

### Campos mínimos que la tabla de auditoría debe tener

| Campo               | Tipo sugerido | Qué representa                                    | Cómo se calcula                                          |
| ------------------- | ------------- | ------------------------------------------------- | -------------------------------------------------------- |
| `execution_id`      | VARCHAR (PK)  | Identificador único de la corrida                 | `f"{execution_type}_{start_time:%Y%m%d_%H%M%S}"`         |
| `etl_version`       | VARCHAR       | Versión del código del ETL                        | constante en el módulo, ej `"1.0.0"`                     |
| `execution_type`    | VARCHAR       | Qué ETL/proceso corrió                            | nombre lógico del ETL (ej `"etl_ventas"`)                |
| `source_file`       | VARCHAR       | Origen de datos procesado                         | ruta/nombre del archivo o fuente leída                   |
| `start_time`        | TIMESTAMP     | Inicio de la corrida                              | capturado al arrancar el pipeline                        |
| `end_time`          | TIMESTAMP     | Fin de la corrida                                 | capturado en el `finally`                                |
| `duration_seconds`  | INTEGER       | Duración total                                    | `(end_time - start_time).total_seconds()`                |
| `records_extracted` | INTEGER       | Filas leídas/candidatas a insertar                | conteo antes de insertar                                 |
| `records_loaded`    | INTEGER       | Filas realmente insertadas en BD                  | conteo después de insertar                               |
| `records_rejected`  | INTEGER       | Filas descartadas por inválidas                   | conteo de validación fallida                             |
| `status`            | VARCHAR       | `"success"` o `"error"`                           | según si el `try` completó sin excepción                 |
| `error_message`     | TEXT          | Motivo del fallo (o advertencia si hubo rechazos) | mensaje de la excepción, o resumen de rechazos           |
| `error_stacktrace`  | TEXT          | Traceback técnico completo                        | `traceback.format_exc()`, solo si hubo excepción         |
| `request_id`        | VARCHAR       | Id de invocación (Lambda request id, run id, etc) | opcional, útil para correlacionar con logs de plataforma |

Ajustar/agregar campos según necesidad (ej. `user_id` si el ETL lo dispara alguien, `environment` si
corre en varios ambientes), pero estos 14 cubren el caso general de trazabilidad.

### Cómo se compone el módulo (estructura interna)

1. **Constante de destino**: nombre completo `schema.tabla` de auditoría.
2. **Query de INSERT parametrizado** (usar placeholders `%(nombre)s` con psycopg2, o equivalente del
   driver usado — nunca concatenar strings, evita SQL injection).
3. **Función pública** `registrar_auditoria(...)` que recibe todos los datos de la corrida como
   parámetros explícitos (no lee env vars ni state global — recibe todo lo que necesita).
4. **Manejo de conexión**: abrir conexión/engine, ejecutar insert, commit, cerrar — todo envuelto en
   try/except propio.
5. **Regla de oro: esta función NUNCA debe relanzar excepciones.** Si falla el insert de auditoría
   (BD caída, columna faltante, etc.), se loguea el error a archivo/consola pero el pipeline principal
   no debe caerse por esto. Auditoría es un efecto secundario, no debe ser punto único de falla.
6. Si no hay conexión disponible (engine es `None`), loguear warning y salir sin insertar — mismo
   principio: nunca tumbar el proceso principal.

### Pseudocódigo de referencia

```python
def registrar_auditoria(execution_type, source_file, start_time, end_time,
                         records_extracted, records_loaded, records_rejected,
                         status, error_message=None, error_stacktrace=None,
                         request_id=None, etl_version="1.0.0"):
    execution_id = f"{execution_type}_{start_time:%Y%m%d_%H%M%S}"
    duration_seconds = int((end_time - start_time).total_seconds())
    params = {...}  # dict con todos los campos de la tabla

    try:
        engine = obtener_conexion_bd()
        if engine is None:
            log.warning("Sin engine BD, se omite auditoría")
            return
        with conexion, cursor:
            cursor.execute(INSERT_QUERY, params)
            conexion.commit()
    except Exception as e:
        log.error(f"Error al registrar auditoría: {e}")
        # NO relanzar
```

### SQL de referencia para crear la tabla

Este DDl el usuario debe de ejecutarlo, tu no tienes accesoa a DB, muy importante.
Ejemplo real (`app/sql/ddl_table.sql` de este proyecto) — ajustar nombre de schema/tabla y el rol
del GRANT al replicar:

```sql
CREATE TABLE IF NOT EXISTS etl_execution_aws.<etl_name> (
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
    ON TABLE etl_execution_aws.<etl_name> TO <user>;

CREATE INDEX IF NOT EXISTS idx_etl_cc_start_time
    ON etl_execution_aws.<etl_name> (start_time DESC);
```

Notas sobre esta versión real vs el modelo genérico de arriba:

- `execution_id` no lleva `PRIMARY KEY` explícito aquí — sin constraint de unicidad en BD, la
  deduplicación depende de que el código arme el id correctamente (`execution_type` + timestamp).
- Agrega `created_at` (default `CURRENT_TIMESTAMP`) para saber cuándo se insertó la fila de auditoría,
  separado de `start_time`/`end_time` de la corrida.
- Usa `TIMESTAMPTZ` en vez de `TIMESTAMP` — recomendable para no ambigüedad de zona horaria.
- `GRANT` explícito a un rol de aplicación (`ingdatos`) — ajustar al rol que usa la conexión del ETL.
- Índice en `start_time DESC` — útil para queries típicas de "últimas N ejecuciones".

---

## 2. Módulo de email — se envía SOLO cuando hay fallo o algo que revisar

### Regla de disparo

El email **no** es "notificación de éxito". Solo se envía si:

- hubo una excepción técnica o de validación de datos (`error_message` no vacío), o
- la corrida "tuvo éxito" pero excluyó registros inválidos (`invalid_records` no vacío)

```python
if enviar_email and (error_message or hay_registros_invalidos):
    enviar_reporte(...)
```

Si la corrida fue 100% limpia (sin errores, sin rechazos), **no se envía nada** — evita ruido de
notificaciones en cada corrida exitosa.

### Cómo se compone el módulo

1. **Función de envío genérica**: recibe `subject`, `body`, `recipient(s)`, `attachment_paths`, `is_html`.
   No decide contenido — solo transporta.
2. **Credenciales y config SMTP desde variables de entorno**: sender email/password, host, puerto.
   Nunca hardcodeadas en código.
3. **Soporte multi-destinatario**: recipient puede ser string separado por comas o lista.
4. **Adjuntos opcionales**: típicamente el log de la corrida y, si aplica, un CSV/archivo con el
   detalle de registros rechazados. Si un adjunto no existe en filesystem, se omite con warning —
   no debe romper el envío.
5. **Nunca relanza excepciones** — igual que auditoría: si el envío de correo falla (credenciales
   malas, SMTP caído), se loguea pero no tumba el pipeline.

### Construcción del contenido (subject/body) — tres casos típicos

| Caso                | Cuándo                                            | Tono sugerido                                                                            |
| ------------------- | ------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| Advertencia parcial | corrida completó pero excluyó registros inválidos | Email HTML, color ámbar/amarillo, detalla qué filas y por qué se rechazaron              |
| Fallo técnico       | excepción detuvo el pipeline                      | Texto plano o HTML rojo, incluye mensaje de error, sugiere revisar log adjunto           |
| Éxito (opcional)    | normalmente NO se envía (ver regla de disparo)    | Si se decide notificar éxito, mantenerlo fuera del flujo de fallo, como opción explícita |

### Parámetros a pasarle al módulo de envío

- `subject`: arma según el caso (ver tabla).
- `body`: texto plano para fallos técnicos; HTML para reportes de advertencia con detalle.
- `recipient`: lista de correos, normalmente configurable por variable de entorno del ETL.
- `attachment_paths`: log de la corrida + archivo de registros inválidos, filtrando los que no existan.
- `is_html`: bandera que indica al módulo si debe interpretar `body` como HTML o texto plano.

### Dónde resolver rutas de adjuntos (local vs contenedor/Lambda)

Si el ETL corre tanto local como en un entorno serverless con filesystem de solo lectura (tipo AWS
Lambda), detectar el entorno (ej. variable `AWS_LAMBDA_FUNCTION_NAME` presente) y escribir logs/CSVs
temporales en `/tmp` en ese caso, o en una carpeta local normal en desarrollo.

---

## 3. Cómo interactúan ambos módulos con el pipeline principal

```
inicio_pipeline
  │
  ├─ try:
  │     leer fuente → validar → insertar
  │     (captura: records_extracted, records_loaded, records_rejected, invalid_records)
  │
  ├─ except:
  │     captura error_message, error_stacktrace
  │
  └─ finally:
        1. registrar_auditoria(...)          # siempre — pase lo que pase arriba
        2. if error_message or invalid_records:
               enviar_email_reporte(...)      # solo si algo salió mal o hay que revisar
```

Puntos clave para el agente al construir esto en un ETL nuevo:

1. Auditoría va en `finally`, recibe todos los datos como parámetros explícitos, nunca lanza excepción.
2. Email va después de auditoría (o en paralelo), condicionado a que haya error o registros inválidos.
3. Ambos módulos son "fire and forget" respecto al flujo principal — su fallo interno no debe afectar
   el resultado ya determinado del pipeline (éxito/error ya se decidió en el `try/except`).
4. Definir constantes de destino (tabla de auditoría, remitente de correo) al inicio del módulo,
   fáciles de ajustar al replicar el patrón en otro ETL.
