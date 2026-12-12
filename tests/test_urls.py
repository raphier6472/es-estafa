import json
from pathlib import Path

import urls


def flags(text):
    return {u["url"]: u["alertas"] for u in urls.scan(text)}


def test_defang_and_flags():
    f = flags("Entra a https://bancoejemplar-verifica.example/login ya")
    assert list(f) == ["hxxps://bancoejemplar-verifica[.]example/login"]
    assert f["hxxps://bancoejemplar-verifica[.]example/login"]


def test_shortener_ip_punycode_lookalike():
    assert any("acortado" in a for a in flags("mira bit.ly/abc")["bit[.]ly/abc"])
    assert any("IP" in a for a in flags("http://192.168.45.10/banca")["hxxp://192[.]168[.]45[.]10/banca"])
    assert any("alfabetos" in a for a in flags("xn--bancoejempar-9db.example")["xn--bancoejempar-9db[.]example"])
    assert any("netflix" in a for a in flags("netf1ix-pagos.example")["netf1ix-pagos[.]example"])


def test_official_domain_not_lookalike_and_email_ignored():
    assert flags("https://www.netflix.com/account") == {"hxxps://www[.]netflix[.]com/account": []}
    assert flags("escribe a ayuda@bancoejemplar.example") == {}


def test_plain_spanish_text_has_no_links():
    assert flags("Hola Rosa, mañana a las 4. Lleva el libro.") == {}


def test_defang_text_inside_quotes():
    assert urls.defang_text("ve a bit.ly/x ahora") == "ve a bit[.]ly/x ahora"


def test_every_scam_sample_with_a_link_gets_flagged():
    samples = json.loads((Path(__file__).parent / "messages.json").read_text())
    for s in samples:
        found = urls.scan(s["texto"])
        if found and s["tipo"] != "ninguno":
            assert any(u["alertas"] for u in found), s["id"]
