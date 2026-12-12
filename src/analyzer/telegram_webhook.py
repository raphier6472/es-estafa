"""POST /telegram: check Telegram's secret-token header first, then queue the update and return 200 at once."""
import hmac
import json
import os

import boto3
from aws_lambda_powertools import Logger

from telegram import secret

logger = Logger()
sqs = boto3.client("sqs")


@logger.inject_lambda_context
def handler(event, context):
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    given = headers.get("x-telegram-bot-api-secret-token", "")
    if not hmac.compare_digest(given.encode(), secret(os.environ["WEBHOOK_SECRET_PARAM"]).encode()):
        logger.warning("rejected webhook call without a valid secret token")
        return {"statusCode": 401, "body": ""}
    body = event.get("body") or ""
    if event.get("isBase64Encoded") or len(body) > 200_000:
        return {"statusCode": 400, "body": ""}
    try:
        update = json.loads(body)
        update_id = str(update["update_id"])
        msg = update.get("message") or update.get("edited_message") or {}
        group = str(msg.get("chat", {}).get("id", "none"))
    except (ValueError, KeyError, TypeError):
        return {"statusCode": 200, "body": ""}  # malformed: drop, Telegram must not retry it
    # FIFO: Telegram's retries of the same update are deduplicated; each chat stays in order.
    sqs.send_message(QueueUrl=os.environ["QUEUE_URL"], MessageBody=body,
                     MessageDeduplicationId=update_id, MessageGroupId=group)
    return {"statusCode": 200, "body": ""}
