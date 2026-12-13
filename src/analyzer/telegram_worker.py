"""SQS FIFO -> analyze one Telegram update -> reply through the Bot API.

Logs carry a short hash of the chat id, never the chat id or the message text.
"""
import datetime
import hashlib
import json
import time

from aws_lambda_powertools.metrics import MetricUnit
from aws_lambda_powertools.utilities.batch import BatchProcessor, EventType, process_partial_response
from botocore.exceptions import ClientError

import analysis
import telegram
from analysis import logger, metrics, tracer
from voice import safe_url

MAX_TEXT = 2000
MAX_IMAGE = 2 * 1024 * 1024
CHECKS_PER_HOUR = 20
EMOJI = {"alto": "🔴", "medio": "🟠", "bajo": "🔵", "desconocido": "⚪"}
WELCOME = ("Hola. Reenvíame el mensaje que te parece sospechoso, pégalo aquí o mándame una captura de pantalla, "
           "y te digo si tiene señales de estafa y qué hacer.\n\nNunca guardo tus mensajes y nunca abro los enlaces.")
NOT_SUPPORTED = "Por ahora solo puedo revisar texto y capturas de pantalla (fotos). Reenvíame el mensaje o una captura."
TOO_MANY = "Ya revisaste muchos mensajes en esta hora. Espera un rato y vuelve a intentar."
TOO_BIG = "La imagen es muy grande. Mándame una captura de pantalla normal."

processor = BatchProcessor(event_type=EventType.SQS)


def format_reply(r):
    lines = [f"{EMOJI.get(r['riesgo'], '⚪')} {r['titulo']}"]
    if r["riesgo"] != "desconocido":
        lines.append(f"Tipo: {r['tipo_texto']}")
    if r["senales"]:
        lines += ["", "Señales de alerta:"] + [f"• «{s['cita']}»: {s['explicacion']}" for s in r["senales"]]
    if r["enlaces"]:
        lines += ["", "Enlaces del mensaje (no los abras):"]
        for link in r["enlaces"]:
            lines.append(f"• {link['url']}" + (f": {' '.join(link['alertas'])}" if link["alertas"] else ""))
    lines += ["", f"👉 Qué hacer ahora: {r['paso_seguro']}", "", r["resumen"]]
    return "\n".join(lines)


def _over_limit(chat_hash):
    """Per-chat hourly counter in DynamoDB (hashed chat id, expires after 2 hours)."""
    if not analysis.table:
        return False
    now = datetime.datetime.now(datetime.UTC)
    try:
        analysis.table.update_item(
            Key={"h": f"chat#{chat_hash}#{now:%Y%m%d%H}"},
            UpdateExpression="ADD n :one SET #ttl = :ttl",
            ConditionExpression="attribute_not_exists(n) OR n < :max",
            ExpressionAttributeNames={"#ttl": "ttl"},
            ExpressionAttributeValues={":one": 1, ":max": CHECKS_PER_HOUR, ":ttl": int(now.timestamp()) + 7200})
        return False
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return True
        raise


def _pick_photo(sizes):
    """Largest photo size under the 2 MB limit, or None."""
    ok = [p for p in sizes if p.get("file_size", 0) <= MAX_IMAGE]
    return max(ok, key=lambda p: p.get("file_size", 0)) if ok else None


@tracer.capture_method
def handle(update):
    msg = update.get("message") or update.get("edited_message")
    if not msg or msg.get("chat", {}).get("type") != "private":
        return  # shortcut: private chats only; groups would need mention handling and their own limits
    chat_id = msg["chat"]["id"]
    chat_hash = hashlib.sha256(str(chat_id).encode()).hexdigest()[:16]
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if text.startswith("/start") or text.startswith("/ayuda"):
        telegram.call("sendMessage", chat_id=chat_id, text=WELCOME)
        return
    photo = _pick_photo(msg["photo"]) if msg.get("photo") else None
    if msg.get("photo") and not photo:
        telegram.call("sendMessage", chat_id=chat_id, text=TOO_BIG)
        return
    if not text and not photo:
        telegram.call("sendMessage", chat_id=chat_id, text=NOT_SUPPORTED)
        return
    if _over_limit(chat_hash):
        metrics.add_metric(name="TelegramRateLimited", unit=MetricUnit.Count, value=1)
        telegram.call("sendMessage", chat_id=chat_id, text=TOO_MANY)
        return
    telegram.call("sendChatAction", chat_id=chat_id, action="typing")
    image = telegram.download(photo["file_id"]) if photo else None
    reply = analysis.analyze(text=text[:MAX_TEXT], image=image, fmt="jpeg")
    telegram.call("sendMessage", chat_id=chat_id, text=format_reply(reply), link_preview_options={"is_disabled": True})
    audio = safe_url(reply)
    if audio:
        try:
            telegram.call("sendVoice", chat_id=chat_id, voice=audio)
        except Exception as e:  # the text answer already went out; a missing voice note is not worth a retry
            logger.warning("sendVoice failed", extra={"error": str(e)[:100]})
    # SLO: message received by Telegram -> reply sent.
    metrics.add_metric(name="TelegramLatency", unit=MetricUnit.Milliseconds, value=max(0, time.time() - msg.get("date", time.time())) * 1000)
    logger.info("telegram reply sent", extra={"chat": chat_hash[:8], "riesgo": reply["riesgo"], "entrada": "imagen" if image else "texto"})


def _record(record):
    handle(json.loads(record.body))


@logger.inject_lambda_context
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event, context):
    return process_partial_response(event=event, record_handler=_record, processor=processor, context=context)
