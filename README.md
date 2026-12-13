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
