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
4. Score the 20 synthetic messages against the live API: `uv run scripts/eval_messages.py <ApiUrl>`

## Tests

Offline, Bedrock and DynamoDB stubbed:

```sh
uv run --python 3.13 --with pytest --with boto3 --with 'aws-lambda-powertools[tracer]' pytest -q
```
