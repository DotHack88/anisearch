"""Test per sections.py — piano idempotente di riorganizzazione in categorie.

`plan_layout(existing_categories, existing_channels)` riceve due insiemi di
NOMI NORMALIZZATI (emoji tolte, lower, spazi→'-') e produce le operazioni da
fare: categorie da creare (quelle mancanti) + canali da spostare nella
categoria giusta. Testabile senza Discord.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from sections import plan_layout, CATEGORY_ORDER, CHANNEL_TARGET, norm_name


def test_norm_name():
    assert norm_name("📬 Benvenuto") == "benvenuto"
    assert norm_name("📬-benvenuto") == "benvenuto"
    assert norm_name("🔍 Supporto") == "supporto"


def test_category_order_e_4():
    assert [c["key"] for c in CATEGORY_ORDER] == ["regole", "informazioni", "chiacchierate", "supporto"]


def test_plan_crea_tutte_le_categorie_se_mancano():
    plan = plan_layout(set(), set())
    created = [op for op in plan if op["kind"] == "create_category"]
    assert [op["key"] for op in created] == [c["key"] for c in CATEGORY_ORDER]


def test_plan_idempotente_categorie():
    cats = {c["key"] for c in CATEGORY_ORDER}  # tutte presenti (normalizzate)
    plan = plan_layout(cats, set())
    assert [op for op in plan if op["kind"] == "create_category"] == []


def test_plan_sposta_i_canali_ne_loro_categorie():
    # canali RITO già nel server (normalizzati)
    chans = {"benvenuto", "regole", "notifiche", "anime-talk", "watchlist", "supporto"}
    plan = plan_layout({c["key"] for c in CATEGORY_ORDER}, chans)
    moves = {op["channel"]: op["category"] for op in plan if op["kind"] == "move"}
    assert moves["regole"] == "regole"
    assert moves["benvenuto"] == CHANNEL_TARGET["benvenuto"]
    assert moves["notifiche"] == CHANNEL_TARGET["notifiche"]
    assert moves["anime-talk"] == "chiacchierate"
    assert moves["supporto"] == "supporto"
    # canale non-RITO non viene toccato
    assert "generale" not in moves


def test_plan_ignora_canali_ignoti():
    plan = plan_layout({c["key"] for c in CATEGORY_ORDER}, {"canale-qualsiasi"})
    assert [op for op in plan if op["kind"] == "move"] == []


def test_plan_mancanti_categorie_nessun_move():
    # se la categoria di destinazione non c'è (e non si crea), non spostare
    plan = plan_layout(set(), {"anime-talk"})
    # la categoria 'chiacchierate' viene creata (mancante), quindi il move c'è
    moved = [op for op in plan if op["kind"] == "move"]
    assert any(op["channel"] == "anime-talk" for op in moved)


# ---- BANNER: immagini pinnate in cima al primo canale di ogni sezione ----

def test_plan_banner_ops_solo_se_canale_esiste():
    # banner 'regole' solo se il canale esiste; le altre sezioni senza canale → niente banner
    plan = plan_layout({c["key"] for c in CATEGORY_ORDER}, {"regole"})
    banner = [op for op in plan if op["kind"] == "banner"]
    assert len(banner) == 1
    assert banner[0]["category"] == "regole"
    assert banner[0]["channel"] == "regole"
    assert banner[0]["banner"] == "banner_regole.png"
    # Il banner NON crea il canale: il canale è già presente e resta lì
    # (la categoria 'regole' non viene creata perché già esistente qui).
    assert not any(op["kind"] == "create_category" and op["key"] == "regole" for op in plan)


def test_plan_banner_idempotente():
    plan = plan_layout({c["key"] for c in CATEGORY_ORDER},
                       {"regole", "benvenuto", "notifiche", "anime-talk", "watchlist", "supporto"})
    banner = [op for op in plan if op["kind"] == "banner"]
    assert [op["category"] for op in banner] == ["regole", "informazioni", "chiacchierate", "supporto"]
    assert [op["channel"] for op in banner] == ["regole", "benvenuto", "anime-talk", "supporto"]


def test_plan_banner_ordinato_prima_dei_move():
    # il banner va applicato PRIMA dei move: l'applicatore lo esegue nel
    # piano così come generato (le op 'banner' vengono prima)
    plan = plan_layout({c["key"] for c in CATEGORY_ORDER},
                       {"regole", "benvenuto", "anime-talk", "supporto"})
    kinds = [op["kind"] for op in plan]
    first_banner = kinds.index("banner")
    first_move = next(i for i, k in enumerate(kinds) if k == "move")
    assert first_banner < first_move


def test_plan_position_categorie_e_canali():
    # Le categorie create vanno IN FONDO: position = numero di categorie già
    # presenti + indice (crescente). I move NON hanno position nel piano:
    # /organizza la calcola a runtime (contando i canali già nella categoria).
    plan = plan_layout(set(), {"regole", "benvenuto", "notifiche", "anime-talk", "watchlist", "supporto"})
    cat_positions = {op["key"]: op["position"] for op in plan if op["kind"] == "create_category"}
    for a, b in [("regole", "informazioni"), ("informazioni", "chiacchierate"), ("chiacchierate", "supporto")]:
        assert cat_positions[a] < cat_positions[b]
    # i move sono senza position (il bottom viene calcolato a runtime)
    moves = [op for op in plan if op["kind"] == "move"]
    assert all("position" not in op for op in moves)
    # i banner sono in cima (prima del primo move)
    kinds = [op["kind"] for op in plan]
    if "banner" in kinds:
        assert kinds.index("banner") < kinds.index("move")
