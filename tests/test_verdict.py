import json

import pytest

import verdict

GOOD = {"riesgo": "alto", "tipo": "banco_falso",
        "senales": [{"cita": "verifique en bit.ly/x", "explicacion": "Te apura."}], "resumen": "Es una estafa."}


def test_parse_accepts_json_with_noise():
    assert verdict.parse("Aquí va:\n" + json.dumps(GOOD) + "\n")["tipo"] == "banco_falso"


@pytest.mark.parametrize("raw", [
    "no json", "{bad json}", json.dumps({**GOOD, "riesgo": "seguro"}), json.dumps({**GOOD, "tipo": "x"}),
    json.dumps({**GOOD, "senales": "x"}), json.dumps({**GOOD, "senales": [{"cita": ""}]}),
    json.dumps({**GOOD, "resumen": ""}),
])
def test_parse_fails_closed(raw):
    with pytest.raises(verdict.InvalidVerdict):
        verdict.parse(raw)


def test_build_defangs_and_uses_fixed_next_step():
    r = verdict.build(verdict.parse(json.dumps(GOOD)), [])
    assert r["senales"][0]["cita"] == "verifique en bit[.]ly/x"
    assert r["paso_seguro"] == verdict.NEXT_STEP["banco_falso"]


def test_never_says_safe_and_link_flags_raise_risk():
    v = {"riesgo": "bajo", "tipo": "ninguno", "senales": [], "resumen": "Este mensaje es seguro."}
    r = verdict.build(v, [{"url": "x", "alertas": ["acortado"]}])
    assert r["riesgo"] == "medio"
    assert "es seguro" not in r["resumen"]


def test_fallback_is_unknown_risk():
    r = verdict.fallback([])
    assert r["valido"] is False and r["riesgo"] == "desconocido"


def test_every_type_has_text_and_next_step():
    assert set(verdict.TYPES) == set(verdict.NEXT_STEP)


def test_guardrail_tags_become_labels_and_links_are_optional():
    raw = json.dumps({**GOOD, "senales": [{"cita": "tarjeta {CREDIT_DEBIT_CARD_NUMBER} y {X_Y}", "explicacion": "Pide datos."}],
                      "enlaces": ["bcu.example/x", 7, ""]})
    v = verdict.parse(raw)
    assert v["senales"][0]["cita"] == "tarjeta [TARJETA] y [DATO OCULTO]"
    assert v["enlaces"] == ["bcu.example/x"]
    assert verdict.parse(json.dumps(GOOD))["enlaces"] == []
