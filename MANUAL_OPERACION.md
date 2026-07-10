# Manual de operación — ETL Frogmi

Guía para la persona que reciba este proyecto: cómo está armado, cómo se prueba, y qué hacer cuando algo se rompe. Complementa al [README.md](README.md) (que explica *qué* hace el proyecto) — este documento se enfoca en *cómo operarlo y mantenerlo*.

---

## 1. Cómo está conectado todo (resumen operativo)

```
EventBridge (regla mensual)
        │
        ▼
AWS Lambda (contenedor Docker)
        │
        ▼
lambda_handler.handler(event, context)
        │  calcula date_from=ayer, date_to=hoy
        │  lee event["endpoint"] si viene (opcional)
        ▼
app/orchestrator.py → run(date_from, date_to, endpoint)
        │  valida fechas, crea execution_id, abre engine PostgreSQL
        ▼
app/pipelines/{stores,users,events,results}.py → run_*(execution_id, ..., engine)
        │  cada uno: Extract → Raw Storage → Transform → Load → record_execution
        ▼
   ┌────┴─────┐
   │           │
PostgreSQL   etl_execution_aws.etl_frogmi (auditoría)
(schema frogmi)     │
   │           └── si status="error" → app/notify/email_notifier.py (correo)
   ▼
Power BI
```

**Piezas que NO están en la ruta de Lambda** (son herramientas de desarrollo, no se ejecutan en producción):
- El bloque `if __name__ == "__main__":` al final de `app/orchestrator.py` — es un script de backfill manual, hardcodea una fecha de inicio y corre localmente en bloques de 5 días.
- `app/data_access/test_db.py` — script de diagnóstico para probar la conexión a PostgreSQL a mano.
- `app/transform_and_load.py` — permite re-correr transform+load a partir de un JSON crudo ya guardado, sin volver a llamar a la API.
- `app/data_access/common/sql_repository.py` (`DialectSQLRepository`, `PipelineRepository`) — capa genérica de acceso a SQL, construida pero no conectada a ningún pipeline actual. Si en el futuro alguien la usa, debe apuntar a un directorio de archivos `.sql` que hoy no existe dentro de `app/`.

---

## 2. Variables de entorno — lista completa

| Variable | Usada en | Obligatoria | Notas |
|---|---|---|---|
| `BASE_URL` | `extract/frogmi_client.py` | Sí | `https://neo.frogmi.com` |
| `API_TOKEN` | `extract/frogmi_client.py` | Sí | Se lee al importar el módulo — si falta, el proceso truena inmediatamente con `KeyError` |
| `UUID_COMPANY` | `extract/frogmi_client.py` | Sí | Header `X-Company-UUID` |
| `PER_PAGE` | `extract/frogmi_client.py` | No | Default `100` |
| `REQUEST_TIMEOUT_SECONDS` | `extract/frogmi_client.py` | No | Default `30` |
| `MAX_RETRIES` | `extract/frogmi_client.py` | No | Default `3` |
| `POSTGRES_HOST` | `data_access/postgres_config.py` | Sí | — |
| `POSTGRES_PORT` | `data_access/postgres_config.py` | Sí | Típicamente `5432` |
| `POSTGRES_DATABASE` | `data_access/postgres_config.py` | Sí | — |
| `POSTGRES_USER` | `data_access/postgres_config.py` | Sí | — |
| `POSTGRES_PASSWORD` | `data_access/postgres_config.py` | Sí | — |
| `SMTP_HOST` | `notify/email_notifier.py` | Solo si falla el pipeline | Se lee en el momento del envío, no al importar |
| `SMTP_PORT` | `notify/email_notifier.py` | No | Default `587` |
| `SMTP_USER` / `SMTP_PASSWORD` | `notify/email_notifier.py` | Solo si falla el pipeline | — |
| `EMAIL_FROM` | `notify/email_notifier.py` | Solo si falla el pipeline | Formato `"Nombre <correo@dominio.com>"` |
| `EMAIL_TO` | `notify/email_notifier.py` | Solo si falla el pipeline | Lista separada por comas |
| `AWS_LAMBDA_FUNCTION_NAME` | `log_config.py`, `extract/raw_storage.py`, `transform/transformer.py` | La inyecta AWS automáticamente | Se usa para detectar si el proceso corre dentro de Lambda y cambiar rutas de escritura a `/tmp` |

> **Ojo:** `CLAUDE.md` (documentación de convenciones del proyecto) todavía menciona `DB_HOST`/`DB_USER`/etc. Los nombres reales que lee el código son `POSTGRES_*` — usa la tabla de arriba como fuente de verdad, no el nombre corto.

Local: crear `.env` en la raíz con todas las variables de arriba. En Lambda: configurarlas como variables de entorno de la función (o via Secrets Manager + una capa que las inyecte) — nunca metidas en la imagen Docker.

---

## 3. Cómo probar el proyecto

### 3.1 Prueba de conexión a base de datos (sin tocar la API de Frogmi)

```bash
python app/data_access/test_db.py
```

Verifica: conexión al Engine, versión del servidor, base de datos actual, lista de schemas y tablas visibles. Útil para diagnosticar problemas de red/credenciales sin gastar cuota de la API.

### 3.2 Corrida completa, un solo endpoint

```bash
python app/orchestrator.py 01/06/2026 --endpoint stores
```

Revisa en consola/log:
- `ETL start | execution_id=... | period=... | endpoint=stores`
- `stores | extracted=N | loaded=N`
- `ETL done | stores only ----------------------`

Después, confirma en base de datos:
```sql
SELECT * FROM etl_execution_aws.etl_frogmi
WHERE execution_type = 'stores'
ORDER BY start_time DESC LIMIT 1;
```
El `status` debe ser `success` (o `empty` si la API no trajo nada ese periodo).

### 3.3 Corrida completa, los 4 endpoints

```bash
python app/orchestrator.py 01/06/2026 22/06/2026
```

Corre `stores → users → events → results` en orden. Si uno falla, los demás igual se ejecutan; al final se imprime `ETL done | failures in: <lista>` o `ETL done | all endpoints`.

### 3.4 Probar el flujo de fallo (sin romper nada real)

La forma más segura de ver el correo de alerta funcionando es:
1. Poner temporalmente una `POSTGRES_PASSWORD` incorrecta en `.env`.
2. Correr `python app/orchestrator.py 01/06/2026 --endpoint stores`.
3. Debe fallar en el `load`, registrar `status=error` en la tabla de auditoría, y — si `SMTP_*`/`EMAIL_*` están bien configurados — llegar un correo con la traza completa.
4. Revertir la contraseña.

### 3.5 Re-procesar sin volver a llamar a la API

Si ya existe un JSON crudo guardado (`raw_data/<endpoint>/<fecha>/<execution_id>.json`), se puede re-transformar y re-cargar sin gastar cuota de la API usando `app/transform_and_load.py` (revisar el `main()` del archivo para los parámetros que espera — toma la ruta del JSON guardado).

### 3.6 Probar el contenedor Docker localmente (antes de subir a Lambda)

```bash
docker build -t etl-frogmi .
docker run --rm -p 9000:8080 \
  --env-file .env \
  etl-frogmi

# En otra terminal, simula una invocación de Lambda:
curl -XPOST "http://localhost:9000/2015-03-31/functions/function/invocations" \
  -d '{"endpoint": "stores"}'
```

Esto usa el Runtime Interface Emulator que trae la imagen base de Lambda. Si la respuesta es `{"status": "ok", ...}` y en los logs del contenedor se ve la corrida completa, el empaquetado está listo.

---

## 4. Diagnóstico de fallas comunes

| Síntoma | Causa probable | Dónde revisar |
|---|---|---|
| `KeyError: 'API_TOKEN'` al arrancar | Falta variable de entorno obligatoria | `.env` local o variables de entorno de la función Lambda |
| Proceso se detiene con `SystemExit` sin traza clara | `validate_period()` rechazó el rango de fechas (más de 90 días, fecha futura, `date_from > date_to`) | `app/date_utils.py` — esto pasa siempre que se invoque con fechas manuales fuera de rango; el flujo automático (`ayer → hoy`) nunca cae aquí |
| `status=error` en auditoría, capa `Extract` | Token vencido, API caída, límite de rate excedido | Correo de alerta trae el JSON crudo más reciente en `raw_data/<endpoint>/<fecha>/` para inspección |
| `status=error`, capa `Load` | Cambio de esquema en la API (columna nueva/faltante), permisos de BD insuficientes | Revisar `app/transform/transformer.py` para el endpoint afectado y la definición de la tabla en `sql/` |
| No llega correo de alerta pese a que hubo un error | Variables `SMTP_*`/`EMAIL_*` mal configuradas, o el envío mismo falló | `email_notifier.send_failure_email` nunca tumba el pipeline — revisar el log local/CloudWatch por la línea `_handle_failure | email delivery failed: ...` |
| No se escribe la fila de auditoría | Tabla `etl_execution_aws.etl_frogmi` no existe todavía, o el engine es `None` | `record_execution` nunca lanza excepción — revisar el log por `execution_tracker | failed to record audit row: ...` o `no engine available` |
| Lambda corre pero no procesa nada | El evento manual no trae `endpoint` válido, o simplemente es la ventana automática ayer→hoy y la API no tuvo actividad ese día (`status=empty`, no es un bug) | Revisar la tabla de auditoría antes de asumir que algo está roto |

---

## 5. Ciclo de vida de una corrida (para depurar paso a paso)

1. **Extract**: `fetch_all()` pagina la API. Si algo revienta aquí, la excepción es típicamente `FrogmiAPIError`.
2. **Raw Storage**: se guarda el JSON exacto recibido, pase lo que pase después. Esto significa que si falla el `transform`, siempre queda el crudo para reprocesar.
3. **Transform**: convierte a `DataFrame`. Errores típicos: columna esperada que ya no viene en la respuesta, tipo de dato que cambió.
4. **Load**: `INSERT ... ON CONFLICT DO NOTHING` — nunca duplica. Si la tabla no tiene la columna correcta, revienta aquí.
5. **record_execution**: siempre corre, gane o pierda el paso anterior — está en el `finally` del pipeline de cada endpoint.
6. **send_failure_email**: solo si el paso 5 registró `status=error`.

---

## 6. Checklist antes de tocar producción

- [ ] `.env` local tiene todas las variables de la sección 2, apuntando al ambiente correcto (no mezclar credenciales de prueba con las de producción).
- [ ] `python app/data_access/test_db.py` conecta sin errores.
- [ ] Corrida de prueba con `--endpoint stores` en un rango de fechas corto (1-2 días) antes de correr el histórico completo.
- [ ] Confirmar que la tabla `etl_execution_aws.etl_frogmi` ya existe en el ambiente destino (ver `app/sql/ddl_etl_frogmi.sql` — hay que ejecutarlo manualmente, el pipeline no crea tablas).
- [ ] Revisar la sección 7 (Docker/Lambda) si se va a desplegar una imagen nueva.

---

## 7. Notas de arquitectura para quien continúe el proyecto

- **Nunca lanzar desde `record_execution` ni desde `send_failure_email`.** Son efectos secundarios — su única responsabilidad es informar, no bloquear el pipeline principal. Si se agregan más side-effects (Slack, métricas, etc.), seguir el mismo patrón: try/except interno, log, nunca `raise`.
- **`execution_id`** identifica una corrida completa (los 4 endpoints comparten el mismo). El campo `execution_id` guardado en la tabla de auditoría es `{execution_id}_{endpoint}` para que cada fila sea identificable individualmente, ya que la tabla no tiene restricción de unicidad física.
- **Detección de Lambda duplicada**: hoy `raw_storage.py` y `transformer.py` cada uno revisa `AWS_LAMBDA_FUNCTION_NAME` por su cuenta para decidir si escribe en `/tmp` o en disco local. Si se agrega un tercer módulo con la misma necesidad, vale la pena centralizar esa detección en una sola función compartida.
- **`sql_repository.py`** es código muerto hoy (no lo llama nada del pipeline activo). Decidir si se retoma para validaciones futuras o se elimina — mantenerlo sin uso solo genera confusión para quien llegue nuevo.
