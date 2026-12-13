"""GET /alertas -> weekly counts.  POST /analyze  {"texto": "...", "imagen": "<base64>", "formato": "png|jpeg|webp"} -> verdict JSON."""
import base64
import binascii
import json
import time

from aws_lambda_powertools.metrics import MetricUnit, single_metric

from analysis import analyze, logger, metrics, tracer, weekly
from voice import safe_url

MAX_TEXT = 2000
MAX_IMAGE = 2 * 1024 * 1024
FORMATS = {"png", "jpeg", "jpg", "webp"}


def _reply(status, body):
    return {"statusCode": status, "headers": {"content-type": "application/json; charset=utf-8"},
            "body": json.dumps(body, ensure_ascii=False)}


def _bad(msg):
    return _reply(400, {"error": msg})


@logger.inject_lambda_context(correlation_id_path="requestContext.requestId")
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event, context):
    if event.get("routeKey") == "GET /alertas":
        resp = _reply(200, weekly())
        resp["headers"]["cache-control"] = "public, max-age=300"  # CloudFront serves it for 5 minutes
        return resp
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    if len(raw) > 3 * 1024 * 1024:
        return _bad("El contenido es demasiado grande.")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        return _bad("Envía JSON.")
    if not isinstance(body, dict):
        return _bad("Envía JSON.")
    text = body.get("texto") or ""
    if not isinstance(text, str):
        return _bad("El texto no es válido.")
    text = text.strip()
    if len(text) > MAX_TEXT:
        return _bad(f"El texto puede tener hasta {MAX_TEXT} caracteres.")
    image, fmt = None, str(body.get("formato") or "png").lower()
    if body.get("imagen"):
        if fmt not in FORMATS:
            return _bad("La imagen debe ser PNG, JPG o WEBP.")
        try:
            image = base64.b64decode(body["imagen"], validate=True)
        except (binascii.Error, TypeError, ValueError):
            return _bad("La imagen no es válida.")
        if len(image) > MAX_IMAGE:
            return _bad("La imagen puede pesar hasta 2 MB.")
        fmt = "jpeg" if fmt == "jpg" else fmt
    if not text and not image:
        return _bad("Pega el mensaje o sube una captura.")

    t0 = time.perf_counter()
    reply = analyze(text=text, image=image, fmt=fmt)
    with single_metric(name="Latency", unit=MetricUnit.Milliseconds, value=(time.perf_counter() - t0) * 1000,
                       namespace=metrics.namespace) as m:
        m.add_dimension(name="entrada", value="imagen" if image else "texto")
    reply["audio_url"] = safe_url(reply)
    return _reply(200, reply)
