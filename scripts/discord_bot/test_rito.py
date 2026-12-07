"""Test unitari di rito.py. Mockiamo guild/membro per isolare la logica pura."""
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from rito import GuildRito


def _role(rid, name):
    """Un ruolo con .id/.name REALI (string/int).

    NB: `MagicMock(name=...)` imposta il nome interno del mock (repr), NON
    l'attributo `.name` — così `.name` sarebbe un sotto-mock, non la stringa,
    e `_find_role()` non matcherebbe mai. Costruiamo il mock e poi settiamo
    gli attributi per bene.
    """
    r = MagicMock()
    r.id = rid
    r.name = name
    return r


def _guild_membro(membro_id="1", has_role=False):
    """Costruttore per test: un membro che non ha/ha il ruolo 🔓 Membro."""
    guild = MagicMock()
    # ruoli: 0 = @everyone, 1 = 🔓 Membro
    guild.roles = [
        _role(0, "@everyone"),
        _role(1, "🔓 Membro"),
    ]
    guild.get_role = lambda rid: next((r for r in guild.roles if r.id == rid), None)

    membro = MagicMock()
    membro.id = membro_id
    membro.display_name = "ema"
    membro.bot = False
    membro.roles = [_role(1, "🔓 Membro")] if has_role else []
    add_calls = []
    membro.add_roles = AsyncMock(side_effect=lambda *roles, **kw: add_calls.append(roles))
    membro._add_calls = add_calls  # per assert
    guild.create_role = AsyncMock(return_value=_role(1, "🔓 Membro"))
    return guild, membro


@pytest.mark.asyncio
async def test_presentation_ok_sblocca_role():
    """RF4/RF6: 3+ parole e ruolo mancante → embed sigillo-rotto + add_roles chiamata."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "Ciao, sono ema, amo Jujutsu Kaisen")
    assert assegnato is True
    assert embed is not None
    assert "ema" in embed.title
    assert "Sigillo rotto" in embed.title
    membro.add_roles.assert_awaited_once()


@pytest.mark.asyncio
async def test_presentation_troppo_corta_non_sblocca():
    """RF4: 0-2 parole → embed breve (dammi 3 parole) + ruolo NON assegnato."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao")
    assert assegnato is False
    assert embed is not None
    assert "almeno 3 parole" in embed.description
    assert membro._add_calls == []  # add_roles non chiamata


@pytest.mark.asyncio
async def test_presentazione_di_borda():
    """RF5: 2 parole → non sblocca (non è 'già membro', è presentazione corta)."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao, ema")
    assert assegnato is False
    assert embed is not None
    assert "almeno 3 parole" in embed.description


@pytest.mark.asyncio
async def test_membro_gia_sbloccato_ignora_presentation():
    """RF5: ha già il ruolo → embed 'Sei già uno dei nostri', add_roles NON chiamata."""
    guild, membro = _guild_membro(has_role=True)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao sono ema amo Naruto")
    assert assegnato is False
    assert embed is not None
    assert "Sei già uno dei nostri" in embed.title
    assert membro._add_calls == []


@pytest.mark.asyncio
async def test_join_restituisce_embed_di_benvenuto():
    """Il join → embed otaku di benvenuto (test: ritorna embed con il nome e 🍥)."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed = await r.on_member_join(membro)
    assert embed is not None
    assert "ema" in embed.title
    assert "🍥" in embed.description


@pytest.mark.asyncio
async def test_ruolo_mancante_venne_creato_once():
    """RF1: se il ruolo 🔓 Membro NON esiste, on_message_in_welcome lo crea (call a create_role)."""
    guild, membro = _guild_membro(has_role=False)
    # il ruolo in questo scenario NON è in guild.roles: forzata la creazione
    guild.roles = [MagicMock(id=0, name="@everyone")]
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao sono ema")
    assert assegnato is True
    guild.create_role.assert_awaited()
    assert "Sigillo rotto" in embed.title


@pytest.mark.asyncio
async def test_gate_regole_rifiuta_se_non_accettate():
    """Gate: regole NON accettate → embed 'manca un passo', ruolo NON assegnato."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, "100", "1", regole_accepted=lambda uid: False)
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao sono ema amo Naruto")
    assert assegnato is False
    assert membro._add_calls == []
    assert "🔒" in embed.title
    assert "Regole" in embed.description


@pytest.mark.asyncio
async def test_gate_regole_lascia_passare_se_accettate():
    """Gate: regole accettate → il Rito sblocca come prima."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, "100", "1", regole_accepted=lambda uid: True)
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao sono ema amo Naruto")
    assert assegnato is True
    assert "Sigillo rotto" in embed.title
    membro.add_roles.assert_awaited_once()


@pytest.mark.asyncio
async def test_gate_regole_prima_del_conteggio_parole():
    """Ordine del Rito: regole PRIMA della presentazione — messaggio corto e
    regole non accettate → embed regole (non 'dammi 3 parole')."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, "100", "1", regole_accepted=lambda uid: False)
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao")
    assert assegnato is False
    assert "🔒" in embed.title
    assert "parole" not in embed.description.lower()


@pytest.mark.asyncio
async def test_gate_nessuno_comportamento_legacy():
    """regole_accepted=None (default): il gate è spento, tutto come prima."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, "100", "1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao sono ema")
    assert assegnato is True
