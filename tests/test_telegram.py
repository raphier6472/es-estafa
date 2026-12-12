import json
import os

import pytest
from botocore.exceptions import ClientError

os.environ.setdefault("BOT_TOKEN_PARAM", "/t/bot")
os.environ.setdefault("WEBHOOK_SECRET_PARAM", "/t/secret")
os.environ.setdefault("QUEUE_URL", "https://sqs.example/q.fifo")

import analysis  # noqa: E402
import telegram  # noqa: E402
import telegram_webhook  # noqa: E402
import telegram_worker  # noqa: E402
from test_app import CTX, FakeBedrock, FakeTable  # noqa: E402

SECRET = "s3cr3t"


class FakeSqs:
    def __init__(self):
        self.sent = []

    def send_message(self, **kw):
        self.sent.append(kw)


@pytest.fixture
def tg(monkeypatch):
    sent = []
    monkeypatch.setattr(telegram, "_cache", {"/t/secret": SECRET, "/t/bot": "x"})
    monkeypatch.setattr(telegram, "call", lambda method, **p: sent.append((method, p)) or {})
    monkeypatch.setattr(telegram, "download", lambda file_id: b"\xff\xd8jpeg")
    monkeypatch.setattr(analysis, "table", FakeTable())
    good = {"riesgo": "alto", "tipo": "banco_falso", "senales": [{"cita": "entra a bit.ly/x", "explicacion": "Te apura."}],
            "resumen": "Parece una estafa."}
    monkeypatch.setattr(analysis, "bedrock", FakeBedrock(json.dumps(good)))
    return sent


def webhook(headers, body):
    return telegram_webhook.handler({"headers": headers, "body": body}, CTX)["statusCode"]


def test_webhook_checks_secret_before_anything(tg, monkeypatch):
    sqs = FakeSqs()
    monkeypatch.setattr(telegram_webhook, "sqs", sqs)
    update = json.dumps({"update_id": 7, "message": {"chat": {"id": 42}, "text": "hola"}})
    assert webhook({}, update) == 401
    assert webhook({"X-Telegram-Bot-Api-Secret-Token": "wrong"}, update) == 401
    assert not sqs.sent
    assert webhook({"x-telegram-bot-api-secret-token": SECRET}, update) == 200
    assert sqs.sent[0]["MessageDeduplicationId"] == "7" and sqs.sent[0]["MessageGroupId"] == "42"
    assert webhook({"x-telegram-bot-api-secret-token": SECRET}, "not json") == 200  # dropped, not retried
    assert len(sqs.sent) == 1


def msg(**kw):
    return {"update_id": 1, "message": {"chat": {"id": 42, "type": "private"}, "date": 0, **kw}}


def test_text_gets_formatted_verdict(tg):
    telegram_worker.handle(msg(text="BANCO: su cuenta fue bloqueada, entra a bit.ly/x"))
    method, params = tg[-1]
    assert method == "sendMessage" and params["chat_id"] == 42
    assert params["text"].startswith("🔴 Riesgo ALTO")
    assert "bit[.]ly/x" in params["text"] and "bit.ly" not in params["text"]
    assert "👉 Qué hacer ahora" in params["text"]


def test_photo_with_caption_and_size_limit(tg):
    big, small = {"file_id": "big", "file_size": 3_000_000}, {"file_id": "small", "file_size": 90_000}
    assert telegram_worker._pick_photo([small, big]) == small
    telegram_worker.handle(msg(photo=[small, big], caption="mira esto"))
    assert tg[-1][1]["text"].startswith("🔴")
    telegram_worker.handle(msg(photo=[big]))
    assert tg[-1][1]["text"] == telegram_worker.TOO_BIG


def test_start_unsupported_and_groups(tg):
    telegram_worker.handle(msg(text="/start"))
    assert tg[-1][1]["text"] == telegram_worker.WELCOME
    telegram_worker.handle(msg(voice={"file_id": "v"}))
    assert tg[-1][1]["text"] == telegram_worker.NOT_SUPPORTED
    n = len(tg)
    telegram_worker.handle({"update_id": 2, "message": {"chat": {"id": 9, "type": "group"}, "text": "x"}})
    assert len(tg) == n


def test_hourly_limit(tg, monkeypatch):
    calls = {"n": 0}

    def update_item(**kw):
        calls["n"] += 1
        if calls["n"] > 1:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")

    monkeypatch.setattr(analysis.table, "update_item", update_item, raising=False)
    assert telegram_worker._over_limit("abc") is False
    assert telegram_worker._over_limit("abc") is True
    telegram_worker.handle(msg(text="otro mensaje"))
    assert tg[-1][1]["text"] == telegram_worker.TOO_MANY
