# ¿Es estafa?

A web page and a Telegram bot where an older adult pastes text, uploads a screenshot or forwards a suspicious message, and gets back, in Spanish: a risk level, the scam type in plain words, the red flags quoted from the message, one safe next step, and a short voice note. It never says a message is "safe" and never opens links.

Entry for the Código Facilito AWS Hackathon, Impacto social challenge. Built with AWS SAM in us-east-2.


## Architecture

```mermaid
flowchart LR
  user([Persona mayor]) -->|página web| cf[CloudFront<br/>+ security headers]
  cf -->|/| s3web[(S3 web, privado<br/>OAC)]
  cf -->|/analyze, /alertas| api[API Gateway HTTP API<br/>5 rps, ráfaga 10]
  tg([Telegram]) -->|webhook + secret token| api
  api --> analyzer[Lambda analyzer]
  api --> webhook[Lambda webhook<br/>valida el secreto]
  webhook --> q[[SQS FIFO]] --> worker[Lambda worker<br/>20 revisiones/chat/hora]
  q -. 3 fallos .-> dlq[[DLQ]]
  analyzer & worker --> core{{núcleo de análisis<br/>URLs, caché, veredicto}}
  core --> guard[Bedrock Guardrail<br/>prompt attack + PII]
  core --> nova[Bedrock Nova Lite<br/>JSON validado, falla cerrado]
  core --> ddb[(DynamoDB<br/>hash, tipo, riesgo, fecha)]
  core --> polly[Polly] --> s3audio[(S3 audio<br/>links firmados 15 min)]
  worker -->|respuesta + nota de voz| tg
  ssm[(Parameter Store<br/>SecureString)] -.-> webhook & worker
  cw[CloudWatch<br/>6 alarmas + dashboard] --> sns[SNS email]
  trail[CloudTrail<br/>validación de logs] --> s3trail[(S3 auditoría)]
```

| Service | Used for |
|---|---|
| Amazon Bedrock (Nova Lite, `us.` inference profile as fallback) | reads the message or screenshot, returns a JSON verdict validated against a strict schema |
| Bedrock Guardrails | blocks prompt attacks in the message; masks phone, card and cédula numbers in the model's answer (the code masks them before the model sees the text) |
| Lambda (Python 3.13, arm64) ×3 | analyzer (web), Telegram webhook, Telegram worker; one least-privilege role each |
| API Gateway HTTP API | `/analyze`, `/alertas`, `/telegram`, throttled to 5 rps (burst 10) |
| SQS FIFO + DLQ | decouples Telegram from the analysis; dedups Telegram retries by `update_id` |
| DynamoDB | verdict cache by SHA-256 hash, weekly counters, per-chat hourly limit; no message text |
| Polly | spoken verdict (risk, type, next step), cached in a private S3 bucket |
| S3 + CloudFront | the web page (Origin Access Control), audio notes, audit logs |
| Systems Manager Parameter Store | bot token and webhook secret as SecureStrings |
| CloudWatch, X-Ray, SNS | logs (14 days), tracing, 6 alarms, dashboard, email alerts |
| CloudTrail | management events, all regions, log file validation |
| AWS Budgets, Cost Anomaly Detection | USD 20/month, USD 3/day (credits excluded), anomaly ≥ USD 5 |

## Security and privacy

- The message is never stored or logged: DynamoDB keeps only a SHA-256 hash, the type, the risk and the date; logs carry hashes and labels. Bedrock model invocation logging stays off.
- The message reaches the model inside a randomly named delimited block, marked as untrusted data; the Guardrail checks only that block for prompt attacks.
- Links are never opened. They are flagged (shorteners, raw IPs, punycode, look-alike brand domains) and shown defanged (`hxxps://banco-ejemplo[.]com`).
- Fails closed: an invalid or missing model answer becomes "no pudimos revisar" with the safe advice, never "es seguro". A summary that claims a message is safe is replaced.
- Telegram: the webhook checks the `X-Telegram-Bot-Api-Secret-Token` header (constant-time compare) before anything else and answers 401 otherwise. Token and secret live only in Parameter Store.
- Private buckets everywhere, TLS-only bucket policies, CloudFront security headers, short-lived signed links for audio.

## Costs

Estimated per 1,000 checks, us-east-2 on-demand prices:

| Item | Estimate |
|---|---|
| Bedrock Guardrail (prompt attack + sensitive information, ~1 text unit per check; PII also checks the answer) | ~USD 0.25–0.35 |
| Nova Lite (~800 input + ~200 output tokens per text check; screenshots ~2x) | ~USD 0.10–0.20 |
| Polly (about 30 clips total, then served from S3) | < USD 0.01 |
| Lambda, API Gateway, SQS, DynamoDB (5/5 provisioned), CloudFront, S3, CloudTrail (first trail), CloudWatch (6 alarms, 1 dashboard) | free tier / cents |
| **Total** | **≈ USD 0.40–0.55 per 1,000 checks** |

The hackathon runs on the account's free credits; budgets alert on real spend before credits, so a runaway loop shows up the same day.

## Known limits

- us-east-2 has only standard-engine Spanish voices in Polly (no neural); the voice is Lupe.
- The new account's Lambda concurrency limit is 10, so reserved concurrency can't be set (AWS needs 10 unreserved). The API's 5 rps throttle and the worker's `MaximumConcurrency: 2` bound the load instead. Raising it needs an AWS Support case; the Service Quotas API only accepts values above the 1,000 default.
- The app uses Guardrail version 1 (frozen). Masking: the Guardrail can only block on input, so card, phone and
  cédula numbers are masked in code before the text reaches the model; the Guardrail also masks them in the
  model's answer. Screenshots are not masked (neither the code nor the Guardrail can mask an image).
- The execute-api URL is reachable directly, not only through CloudFront (the throttle applies either way).
- The bot answers private chats only.

## Setup

1. Cost guardrails and the alert topic (once per account):

   ```sh
   aws cloudformation deploy --region us-east-2 --stack-name es-estafa-cost-guard \
     --template-file infra/cost-guard.yaml --parameter-overrides AlertEmail=you@example.com
   ```

   Confirm the SNS subscription email. If the account already has an AWS-services anomaly monitor, also pass `ExistingAnomalyMonitorArn=<its ARN>`.

2. Check Bedrock access: `uv run --with boto3 scripts/bedrock_smoke.py`
3. App stack: `sam build && sam deploy`, then the page: `./scripts/deploy_web.sh` (prints the CloudFront URL; the page calls `/analyze` on the same origin)
4. Telegram bot: store the BotFather token yourself (it never goes in the repo or env vars):
   `read -rs T && aws ssm put-parameter --name /es-estafa/telegram/bot-token --type SecureString --value "$T" && unset T`,
   create `/es-estafa/telegram/webhook-secret` the same way (`openssl rand -hex 32`), deploy, then
   `uv run --with boto3 scripts/set_webhook.py` to register the webhook with its secret-token header.
5. Score the 20 synthetic messages against the live API: `uv run scripts/eval_messages.py <ApiUrl>`

## CI/CD (GitHub Actions)

`.github/workflows/deploy.yml` runs on every push and pull request: pytest, cfn-lint, checkov (accepted skips
with reasons in `.checkov.yaml`) and gitleaks over the whole history. On `main` it then deploys with
`sam deploy` and syncs the page.

No AWS keys live in GitHub. `infra/github-oidc.yaml` creates a GitHub OIDC provider and two roles:
- `GitHubDeployRole`, assumable only by this repo's `main` branch, which can only run CloudFormation
  change sets on the `es-estafa` stack, upload artifacts, sync the web bucket and invalidate CloudFront;
- `CfnExecRole`, which CloudFormation uses to make the changes (PowerUser, plus IAM only for `es-estafa-*` roles).

One-time setup: deploy `infra/github-oidc.yaml` with `SamBucket=<aws-sam-cli-managed-default SourceBucket>`,
then store its two outputs as repo secrets `AWS_DEPLOY_ROLE_ARN` and `CFN_EXEC_ROLE_ARN` (they hold the account ID,
so they stay out of the code).

## Tests

Offline, Bedrock and DynamoDB stubbed:

```sh
uv run --python 3.13 --with pytest --with boto3 --with 'aws-lambda-powertools[tracer]' pytest -q
```

## Voice notes (Polly)

Each answer includes a short voice note: the risk headline, the scam type and the safe next step.
The user's message is never spoken. Because the audio depends only on (risk, type), there are about
30 MP3s. Each is synthesized once with Polly (voice Lupe, standard engine: us-east-2 has no Spanish
neural voices), stored in a private S3 bucket that deletes files after 30 days, and served through
15-minute signed links. If the voice note fails, the written answer is still returned.

## Alertas de la semana

`GET /alertas` returns how many checks fell into each scam type, summed over this ISO week and the
previous one (judging starts on a Monday, a new week). Only counts are kept: DynamoDB items
`semana#YYYY-Www` with one number per type. Harmless results ("ninguno") are left out. CloudFront
caches the answer for 5 minutes, so page loads don't each hit Lambda.

## Alarms and runbook

All six alarms email the `es-estafa-alerts` topic (from the cost-guard stack) when they fire and when
they recover. Dashboard: CloudWatch > Dashboards > `es-estafa` (the `DashboardUrl` stack output).
Logs never contain message text, so start from the alarm, then the dashboard, then the log group.

| Alarm | Fires when | First checks | Fix |
|---|---|---|---|
| `es-estafa-api-5xx` | over 5% of API requests return 5xx for 5 minutes | `/aws/lambda/es-estafa-analyzer` errors; recent deploy? | roll back with `git revert` + `sam deploy`; Bedrock outage: the page still fails closed ("desconocido") |
| `es-estafa-web-p95-latency` | p95 of text or screenshot verdicts above 10 s in 3 of 5 minutes | dashboard "Web: tiempo de respuesta"; Bedrock throttles widget | large screenshots: lower `MAX_SIDE` in `web/index.html`; model slow: put `us.amazon.nova-lite-v1:0` first in `MODEL_IDS` |
| `es-estafa-bedrock-throttles` | Bedrock throttled calls 3 minutes in a row | dashboard Bedrock widget; Service Quotas for Nova Lite | lower API throttling (`ThrottlingRateLimit`) or Telegram `MaximumConcurrency`; request a quota increase |
| `es-estafa-telegram-queue-age` | oldest Telegram update waiting over 60 s | worker log group; worker errors/throttles | worker failing: fix and redeploy; backlog: raise `MaximumConcurrency` (account limit is 10) |
| `es-estafa-telegram-dlq` | any message in `es-estafa-telegram-dlq.fifo` | worker log group around the failure time (3 tries per update) | fix the cause; the user already waited too long, so purge the DLQ instead of replaying |
| `es-estafa-lambda-errors` | any Lambda error in a 5-minute window (analyzer, webhook, worker) | the function's log group, `level: ERROR` | fix and redeploy; invalid input should return 400, never raise |

Each alarm was triggered once on 2026-12-12 to prove the email path: the DLQ alarm with a test message
in the DLQ, the Lambda alarm with a deliberate bad invocation of the webhook, and the other four with
`aws cloudwatch set-alarm-state` (faking a real Bedrock throttle or a slow model would mean breaking the
live service).
