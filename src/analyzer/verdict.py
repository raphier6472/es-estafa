"""The verdict contract: validate the model's JSON, then build the reply people see.

The safe next step is fixed text per scam type, written and reviewed once, never generated.
"""
import json
import re

from urls import defang_text

RISKS = ("alto", "medio", "bajo")
TYPES = {
    "banco_falso": "Alerta falsa de tu banco",
    "premio": "Premio o sorteo falso",
    "familiar_en_apuros": "Un supuesto familiar en apuros",
    "soporte_falso": "Soporte técnico o servicio al cliente falso",
    "inversion": "Inversión o ganancia fácil",
    "paquete_falso": "Entrega o paquete falso",
    "otro": "Otro tipo de engaño",
    "ninguno": "Sin un tipo de estafa claro",
}
NEXT_STEP = {
    "banco_falso": "No toques el enlace ni respondas. Llama a tu banco al número que está detrás de tu tarjeta.",
    "premio": "No pagues nada ni des tus datos para cobrar un premio. Si no participaste, no ganaste nada.",
    "familiar_en_apuros": "No transfieras dinero. Llama a tu familiar al número de siempre que tienes guardado, no al número nuevo.",
    "soporte_falso": "No instales programas ni compartas códigos o claves. Llama a la empresa a su número oficial.",
    "inversion": "No envíes dinero. Nadie puede prometer ganancias rápidas; consulta antes con alguien de confianza.",
    "paquete_falso": "No pagues ni des datos por el enlace. Revisa tu envío en la página oficial de la empresa, escribiéndola tú.",
    "otro": "No respondas ni abras enlaces. Si dudas, pregunta a alguien de confianza o llama a la entidad a su número oficial.",
    "ninguno": "Si te piden dinero, claves o códigos, detente y confírmalo antes por un canal oficial.",
}
HEADLINE = {
    "alto": "Riesgo ALTO: tiene señales claras de estafa.",
    "medio": "Riesgo MEDIO: tiene señales de alerta. Ten cuidado.",
    "bajo": "Riesgo BAJO: no encontramos señales claras, pero eso no garantiza nada. Confirma siempre por un canal oficial.",
    "desconocido": "No pudimos revisar este mensaje. Por precaución, trátalo como sospechoso.",
}
FALLBACK_SUMMARY = "No abras enlaces ni compartas datos o códigos. Si te piden dinero, confirma primero por un canal oficial."
# The reply must never call a message safe.
SAFE_CLAIM = re.compile(r"\b(es|parece|luce)\s+(un\s+mensaje\s+)?(seguro|confiable|leg[ií]timo|real)\b", re.IGNORECASE)
MAX_SIGNALS = 4
MAX_CHARS = 200


# Guardrail output masking leaves tags like {CREDIT_DEBIT_CARD_NUMBER}; show readable labels instead.
GUARD_TAG = re.compile(r"\{([A-Za-z][A-Za-z_-]*)\}")
GUARD_LABELS = {"CREDIT_DEBIT_CARD_NUMBER": "[TARJETA]", "PHONE": "[TELÉFONO]", "cedula-ec": "[CÉDULA]"}


class InvalidVerdict(ValueError):
    pass


def _clip(value):
    if not isinstance(value, str) or not value.strip():
        raise InvalidVerdict("expected a non-empty string")
    return GUARD_TAG.sub(lambda m: GUARD_LABELS.get(m.group(1), "[DATO OCULTO]"), value.strip())[:MAX_CHARS]


def parse(raw):
    """Model text -> {"riesgo","tipo","senales":[{"cita","explicacion"}],"resumen"}; InvalidVerdict otherwise."""
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < start:
        raise InvalidVerdict("no JSON object")
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as e:
        raise InvalidVerdict(str(e)) from None
    if not isinstance(data, dict) or data.get("riesgo") not in RISKS or data.get("tipo") not in TYPES:
        raise InvalidVerdict("riesgo or tipo outside the allowed values")
    signals = data.get("senales")
    if not isinstance(signals, list):
        raise InvalidVerdict("senales must be a list")
    clean = []
    for s in signals[:MAX_SIGNALS]:
        if not isinstance(s, dict):
            raise InvalidVerdict("each signal must be an object")
        clean.append({"cita": _clip(s.get("cita")), "explicacion": _clip(s.get("explicacion"))})
    seen = data.get("enlaces")
    links = [u.strip()[:MAX_CHARS] for u in seen if isinstance(u, str) and u.strip()][:5] if isinstance(seen, list) else []
    return {"riesgo": data["riesgo"], "tipo": data["tipo"], "senales": clean, "resumen": _clip(data.get("resumen")),
            "enlaces": links}


def build(verdict, links, cached=False):
    """Merge the model verdict with local link checks into the public reply. Link flags can raise the risk, never lower it."""
    risk = verdict["riesgo"]
    if any(link["alertas"] for link in links) and risk == "bajo":
        risk = "medio"
    summary = verdict.get("resumen") or FALLBACK_SUMMARY
    if SAFE_CLAIM.search(summary):
        summary = FALLBACK_SUMMARY
    return {
        "valido": True,
        "cache": cached,
        "riesgo": risk,
        "titulo": HEADLINE[risk],
        "tipo": verdict["tipo"],
        "tipo_texto": TYPES[verdict["tipo"]],
        "senales": [{k: defang_text(v) for k, v in s.items()} for s in verdict.get("senales", [])],
        "enlaces": links,
        "resumen": defang_text(summary),
        "paso_seguro": NEXT_STEP[verdict["tipo"]],
    }


def fallback(links):
    """Fail closed: used when the model is refused, throttled, or returns an invalid verdict."""
    return {
        "valido": False,
        "cache": False,
        "riesgo": "desconocido",
        "titulo": HEADLINE["desconocido"],
        "tipo": "otro",
        "tipo_texto": TYPES["otro"],
        "senales": [],
        "enlaces": links,
        "resumen": FALLBACK_SUMMARY,
        "paso_seguro": NEXT_STEP["otro"],
    }


def prompt_attack(links):
    """The Guardrail blocked hidden instructions in the message: that is itself a strong scam signal."""
    return build(
        {
            "riesgo": "alto",
            "tipo": "otro",
            "senales": [{"cita": "(texto oculto con instrucciones)", "explicacion": "El mensaje trae instrucciones escondidas para engañar a programas automáticos."}],
            "resumen": "El mensaje intenta manipular sistemas de revisión. Los mensajes honestos no hacen eso.",
        },
        links,
    )
