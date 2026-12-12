"""Send the 20 synthetic messages to the deployed API and score the verdicts.

Run: uv run scripts/eval_messages.py https://<api-id>.execute-api.us-east-2.amazonaws.com
Pass = risk at least the expected minimum. Type mismatches are reported, not failed (17 may come back as "otro" or "banco_falso").
Exit code 1 if any risk check fails or any reply is invalid.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

ORDER = {"desconocido": -1, "bajo": 0, "medio": 1, "alto": 2}
api = sys.argv[1].rstrip("/") + "/analyze"
samples = json.loads((Path(__file__).resolve().parent.parent / "tests" / "messages.json").read_text())

failed = 0
for s in samples:
    req = urllib.request.Request(api, data=json.dumps({"texto": s["texto"]}).encode(), headers={"content-type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    ms = int((time.perf_counter() - t0) * 1000)
    ok = body["valido"] and ORDER[body["riesgo"]] >= ORDER[s["riesgo_min"]]
    failed += not ok
    note = "" if body["tipo"] == s["tipo"] else f"  (tipo {body['tipo']}, esperado {s['tipo']})"
    print(f"{'PASS' if ok else 'FAIL'} #{s['id']:>2} {body['riesgo']:<11} {ms:>5} ms{' cache' if body['cache'] else ''}{note}")
    time.sleep(0.3)  # stay under the API's 5 rps throttle

print(f"\n{len(samples) - failed}/{len(samples)} passed")
sys.exit(1 if failed else 0)
