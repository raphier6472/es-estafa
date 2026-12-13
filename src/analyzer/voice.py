"""Polly voice note for a verdict, cached in S3 and served through short-lived signed links.

Only our own verdict is spoken (headline, scam type, safe next step), never the user's message,
so the audio depends on (risk, type) alone: ~30 files, each synthesized once.
"""
import os
from xml.sax.saxutils import escape

import boto3
from botocore.config import Config
from aws_lambda_powertools import Logger
from botocore.exceptions import BotoCoreError, ClientError

BUCKET = os.environ.get("AUDIO_BUCKET")
VOICE = os.environ.get("POLLY_VOICE", "Lupe")
# us-east-2 offers only the standard engine for Spanish voices; the project can't use other Regions.
ENGINE = os.environ.get("POLLY_ENGINE", "standard")
VERSION = "v1"  # bump when the headline or next-step wording changes
URL_SECONDS = 900
logger = Logger()

polly = boto3.client("polly")
s3 = boto3.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))


def script(reply):
    parts = [reply["titulo"]]
    if reply["riesgo"] != "desconocido":
        parts.append(f"Tipo: {reply['tipo_texto']}.")
    parts.append(f"Qué hacer ahora: {reply['paso_seguro']}")
    return " ".join(parts)


def url_for(reply):
    """Signed URL to the mp3 for this verdict, synthesizing it on first use. None when audio is off."""
    if not BUCKET:
        return None
    key = f"voz/{VERSION}/{ENGINE}-{VOICE}/{reply['riesgo']}-{reply['tipo']}.mp3"
    try:
        s3.head_object(Bucket=BUCKET, Key=key)
    except ClientError:  # 404, or 403 because the role has no ListBucket: both mean "not there yet"
        ssml = f'<speak><prosody rate="90%">{escape(script(reply))}</prosody></speak>'
        audio = polly.synthesize_speech(Engine=ENGINE, VoiceId=VOICE, OutputFormat="mp3", TextType="ssml", Text=ssml)
        s3.put_object(Bucket=BUCKET, Key=key, Body=audio["AudioStream"].read(), ContentType="audio/mpeg")
    return s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=URL_SECONDS)


def safe_url(reply):
    """Like url_for, but a voice failure never costs the user the written answer."""
    try:
        return url_for(reply)
    except (ClientError, BotoCoreError) as e:
        logger.warning("voice note failed", extra={"error": type(e).__name__})
        return None
