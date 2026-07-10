# Despliegue de un ETL en AWS Lambda (Docker)

> Guía paso a paso, probada en producción. Ejecutar los pasos en orden — no saltarse ninguno.

---

## Índice

1. [Pre-requisitos](#1-pre-requisitos)
2. [Crear rol IAM](#2-crear-rol-iam)
3. [Declarar variables de sesión en PowerShell](#3-declarar-variables-de-sesión-en-powershell)
4. [Crear repositorio en ECR](#4-crear-repositorio-en-ecr)
5. [Autenticar Docker contra ECR](#5-autenticar-docker-contra-ecr)
6. [Build y push de la imagen Docker](#6-build-y-push-de-la-imagen-docker)
7. [Crear la función Lambda](#7-crear-la-función-lambda)
8. [Configurar variables de entorno en Lambda](#8-configurar-variables-de-entorno-en-lambda)
9. [Configurar VPC (si el RDS es privado)](#9-configurar-vpc-si-el-rds-es-privado)
10. [Probar manualmente](#10-probar-manualmente)
11. [Revisar logs en CloudWatch](#11-revisar-logs-en-cloudwatch)
12. [Crear schedule con EventBridge](#12-crear-schedule-con-eventbridge)
13. [Actualizar la imagen (deploys futuros)](#13-actualizar-la-imagen-deploys-futuros)
14. [Resumen de recursos creados](#14-resumen-de-recursos-creados)
15. [Errores comunes y soluciones](#15-errores-comunes-y-soluciones)

---

## 1. Pre-requisitos

### Herramientas requeridas

| Herramienta | Descarga | Verificar instalación |
|---|---|---|
| **Docker Desktop** | https://www.docker.com/products/docker-desktop/ | `docker --version` |
| **AWS CLI v2** | https://aws.amazon.com/cli/ | `aws --version` |

### Configurar AWS CLI

```powershell
aws configure
```

| Campo | Valor |
|---|---|
| `AWS Access Key ID` | Tu access key |
| `AWS Secret Access Key` | Tu secret key |
| `Default region name` | La región donde vas a desplegar (usa la **misma región en todo el proceso**) |
| `Default output format` | `json` |

**Verificar identidad:**

```powershell
aws sts get-caller-identity
```

Respuesta esperada: JSON con `Account`, `UserId`, `Arn`. Guarda el valor de `Account` — lo vas a necesitar en el siguiente paso.

---

## 2. Crear rol IAM

Esto solo se hace **una vez** por cuenta — el mismo rol se puede reutilizar en varios ETLs. Lambda necesita permisos para escribir logs en CloudWatch (y, si aplica, para conectarse a una VPC).

### Crear el rol (AWS Console)

Ruta: `IAM → Roles → Create role`

- **Trusted entity type:** `AWS service`
- **Use case:** `Lambda`
- Clic **Next**

### Adjuntar política

Busca y marca:

- ✅ `AWSLambdaBasicExecutionRole` — permite escribir logs en CloudWatch

Si Lambda va a conectarse a un RDS dentro de una VPC, agrega también:

- ✅ `AWSLambdaVPCAccessExecutionRole`

### Nombre del rol

Usa un nombre descriptivo, por ejemplo:

```
<nombre-de-tu-etl>-lambda-role
```

### Guardar el ARN

Después de crearlo, entra al rol y copia el ARN. Formato:

```
arn:aws:iam::<tu-account-id>:role/<nombre-de-tu-etl>-lambda-role
```

### Alternativa por CLI

```powershell
# Crear el trust policy
$TRUST = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

aws iam create-role `
  --role-name $ROLE_NAME `
  --assume-role-policy-document $TRUST

aws iam attach-role-policy `
  --role-name $ROLE_NAME `
  --policy-arn "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
```

> `$ROLE_NAME` se declara en el paso 3 — vuelve a este bloque después de declarar tus variables si vas a crear el rol por CLI.

---

## 3. Declarar variables de sesión en PowerShell

> Mantén esta terminal abierta durante todo el proceso. Si la cierras, tendrás que volver a declarar las variables.

Declara estas variables **antes de empezar**. Las vas a usar en todos los pasos siguientes.

```powershell
$ACCOUNT_ID = "<tu-account-id>"        # el mismo Account que devolvió aws sts get-caller-identity
$REGION     = "<tu-region>"            # ej. us-east-1, us-east-2 — la misma que configuraste con aws configure
$REPO_NAME  = "<nombre-de-tu-repositorio-ecr>"
$FUNCTION   = "<nombre-de-tu-funcion-lambda>"
$ECR_URI    = "$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com/$REPO_NAME"
$ROLE_NAME  = "<nombre-de-tu-etl>-lambda-role"
```

---

## 4. Crear repositorio en ECR

ECR almacena la imagen Docker que Lambda va a ejecutar.

```powershell
aws ecr create-repository `
  --repository-name $REPO_NAME `
  --region $REGION
```

Guarda el `repositoryUri` del output. Debe tener esta forma:

```
<tu-account-id>.dkr.ecr.<tu-region>.amazonaws.com/<nombre-de-tu-repositorio-ecr>
```

Debe coincidir con el `$ECR_URI` que ya declaraste en el paso 3.

---

## 5. Autenticar Docker contra ECR

**Prerequisito:** haber iniciado sesión en Docker Desktop.

Verificar identidad y región activas:

```powershell
aws sts get-caller-identity
aws configure get region
```

Login recomendado en PowerShell:

```powershell
$ECR_PASSWORD = aws ecr get-login-password --region $REGION
docker login --username AWS --password $ECR_PASSWORD "$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com"
```

Debe responder:

```text
Login Succeeded
```

> Si falla con `--password-stdin`, usa el login con variable de arriba — es la forma que consistentemente funciona en PowerShell.

---

## 6. Build y push de la imagen Docker

Ejecuta desde la **raíz del proyecto**:

```powershell
cd <ruta-a-tu-proyecto>
```

### 6.1 Build de la imagen

```powershell
docker buildx build `
  --no-cache `
  --pull `
  --platform linux/amd64 `
  --provenance=false `
  --sbom=false `
  --output=type=docker `
  -t "${REPO_NAME}:latest" .
```

> Primera vez: ~5-10 min (descarga la imagen base de Lambda + instala dependencias).

**Por qué este comando y no un `docker build` simple:**

| Flag | Motivo |
|---|---|
| `--platform linux/amd64` | Lambda corre en x86_64 Linux. En Windows ARM o Mac M1/M2, Docker construiría para la arquitectura local (ARM) y Lambda fallaría con `Exec format error`. |
| `--provenance=false` | Docker 23+ con buildx agrega automáticamente attestations de provenance al manifiesto. Esto genera un **OCI Image Index** (manifiesto multi-plataforma) en vez del Docker Manifest v2. ECR lo acepta pero Lambda no puede resolver cuál imagen usar → falla al crear/actualizar la función. |
| `--sbom=false` | Igual que `--provenance`: deshabilita el SBOM attestation que también crea un OCI Index wrapper. |
| `--output=type=docker` | Por defecto `buildx` **no** carga la imagen en el daemon local de Docker. Con este flag el resultado queda disponible para `docker tag` y `docker push` normales. Sin él, el tag `$REPO_NAME:latest` no existiría después del build. |
| `--no-cache` | Fuerza reconstrucción completa. Evita capas cacheadas obsoletas que pasen silenciosamente. |
| `--pull` | Descarga siempre la última versión de la imagen base. Sin esto podrías estar usando una base desactualizada del cache local. |

### 6.2 Verificar build

```powershell
docker images $REPO_NAME
```

### 6.3 Tag para ECR

```powershell
docker tag "${REPO_NAME}:latest" "${ECR_URI}:latest"
```

### 6.4 Push a ECR

```powershell
docker push "${ECR_URI}:latest"
```

### 6.5 Verificar que llegó

```powershell
aws ecr list-images --repository-name $REPO_NAME --region $REGION
```

Debe aparecer una imagen con tag `latest`.

---

## 7. Crear la función Lambda

```powershell
aws lambda create-function `
  --function-name $FUNCTION `
  --package-type Image `
  --code "ImageUri=${ECR_URI}:latest" `
  --role "arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}" `
  --region $REGION `
  --timeout 900 `
  --memory-size 1024
```

| Parámetro | Valor | Motivo |
|---|---|---|
| `--timeout` | `900` | 15 min (máximo permitido por Lambda). Un ETL con descarga + transformación + carga puede tardar. |
| `--memory-size` | `1024` | 1 GB. pandas/numpy son pesados. Sube a `2048` si aparecen errores de memoria. |

**Verificar:**

```powershell
aws lambda get-function --function-name $FUNCTION --region $REGION
```

El `State` debe ser `Active`, no `Pending`.

---

## 8. Configurar variables de entorno en Lambda

El ETL lee **todas sus credenciales desde variables de entorno**. Se configuran directamente en Lambda — nunca dentro de la imagen Docker.

### 8.1 Variables requeridas

Reemplaza cada valor por el real antes de ejecutar. La lista de abajo es un ejemplo — usa los nombres de variable que tu proyecto realmente necesite.

```powershell
aws lambda update-function-configuration `
  --function-name $FUNCTION `
  --region $REGION `
  --environment "Variables={
    VAR_UNO=valor_uno,
    VAR_DOS=valor_dos,
    VAR_TRES=valor_tres
  }"
```

> **Nota:** PowerShell no siempre acepta bien JSON con comillas dobles en este contexto. Si falla, usa la AWS Console (siguiente sección) — es más confiable para listas largas de variables.

### 8.2 Configurar variables desde AWS Console (más seguro)

Ruta: `Lambda → <tu-función> → Configuration → Environment variables → Edit`

Agrega cada variable individualmente, una por una. Esta ruta es la recomendada cuando manejas muchas variables o valores con caracteres especiales (contraseñas, JSON embebido, etc.).

> **Regla general:** cualquier ruta de archivo que tu ETL necesite escribir (Excel, JSON temporal, logs) debe apuntar a `/tmp/...` en Lambda — es el único directorio con permisos de escritura.

---

## 9. Configurar VPC (si el RDS es privado)

**Solo si tu base de datos no es públicamente accesible.**

### ¿Necesito este paso?

En AWS Console: `RDS → tu instancia → Connectivity & security`

- `Publicly accessible: No` → **sí necesitas este paso**
- `Publicly accessible: Yes` → **salta al paso 10**

### Configurar VPC

```powershell
aws lambda update-function-configuration `
  --function-name $FUNCTION `
  --region $REGION `
  --vpc-config "SubnetIds=<subnet-1>,<subnet-2>,SecurityGroupIds=<security-group-id>"
```

| Campo | Dónde encontrarlo |
|---|---|
| `SubnetIds` | Subnets privadas de tu RDS — `RDS → tu instancia → Connectivity → Subnets` |
| `SecurityGroupIds` | Security group con regla de salida al puerto de tu base de datos |

**Requisito adicional si tu ETL llama APIs externas:** una Lambda en VPC privada necesita un **NAT Gateway** para salir a internet. Verifica que las subnets tienen ruta a un NAT Gateway en su Route Table.

### Agregar el security group de Lambda a la base de datos

En el security group del RDS, agrega una regla de entrada (inbound):

- **Type:** el motor de tu base de datos (ej. `PostgreSQL`)
- **Port:** el puerto de tu base de datos (ej. `5432`)
- **Source:** el security group de Lambda (el mismo que pusiste en el paso anterior)

---

## 10. Probar manualmente

Antes de activar el schedule, prueba que el ETL corre sin errores.

### 10.1 Invocar

```powershell
aws lambda invoke `
  --function-name $FUNCTION `
  --region $REGION `
  --payload '{}' `
  response.json
```

### 10.2 Ver respuesta

```powershell
Get-Content response.json
```

**Éxito** (formato ilustrativo — depende de cómo tu handler arme la respuesta):

```json
{
  "statusCode": 200,
  "body": "{\"status\": \"success\", \"message\": \"ETL completado correctamente\", \"requestId\": \"...\"}"
}
```

**Fallo:**

```json
{
  "statusCode": 500,
  "body": "{\"status\": \"error\", \"message\": \"mensaje del error aquí\", \"requestId\": \"...\"}"
}
```

Si falla, ve al paso 11 para revisar logs detallados.

---

## 11. Revisar logs en CloudWatch

### 11.1 Logs en tiempo real (terminal)

```powershell
aws logs tail "/aws/lambda/$FUNCTION" `
  --follow `
  --region $REGION
```

`Ctrl+C` para salir.

### 11.2 Logs en AWS Console (más visual)

Ruta: `CloudWatch → Log groups → /aws/lambda/<tu-función>`

Cada ejecución crea un Log Stream separado. Abre el más reciente.

### 11.3 Qué buscar en los logs

Busca los mensajes de inicio/fin y de cada etapa que tu ETL loguea (extracción, transformación, carga, auditoría). Si una etapa no aparece en el log, ahí se detuvo la ejecución — revisa esa capa primero.

---

## 12. Crear schedule con EventBridge

Automatiza la ejecución periódica del ETL.

### 12.1 Crear regla de schedule

```powershell
aws events put-rule `
  --name "<nombre-de-tu-etl>-schedule" `
  --schedule-expression "cron(0 14 * * ? *)" `
  --state ENABLED `
  --region $REGION
```

**Referencia de expresiones cron (AWS usa UTC):**

| Expresión | Cuándo ejecuta |
|---|---|
| `cron(0 14 * * ? *)` | Todos los días 8:00 AM CST (México, UTC-6) |
| `cron(0 14 ? * MON-FRI *)` | Lunes a viernes 8:00 AM CST |
| `cron(0 14 1 * ? *)` | Primer día de cada mes 8:00 AM CST |
| `cron(0 8 * * ? *)` | Todos los días 8:00 AM UTC |

### 12.2 Dar permiso a EventBridge para invocar Lambda

```powershell
aws lambda add-permission `
  --function-name $FUNCTION `
  --statement-id "EventBridgeInvoke" `
  --action "lambda:InvokeFunction" `
  --principal "events.amazonaws.com" `
  --source-arn "arn:aws:events:${REGION}:${ACCOUNT_ID}:rule/<nombre-de-tu-etl>-schedule" `
  --region $REGION
```

### 12.3 Conectar la regla con Lambda

```powershell
aws events put-targets `
  --rule "<nombre-de-tu-etl>-schedule" `
  --region $REGION `
  --targets "Id=<nombre-de-tu-etl>-target,Arn=arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:${FUNCTION}"
```

### 12.4 Verificar conexión

```powershell
aws events list-targets-by-rule `
  --rule "<nombre-de-tu-etl>-schedule" `
  --region $REGION
```

Debe aparecer el ARN de la función Lambda.

---

## 13. Actualizar la imagen (deploys futuros)

Cuando cambies código Python, repite estos comandos:

```powershell
# Desde la raíz del proyecto
cd <ruta-a-tu-proyecto>

docker buildx build `
  --no-cache `
  --pull `
  --platform linux/amd64 `
  --provenance=false `
  --sbom=false `
  --output=type=docker `
  -t "${REPO_NAME}:latest" .
docker tag "${REPO_NAME}:latest" "${ECR_URI}:latest"
docker push "${ECR_URI}:latest"

# Forzar a Lambda a usar la nueva imagen (no lo hace automático)
aws lambda update-function-code `
  --function-name $FUNCTION `
  --image-uri "${ECR_URI}:latest" `
  --region $REGION
```

**Verificar que Lambda tomó la nueva imagen:**

```powershell
aws lambda get-function --function-name $FUNCTION --region $REGION
```

Espera a que `State` sea `Active` (puede tardar 1-2 min).

---

## 14. Resumen de recursos creados

| Recurso AWS | Nombre |
|---|---|
| IAM Role | `<nombre-de-tu-etl>-lambda-role` |
| ECR Repository | `<nombre-de-tu-repositorio-ecr>` |
| Lambda Function | `<nombre-de-tu-función-lambda>` |
| CloudWatch Log Group | `/aws/lambda/<tu-función>` (se crea automático) |
| EventBridge Rule | `<nombre-de-tu-etl>-schedule` |

**Orden correcto (primera vez):**

```
IAM Role → ECR → Docker Build/Push → Lambda Create → Env Vars → VPC (si aplica) → Test Manual → EventBridge
```

---

## 15. Errores comunes y soluciones

| Error | Causa | Solución |
|---|---|---|
| `Task timed out after 3.00 seconds` | Timeout default de Lambda es 3s | `aws lambda update-function-configuration --function-name $FUNCTION --timeout 900 --region $REGION` |
| `Runtime.ImportModuleError` | Módulo no encontrado en la imagen | El build falló o no se hizo push. Repetir el paso 6. |
| `Login Succeeded` no aparece en `docker login` | Token ECR expirado (dura 12h) | Re-ejecutar `aws ecr get-login-password` |
| `Error al crear el engine` en logs | Variables de base de datos no configuradas | Verificar env vars en `Lambda → Configuration → Environment variables` |
| `Variables de entorno faltantes: [...]` | Falta configurar alguna variable requerida por el ETL | Revisar la lista completa de variables requeridas y agregar las que falten en Lambda |
| Conexión a la base de datos falla / timeout | Lambda no alcanza la base de datos | Revisar configuración de VPC, security groups, regla inbound en el security group de la BD |
| `403 Forbidden` al llamar una API externa | Permisos/credenciales no otorgados | Revisar el consentimiento/scope otorgado en el proveedor de la API |
| `invalid_client` al pedir un token OAuth | Se copió el ID del secreto en vez de su valor | Crear un nuevo secreto y copiar la columna **Valor**, no el identificador |
| Lambda muestra error de memoria | Procesamiento de datos pesado (pandas + archivo grande) | Aumentar `--memory-size` a `2048`: `aws lambda update-function-configuration --function-name $FUNCTION --memory-size 2048 --region $REGION` |
| `Tabla "X"."Y" no existe` | Tabla destino no creada | Crear la tabla en PostgreSQL con el DDL correcto antes de ejecutar |
