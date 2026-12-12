"""Point the Telegram bot at the deployed /telegram route, with the secret-token header.

Run with credentials loaded: uv run --with boto3 scripts/set_webhook.py
Reads the token and secret from Parameter Store in-process; prints only Telegram's answers, never the secrets.
"""
import json
import urllib.request

import boto3

REGION, STACK = "us-east-2", "es-estafa"
ssm = boto3.client("ssm", region_name=REGION)
get = lambda name: ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]  # noqa: E731
token, secret = get("/es-estafa/telegram/bot-token"), get("/es-estafa/telegram/webhook-secret")
outputs = boto3.client("cloudformation", region_name=REGION).describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]
api = next(o["OutputValue"] for o in outputs if o["OutputKey"] == "ApiUrl")


def call(method, **params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=json.dumps(params).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


print("setWebhook:", call("setWebhook", url=f"{api}/telegram", secret_token=secret,
                          allowed_updates=["message", "edited_message"], drop_pending_updates=True, max_connections=10))
print("setMyDescription:", call("setMyDescription", description="Reenvíame un mensaje sospechoso o una captura y te digo si tiene señales de estafa. Nunca guardo tus mensajes.")["ok"])
print("setMyCommands:", call("setMyCommands", commands=[{"command": "start", "description": "Cómo usar el bot"}])["ok"])
info = call("getWebhookInfo")["result"]
print("webhook:", {k: info.get(k) for k in ("url", "pending_update_count", "last_error_message", "allowed_updates")})
me = call("getMe")["result"]
print("bot username: @" + me["username"])
