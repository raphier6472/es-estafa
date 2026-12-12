"""Find links in a message and flag the risky ones. Never opens or resolves a link."""
import ipaddress
import re

SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co", "cutt.ly", "is.gd", "goo.gl", "ow.ly", "rb.gy",
    "shorturl.at", "t.ly", "tiny.cc", "s.id", "rebrand.ly", "buff.ly", "acortar.link", "wa.link",
}
# Words scam domains add to look official.
ALARM_WORDS = (
    "verifica", "seguridad", "segur", "login", "actualiza", "soporte", "premio", "bloque",
    "desbloque", "confirma", "valida", "reactiva", "cliente", "pago", "entrega", "aduana",
)
# Brands people get impersonated as, with their real domains. A brand name inside any other domain is a look-alike.
BRANDS = {
    "pichincha": ("pichincha.com",),
    "produbanco": ("produbanco.com", "produbanco.com.ec"),
    "bancoguayaquil": ("bancoguayaquil.com",),
    "pacifico": ("bancodelpacifico.com",),
    "servientrega": ("servientrega.com.ec", "servientrega.com"),
    "paypal": ("paypal.com",),
    "netflix": ("netflix.com",),
    "whatsapp": ("whatsapp.com", "whatsapp.net"),
    "amazon": ("amazon.com",),
    "apple": ("apple.com",),
    "microsoft": ("microsoft.com",),
}
LEET = str.maketrans("013457", "oleast")

_TLDS = (
    "com|net|org|info|biz|xyz|top|ly|co|io|me|link|click|online|site|ec|app|gl|gd|cc|ru|cn|"
    "tk|ml|ga|cf|gq|ws|is|to|live|shop|store|vip|lat|mx|pe|ar|cl|es|us|example"
)
URL_RE = re.compile(
    rf"(?:https?://|www\.)[^\s<>\"']+|\b(?:[\w-]+\.)+(?:{_TLDS})\b(?:/[^\s<>\"']*)?",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _host(url):
    rest = re.sub(r"^[a-z]+://", "", url, flags=re.IGNORECASE)
    host = re.split(r"[/?#]", rest, maxsplit=1)[0].rsplit("@", 1)[-1]
    if host.startswith("["):  # [IPv6]:port
        return host[1:].split("]", 1)[0].lower()
    return host.rsplit(":", 1)[0].rstrip(".").lower() if host.count(":") == 1 else host.lower()


def defang(url):
    url = re.sub(r"^http", "hxxp", url, flags=re.IGNORECASE)
    return url.replace(".", "[.]")


def defang_text(text):
    """Defang every link inside free text (model quotes and summaries)."""
    return URL_RE.sub(lambda m: defang(m.group(0)), text)


def flags_for(host):
    flags = []
    if host in SHORTENERS:
        flags.append("Es un enlace acortado: esconde a dónde te lleva.")
    try:
        ipaddress.ip_address(host)
        flags.append("Usa números (una dirección IP) en lugar de un nombre: los bancos no hacen eso.")
    except ValueError:
        pass
    if "xn--" in host or not host.isascii():
        flags.append("Usa letras de otros alfabetos para imitar un nombre conocido.")
    plain = host.translate(LEET).replace("-", "")
    for brand, official in BRANDS.items():
        if brand in plain and not any(host == d or host.endswith("." + d) for d in official):
            flags.append(f"Imita el nombre de {brand}, pero no es su página oficial.")
            break
    if any(w in host for w in ALARM_WORDS) and host not in SHORTENERS:
        flags.append("El nombre de la página usa palabras como 'verifica' o 'seguridad' para parecer oficial.")
    return flags


def scan(text):
    """Return [{"url": defanged, "alertas": [...]}] for each distinct link, in order."""
    text = EMAIL_RE.sub(" ", text)
    seen, out = set(), []
    for m in URL_RE.finditer(text):
        url = m.group(0).rstrip(".,;:!?)»”")
        if url.lower() in seen:
            continue
        seen.add(url.lower())
        out.append({"url": defang(url), "alertas": flags_for(_host(url))})
    return out
