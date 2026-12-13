# ¿Es estafa?

A web page and a Telegram bot where an older adult pastes text, uploads a screenshot or forwards a suspicious message, and gets back, in Spanish: a risk level, the scam type in plain words, the red flags quoted from the message, one safe next step, and a short voice note. It never says a message is "safe" and never opens links.

Entry for the Código Facilito AWS Hackathon, Impacto social challenge. Built with AWS SAM in us-east-2.

> Work in progress. Architecture, costs and the alarm runbook land here by Sunday.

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
