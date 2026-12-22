"""Genera i banner-immagine delle 4 sezioni (header con immagine, stile foto).

L'API v10 non espone gli header di categoria (client-only), quindi il banner
si pubblica come immagine **pinnata** in cima al primo canale di ogni sezione.
Uso:  python scripts/discord_bot/make_banners.py   (genera in out/banners/)
"""
import sys
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent.parent / "out" / "banners"

# (file, titolo, sottotitolo, colore sfondo)
SECTIONS = [
    ("banner_regole.png", "REGOLE", "🔴 vademecum del buon viaggio", (30, 32, 44)),
    ("banner_informazioni.png", "INFORMAZIONI", "💡 annunci & uscite", (24, 40, 58)),
    ("banner_chiacchierate.png", "CHIATTI", "💬 parla & condividi", (44, 30, 52)),
    ("banner_supporto.png", "SUPPORTO", "🛟 aprici un ticket", (52, 30, 30)),
]

W, H = 1280, 360


def _gradient(size, top, bottom):
    """Gradiente verticale liscio top->bottom."""
    from PIL import Image, ImageDraw
    W, H = size
    img = Image.new("RGB", size, top)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        d.line([(0, y), (W, y)], fill=col)
    return img


def make_banners() -> list:
    """Genera i 4 banner e ritorna i path (crea la dir out/banners/)."""
    from PIL import ImageDraw, Image
    import math

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    font_big = _font(110)
    font_small = _font(42)

    made = []
    for fname, title, sub, bg in SECTIONS:
        top = bg
        bottom = tuple(min(255, c + 40) for c in bg)
        img = _gradient((W, H), top, bottom)
        d = ImageDraw.Draw(img)
        # accento: triangolo diagonale in basso a destra, più chiaro
        accent = tuple(min(255, c + 70) for c in bg)
        d.polygon([(W, H - 160), (W, H), (W - 260, H)], fill=accent)
        d.polygon([(W, H - 110), (W, H - 40), (W - 180, H)], fill=tuple(min(255, c + 90) for c in bg))
        # testo
        d.text((64, 88), title, font=font_big, fill=(246, 246, 252))
        d.text((68, 244), sub, font=font_small, fill=(186, 190, 206))
        p = OUT_DIR / fname
        img.save(p)
        made.append(p)
    return made


def _font(size: int):
    from PIL import ImageFont
    for cand in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"):
        if Path(cand).exists():
            try:
                return ImageFont.truetype(cand, size)
            except Exception:
                continue
    return ImageFont.load_default()


if __name__ == "__main__":
    paths = make_banners()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for p in paths:
        print("generato:", p)


async def publish_banner(channel, banner_file: str) -> bool:
    """Pubblica il banner-sezione (immagine) PINNATO in cima a `channel`.

    Il banner deve stare PRIMA di qualsiasi testo del canale: si pubblica
    come primo messaggio e viene pinnato, quindi resta in cima anche dopo
    che il canale riceve altri post.

    Idempotenza per CONTENUTO, non solo per nome: se il PNG è stato
    rigenerato (size del file diversa dall'attachment pinnato), il post
    vecchio viene cancellato e il banner nuovo ripubblicato+pinnato —
    altrimenti il vecchio resterebbe in cima per sempre (bug 2026-12-22).

    `channel`: TextChannel (o mock con `.pins()`, `.send()`, `msg.pin()`).
    Ritorna True se pinnato (o già lo era), False se il PNG non esiste
    (nessun banner da generare). Testabile senza client (vedi test_banners.py).
    """
    import discord
    path = OUT_DIR / banner_file
    if not path.exists():
        return False
    file_size = path.stat().st_size

    stale = False
    for msg in await channel.pins(limit=50):
        att = next((a for a in msg.attachments if a.filename == banner_file), None)
        if att is None:
            continue
        att_size = getattr(att, "size", None)
        if att_size is None:
            # size non disponibile (mock legacy / payload assente): si assume
            # aggiornato — non si ripubblica (evita doppi pin a ogni avvio).
            return True
        if att_size == file_size:
            return True  # banner già in piedi
        stale = True
        break

    if stale:
        # Trova il post del vecchio banner e cancellalo (delete() in
        # discord.py 2.7.1 non accetta `reason` sui messaggi).
        for msg in await channel.pins(limit=50):
            if any(a.filename == banner_file for a in msg.attachments):
                try:
                    await msg.delete()
                except Exception:
                    pass
                break

    file_obj = discord.File(str(path), filename=banner_file)
    msg = await channel.send(content="", file=file_obj)
    await msg.pin()
    return True
