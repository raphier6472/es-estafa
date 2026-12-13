import io

from botocore.exceptions import ClientError

import verdict
import voice


class FakeS3:
    def __init__(self):
        self.objects = {}

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "403"}}, "HeadObject")  # no ListBucket: missing looks like 403

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = Body

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://s3.example/{Params['Key']}?X-Amz-Expires={ExpiresIn}"


class FakePolly:
    def __init__(self):
        self.calls = []

    def synthesize_speech(self, **kw):
        self.calls.append(kw)
        return {"AudioStream": io.BytesIO(b"ID3mp3")}


def test_synthesizes_once_per_verdict_and_never_speaks_the_message(monkeypatch):
    s3, polly = FakeS3(), FakePolly()
    monkeypatch.setattr(voice, "s3", s3)
    monkeypatch.setattr(voice, "polly", polly)
    monkeypatch.setattr(voice, "BUCKET", "b")
    message = "Abuelita soy tu nieto, deposita 800"
    reply = verdict.build({"riesgo": "alto", "tipo": "familiar_en_apuros",
                           "senales": [{"cita": message, "explicacion": "Pide dinero."}], "resumen": "Estafa."}, [])
    url = voice.url_for(reply)
    assert url.endswith("alto-familiar_en_apuros.mp3?X-Amz-Expires=900")
    voice.url_for(reply)
    assert len(polly.calls) == 1  # second call served from S3
    spoken = polly.calls[0]["Text"]
    assert "Abuelita" not in spoken and "Qué hacer ahora" in spoken and spoken.startswith("<speak>")


def test_voice_failure_returns_none(monkeypatch):
    class Broken(FakeS3):
        def put_object(self, **kw):
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")

    monkeypatch.setattr(voice, "s3", Broken())
    monkeypatch.setattr(voice, "polly", FakePolly())
    monkeypatch.setattr(voice, "BUCKET", "b")
    assert voice.safe_url(verdict.fallback([])) is None
