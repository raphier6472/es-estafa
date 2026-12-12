"""Draw a synthetic scam SMS screenshot for tests. Fictional bank, reserved .example domain."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "sms_banco_ficticio.png"
LINES = [
    "Mensajes  ·  +1 555 0142",
    "",
    "BANCO EJEMPLAR DEL SUR: Su cuenta fue",
    "BLOQUEADA por actividad inusual. Para",
    "evitar la suspension definitiva verifique",
    "sus datos en las proximas 2 horas:",
    "https://bancoejemplar-verifica.example/login",
    "",
    "No responda a este mensaje.",
]

img = Image.new("RGB", (720, 520), "white")
draw = ImageDraw.Draw(img)
draw.rounded_rectangle((30, 90, 690, 470), radius=28, fill="#e9e9eb")
font = ImageFont.load_default(size=26)
y = 30
for i, line in enumerate(LINES):
    draw.text((50 if i else 30, y), line, fill="black", font=font)
    y += 48 if i == 0 else 40
OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT)
print(OUT, OUT.stat().st_size, "bytes")
