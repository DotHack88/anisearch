"""Piano idempotente di riorganizzazione delle stanze in 4 sezioni/categorie.

Riproduce la struttura della foto di riferimento:
  🔴 REGOLE        -> regole
  💡 INFORMAZIONI  -> benvenuto, notifiche
  💬 CHIATTI       -> anime-talk, watchlist
  🛟 SUPPORTO      -> supporto

Qui vive la LOGICA PURA (`plan_layout`, testabile). Il comando `/organizza`
in main.py applica il piano: crea le categorie mancanti, pubblica i banner
(in cima) e sposta i canali già esistenti nella loro categoria.

ORDINE DI APPLICAZIONE del piano (l'applicatore lo esegue in sequenza):
  1. `banner`      — l'immagine pinnata in cima al PRIMO canale della
                     sezione (prima del testo, quindi resta in cima);
  2. `create_category` — le categorie mancanti IN FONDO (position alta);
  3. `move`        — i canali nella categoria giusta, IN FONDO alla
                     categoria (position = numero di canali già lì), così
                     non saltano in cima come fa Discord di default.

I nomi dei canali in Discord sono SANITIZZATI ('📬 Benvenuto' -> '📬-benvenuto'),
quindi il matching si fa sulla forma normalizzata (emoji tolte, lower, spazi->'-').
"""
import re

# Ordine delle categorie (come la foto) + emoji per intestazione.
CATEGORY_ORDER = [
    {"key": "regole", "name": "🔴 REGOLE"},
    {"key": "informazioni", "name": "💡 INFORMAZIONI"},
    {"key": "chiacchierate", "name": "💬 CHIATTI"},
    {"key": "supporto", "name": "🛟 SUPPORTO"},
]

# Dove va ogni canale (normalizzato). Non c'è -> non si tocca.
CHANNEL_TARGET = {
    "regole": "regole",
    "benvenuto": "informazioni",
    "notifiche": "informazioni",
    "anime-talk": "chiacchierate",
    "watchlist": "chiacchierate",
    "supporto": "supporto",
}

# Banner (immagini in out/banners/) per sezione: va pinnato in cima al
# PRIMO canale della sezione. L'ordine qui = l'ordine dei canali nella
# categoria (il banner è del "primo" canale che la categoria contiene).
BANNER = {
    "regole": "banner_regole.png",
    "informazioni": "banner_informazioni.png",
    "chiacchierate": "banner_chiacchierate.png",
    "supporto": "banner_supporto.png",
}


def banner_for_category(key: str, channels_in_category: list) -> tuple:
    """Ritorna (banner_file, nome_canale) per il primo canale della sezione,
    o None se nessun canale della sezione esiste ancora (niente a cui pinnare).

    "Primo canale" = il primo in ordine di NOME (deterministico): coincide
    con la testa della categoria dopo /organizza, che muove i canali in
    fondo nell'ordine sorted() — quindi il canale più 'in alto' nella
    sezione è proprio quello con nome più piccolo.
    """
    if key not in BANNER:
        return None
    for c in sorted(channels_in_category):
        if CHANNEL_TARGET.get(c) == key:
            return BANNER[key], c
    return None


def norm_name(name: str) -> str:
    """Forma confrontabile: via emoji/caratteri non-word, lower, spazi->'-',
    dash ai bordi tolti.

    Discord sanitizza '📬 Benvenuto' -> '📬-benvenuto'; qui 'benvenuto'.
    """
    s = re.sub(r"[^\w\s-]", "", name or "")
    s = re.sub(r"\s+", "-", s.strip().lower())
    return s.strip("-")


def plan_layout(existing_categories: set, existing_channels: set) -> list:
    """Ritorna l'elenco delle operazioni da eseguire, IN ORDINE DI APPLICAZIONE.

    Input: due insiemi di NOMI NORMALIZZATI (emoji tolte).
    Output: lista di dict (si applica nel dato; l'applicatore non riordina):
      {"kind": "banner", "category":..., "channel":..., "banner":...}
      {"kind": "create_category", "key":..., "name":..., "position":...}
      {"kind": "move", "channel":..., "category":..., "position":...}

    Ordine: 1) banner (in cima al primo canale della sezione), 2) categorie
    mancanti IN FONDO, 3) move IN FONDO alla categoria.
    """
    existing_categories = {norm_name(c) for c in existing_categories}
    existing_channels = {norm_name(c) for c in existing_channels}

    ops = []

    # 1) BANNER: immagine pinnata in cima al primo canale di ogni sezione.
    #    Va PRIMA dei move: il canale è ancora dove sta; l'immagine pinnata
    #    resta comunque in cima (il pin non è una posizione nel flusso).
    for cat in CATEGORY_ORDER:
        chans_in_cat = [c for c in existing_channels if CHANNEL_TARGET.get(c) == cat["key"]]
        b = banner_for_category(cat["key"], chans_in_cat)
        if b:
            banner_file, chan = b
            ops.append({"kind": "banner", "category": cat["key"],
                        "channel": chan, "banner": banner_file})

    # 2) CATEGORIE mancanti, IN FONDO: position = numero di categorie già
    #    presenti + indice relativo (crescente nell'ordine CATEGORY_ORDER).
    #    La position è relativa alle SOLE categorie (Discord conta i
    #    categorie separatamente dai canali nella barra laterale).
    cat_base = len(existing_categories)
    for i, cat in enumerate(CATEGORY_ORDER):
        if cat["key"] not in existing_categories:
            ops.append({"kind": "create_category", "key": cat["key"],
                        "name": cat["name"], "position": cat_base + i})

    # 3) MOVE: ogni canale nella sua categoria. La posizione in FONDO viene
    #    calcolata a RUNTIME da /organizza (contando i canali già nella
    #    categoria), così non serve un counter statico e il piano resta
    #    robusto se altre stanze entrano/escano tra due run.
    for chan in sorted(existing_channels):
        target = CHANNEL_TARGET.get(chan)
        if not target:
            continue
        ops.append({"kind": "move", "channel": chan, "category": target})
    return ops
