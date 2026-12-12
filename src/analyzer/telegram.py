"""Minimal Telegram Bot API client (stdlib only). The token comes from Parameter Store, never env vars."""
import json
import os
import urllib.request

import boto3

_ssm = boto3.client("ssm")
_cache = {}
API = "https://api.telegram.org"


def secret(name):
    """SecureString from Parameter Store, cached for the life of the container."""
    if name not in _cache:
        _cache[name] = _ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    return _cache[name]


def _token():
    return secret(os.environ["BOT_TOKEN_PARAM"])


def call(method, **params):
    req = urllib.request.Request(f"{API}/bot{_token()}/{method}", data=json.dumps(params).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        body = json.load(r)
    if not body.get("ok"):
        raise RuntimeError(f"telegram {method} failed: {body.get('description', '')[:100]}")
    return body["result"]


def download(file_id):
    path = call("getFile", file_id=file_id)["file_path"]
    with urllib.request.urlopen(f"{API}/file/bot{_token()}/{path}", timeout=10) as r:
        return r.read()
