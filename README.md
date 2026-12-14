# ¿Es estafa?

Una página web y un bot de Telegram donde una persona mayor pega un texto, sube una captura o reenvía un mensaje sospechoso, y recibe en español: el nivel de riesgo, el tipo de estafa en palabras sencillas, las señales de alerta citadas del propio mensaje, un solo paso seguro y una nota de voz breve. Nunca dice que un mensaje es "seguro" y nunca abre los enlaces.

Proyecto para el Hackathon de AWS de Código Facilito, reto de Impacto social. Construido con AWS SAM en us-east-2.

- **Demo en vivo:** <https://d2pxrnc5jn4o4a.cloudfront.net>
- **Bot de Telegram:** [@scambootbot](https://t.me/scambootbot)

## El problema

Las estafas por SMS, WhatsApp y llamadas buscan sobre todo a personas mayores: un supuesto banco que pide "verificar datos", un paquete retenido, un premio o un nieto en apuros que necesita dinero hoy. El engaño funciona porque presiona para actuar rápido, y en ese momento casi nunca hay alguien de confianza a quien preguntar. ¿Es estafa? da esa segunda opinión en segundos, en palabras sencillas y sin que la persona tenga que crear una cuenta ni instalar nada.

## Casos de uso

| Situación | Qué hace la persona | Qué recibe |
|---|---|---|
| Llega un SMS del "banco" pidiendo verificar la cuenta | Copia el texto y lo pega en la página | Riesgo alto, "banco falso", la frase que lo delata y el paso seguro: llamar al número que está detrás de la tarjeta |
| Le reenvían una captura de WhatsApp de un paquete retenido | Sube la captura | El modelo lee la imagen; el enlace aparece desactivado para que no lo abra por error |
| Un "nieto" escribe desde un número nuevo pidiendo un depósito | Reenvía el mensaje al bot de Telegram | Respuesta escrita y nota de voz: llamar al número de siempre antes de depositar |
| Le cuesta leer letra pequeña | Usa cualquiera de las dos vías | El resultado también llega en audio |
| Un familiar quiere saber qué estafas circulan | Abre la página | El panel "Alertas de la semana" muestra los tipos de estafa más revisados |

## Ventaja frente a las alternativas

| Alternativa actual | Limitación | ¿Es estafa? |
|---|---|---|
| Preguntar a un familiar | Depende de que alguien conteste a tiempo | Responde en segundos, a cualquier hora |
| Asistentes de IA generales | Piden cuenta, dan respuestas largas y no están pensados para personas mayores | Sin cuenta; respuesta corta con un solo paso seguro, en texto y voz |
| Verificadores de enlaces | Solo revisan enlaces; no detectan engaños sin enlace, como el del familiar en apuros | Analiza el mensaje completo, con o sin enlace, y nunca abre los enlaces |
| Línea de atención del banco | Cubre solo ese banco y tiene horario | Cubre cualquier tipo de mensaje |

Ventajas técnicas:

- **Menor consumo de recursos:** todo es serverless y no consume nada sin tráfico; cada revisión cuesta alrededor de medio centavo de dólar (ver [Costos](#costos)).
- **Rendimiento:** un mensaje repetido se responde desde la caché de DynamoDB en menos de medio segundo, sin volver a llamar al modelo.
- **Escalabilidad:** API Gateway, Lambda, SQS y DynamoDB escalan solos; la cola protege al bot de Telegram en los picos.
- **Mantenimiento:** toda la infraestructura está definida como código (AWS SAM) y cada cambio pasa por pruebas y controles de seguridad antes de desplegarse automáticamente.
- **Privacidad:** nunca se guarda el texto del mensaje, solo una huella (hash) y el tipo de estafa.

## Arquitectura

```mermaid
flowchart LR
  user([Persona mayor]) -->|página web| cf[CloudFront<br/>+ cabeceras de seguridad]
  cf -->|/| s3web[(S3 web, privado<br/>OAC)]
  cf -->|/analyze, /alertas| api[API Gateway HTTP API<br/>5 rps, ráfaga 10]
  tg([Telegram]) -->|webhook + token secreto| api
  api --> analyzer[Lambda analyzer]
  api --> webhook[Lambda webhook<br/>valida el secreto]
  webhook --> q[[SQS FIFO]] --> worker[Lambda worker<br/>20 revisiones/chat/hora]
  q -. 3 fallos .-> dlq[[DLQ]]
  analyzer & worker --> core{{núcleo de análisis<br/>URLs, caché, veredicto}}
  core --> guard[Bedrock Guardrail<br/>ataque de prompt + datos personales]
  core --> nova[Bedrock Nova Lite<br/>JSON validado, falla cerrado]
  core --> ddb[(DynamoDB<br/>hash, tipo, riesgo, fecha)]
  core --> polly[Polly] --> s3audio[(S3 audio<br/>enlaces firmados 15 min)]
  worker -->|respuesta + nota de voz| tg
  ssm[(Parameter Store<br/>SecureString)] -.-> webhook & worker
  cw[CloudWatch<br/>6 alarmas + dashboard] --> sns[SNS correo]
  trail[CloudTrail<br/>validación de logs] --> s3trail[(S3 auditoría)]
```

| Servicio | Para qué se usa |
|---|---|
| Amazon Bedrock (Nova Lite, con el perfil de inferencia `us.` como respaldo) | lee el mensaje o la captura y devuelve un veredicto en JSON validado contra un esquema estricto |
| Bedrock Guardrails | bloquea ataques de prompt dentro del mensaje; oculta números de teléfono, tarjeta y cédula en la respuesta del modelo (el código ya los oculta antes de que el modelo vea el texto) |
| Lambda (Python 3.13, arm64) ×3 | analyzer (web), webhook de Telegram y worker de Telegram; cada una con su propio rol de mínimo privilegio |
| API Gateway HTTP API | `/analyze`, `/alertas`, `/telegram`, limitado a 5 solicitudes por segundo (ráfaga de 10) |
| SQS FIFO + DLQ | desacopla Telegram del análisis; descarta los reintentos duplicados de Telegram por `update_id` |
| DynamoDB | caché de veredictos por hash SHA-256, contadores semanales y límite por chat y por hora; nunca el texto del mensaje |
| Polly | veredicto hablado (riesgo, tipo y paso siguiente), guardado en un bucket S3 privado |
| S3 + CloudFront | la página web (Origin Access Control), las notas de voz y los registros de auditoría |
| Systems Manager Parameter Store | token del bot y secreto del webhook como SecureString |
| CloudWatch, X-Ray, SNS | logs (14 días), trazas, 6 alarmas, dashboard y alertas por correo |
| CloudTrail | eventos de administración en todas las regiones, con validación de archivos de log |
| AWS Budgets, Cost Anomaly Detection | USD 20 al mes, USD 3 al día (sin contar créditos), anomalías desde USD 5 |

## Seguridad y privacidad

- El mensaje nunca se guarda ni se registra: DynamoDB conserva solo un hash SHA-256, el tipo, el riesgo y la fecha; los logs llevan hashes y etiquetas. El registro de invocaciones de Bedrock está desactivado.
- El mensaje llega al modelo dentro de un bloque delimitado con un nombre aleatorio, marcado como dato no confiable; el Guardrail revisa solo ese bloque en busca de ataques de prompt.
- Los enlaces nunca se abren. Se marcan (acortadores, IP directas, punycode, dominios que imitan marcas) y se muestran desactivados (`hxxps://banco-ejemplo[.]com`).
- Falla cerrado: si la respuesta del modelo falta o no es válida, la persona ve "no pudimos revisar" con el consejo seguro, nunca "es seguro". Un resumen que afirme que un mensaje es seguro se reemplaza.
- Telegram: el webhook revisa la cabecera `X-Telegram-Bot-Api-Secret-Token` (comparación en tiempo constante) antes de cualquier otra cosa y, si no coincide, responde 401. El token y el secreto viven solo en Parameter Store.
- Buckets privados en todos los casos, políticas que exigen TLS, cabeceras de seguridad en CloudFront y enlaces firmados de corta duración para el audio.

## Costos

Estimación por cada 1000 revisiones, con precios bajo demanda de us-east-2:

| Concepto | Estimación |
|---|---|
| Bedrock Guardrail (ataque de prompt + información sensible, ~1 unidad de texto por revisión; los datos personales también se revisan en la respuesta) | ~USD 0,25–0,35 |
| Nova Lite (~800 tokens de entrada + ~200 de salida por revisión de texto; las capturas, ~2 veces más) | ~USD 0,10–0,20 |
| Polly (unos 30 audios en total; después se sirven desde S3) | < USD 0,01 |
| Lambda, API Gateway, SQS, DynamoDB (5/5 aprovisionado), CloudFront, S3, CloudTrail (primer trail), CloudWatch (6 alarmas, 1 dashboard) | capa gratuita / centavos |
| **Total** | **≈ USD 0,40–0,55 por cada 1000 revisiones** |

El hackathon usa los créditos gratuitos de la cuenta; los presupuestos alertan sobre el gasto real antes de aplicar créditos, así que un bucle descontrolado se detecta el mismo día.

## Limitaciones conocidas

- En us-east-2, Polly solo tiene voces en español con el motor estándar (no neural); la voz es Lupe.
- El límite de concurrencia de Lambda de la cuenta nueva es 10, así que no se puede reservar concurrencia (AWS exige 10 sin reservar). El límite de 5 rps de la API y el `MaximumConcurrency: 2` del worker acotan la carga. Subirlo requiere un caso de AWS Support; la API de Service Quotas solo acepta valores mayores a 1000.
- La aplicación usa la versión 1 del Guardrail (congelada). En la entrada, el Guardrail solo puede bloquear, así que los números de tarjeta, teléfono y cédula se ocultan en el código antes de que el texto llegue al modelo; el Guardrail además los oculta en la respuesta. Las capturas no se ocultan (ni el código ni el Guardrail pueden ocultar datos dentro de una imagen).
- La URL de execute-api se puede usar directamente, no solo a través de CloudFront (el límite de solicitudes aplica igual).
- El bot responde solo en chats privados.

## Instalación

1. Protección de costos y tema de alertas (una vez por cuenta):

   ```sh
   aws cloudformation deploy --region us-east-2 --stack-name es-estafa-cost-guard \
     --template-file infra/cost-guard.yaml --parameter-overrides AlertEmail=tu@ejemplo.com
   ```

   Confirma el correo de suscripción de SNS. Si la cuenta ya tiene un monitor de anomalías de servicios de AWS, pasa también `ExistingAnomalyMonitorArn=<su ARN>`.

2. Verifica el acceso a Bedrock: `uv run --with boto3 scripts/bedrock_smoke.py`
3. Stack de la aplicación: `sam build && sam deploy`; luego la página: `./scripts/deploy_web.sh` (muestra la URL de CloudFront; la página llama a `/analyze` en el mismo origen).
4. Bot de Telegram: guarda tú mismo el token de BotFather (nunca va en el repositorio ni en variables de entorno):
   `read -rs T && aws ssm put-parameter --name /es-estafa/telegram/bot-token --type SecureString --value "$T" && unset T`.
   Crea `/es-estafa/telegram/webhook-secret` de la misma forma (`openssl rand -hex 32`), despliega y luego ejecuta
   `uv run --with boto3 scripts/set_webhook.py` para registrar el webhook con su cabecera de token secreto.
5. Evalúa los 20 mensajes sintéticos contra la API en vivo: `uv run scripts/eval_messages.py <ApiUrl>`

## CI/CD (GitHub Actions)

`.github/workflows/deploy.yml` se ejecuta en cada push y pull request: pytest, cfn-lint, checkov (las excepciones
aceptadas y sus motivos están en `.checkov.yaml`) y gitleaks sobre todo el historial. En `main`, además, despliega
con `sam deploy` y sincroniza la página.

En GitHub no hay claves de AWS. `infra/github-oidc.yaml` crea un proveedor OIDC de GitHub y dos roles:
- `GitHubDeployRole`, que solo puede asumir la rama `main` de este repositorio y que solo puede ejecutar change sets
  de CloudFormation en el stack `es-estafa`, subir artefactos, sincronizar el bucket web e invalidar CloudFront;
- `CfnExecRole`, que CloudFormation usa para aplicar los cambios (PowerUser, más IAM solo para roles `es-estafa-*`).

Configuración inicial: despliega `infra/github-oidc.yaml` con `SamBucket=<SourceBucket de aws-sam-cli-managed-default>`
y guarda sus dos salidas como secretos del repositorio `AWS_DEPLOY_ROLE_ARN` y `CFN_EXEC_ROLE_ARN` (contienen el ID
de la cuenta, por eso quedan fuera del código).

## Pruebas

Sin conexión, con Bedrock y DynamoDB simulados:

```sh
uv run --python 3.13 --with pytest --with boto3 --with 'aws-lambda-powertools[tracer]' pytest -q
```

## Notas de voz (Polly)

Cada respuesta incluye una nota de voz breve: el titular del riesgo, el tipo de estafa y el paso seguro.
El mensaje de la persona nunca se lee en voz alta. Como el audio depende solo del par (riesgo, tipo), hay unos
30 MP3 en total. Cada uno se genera una sola vez con Polly (voz Lupe, motor estándar: us-east-2 no tiene voces
neurales en español), se guarda en un bucket S3 privado que borra los archivos a los 30 días y se entrega con
enlaces firmados de 15 minutos. Si la nota de voz falla, la respuesta escrita llega igual.

## Alertas de la semana

`GET /alertas` devuelve cuántas revisiones cayeron en cada tipo de estafa, sumando la semana ISO actual y la
anterior (la evaluación del jurado empieza un lunes, con una semana nueva). Solo se guardan conteos: elementos de
DynamoDB `semana#YYYY-Www` con un número por tipo. Los resultados inofensivos ("ninguno") no se cuentan. CloudFront
guarda la respuesta en caché 5 minutos, así que no cada carga de la página llega a Lambda.

## Alarmas y procedimiento de respuesta

Las seis alarmas envían un correo al tema `es-estafa-alerts` (del stack de costos) cuando se activan y cuando se
recuperan. Dashboard: CloudWatch > Dashboards > `es-estafa` (salida `DashboardUrl` del stack).
Los logs nunca contienen el texto de los mensajes, así que se empieza por la alarma, luego el dashboard y luego el grupo de logs.

| Alarma | Se activa cuando | Primeras revisiones | Solución |
|---|---|---|---|
| `es-estafa-api-5xx` | más del 5 % de las solicitudes a la API devuelven 5xx durante 5 minutos | errores en `/aws/lambda/es-estafa-analyzer`; ¿hubo un despliegue reciente? | revertir con `git revert` + `sam deploy`; si Bedrock está caído, la página igual falla cerrado ("desconocido") |
| `es-estafa-web-p95-latency` | el p95 de los veredictos de texto o captura supera 10 s en 3 de 5 minutos | dashboard "Web: tiempo de respuesta"; widget de limitaciones de Bedrock | capturas grandes: bajar `MAX_SIDE` en `web/index.html`; modelo lento: poner `us.amazon.nova-lite-v1:0` primero en `MODEL_IDS` |
| `es-estafa-bedrock-throttles` | Bedrock limita llamadas 3 minutos seguidos | widget de Bedrock en el dashboard; Service Quotas de Nova Lite | bajar el límite de la API (`ThrottlingRateLimit`) o el `MaximumConcurrency` de Telegram; pedir un aumento de cuota |
| `es-estafa-telegram-queue-age` | la actualización de Telegram más antigua espera más de 60 s | grupo de logs del worker; errores o limitaciones del worker | si el worker falla: corregir y redesplegar; si hay acumulación: subir `MaximumConcurrency` (el límite de la cuenta es 10) |
| `es-estafa-telegram-dlq` | cualquier mensaje en `es-estafa-telegram-dlq.fifo` | grupo de logs del worker alrededor de la hora del fallo (3 intentos por actualización) | corregir la causa; la persona ya esperó demasiado, así que se vacía la DLQ en lugar de reprocesarla |
| `es-estafa-lambda-errors` | cualquier error de Lambda en una ventana de 5 minutos (analyzer, webhook, worker) | el grupo de logs de la función, `level: ERROR` | corregir y redesplegar; una entrada inválida debe devolver 400, nunca lanzar una excepción |

Cada alarma se activó una vez el 2026-12-12 para comprobar el envío de correos: la de la DLQ con un mensaje de prueba
en la DLQ, la de Lambda con una invocación inválida a propósito del webhook, y las otras cuatro con
`aws cloudwatch set-alarm-state` (simular una limitación real de Bedrock o un modelo lento habría significado dañar el
servicio en vivo).
