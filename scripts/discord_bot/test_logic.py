"""Test per le funzioni pure del bot (senza client Discord)."""
import sys
from pathlib import Path
from types import SimpleNamespace

# scripts/discord_bot non è un package: aggiungiamo la dir di quest'archivio
# al path così `import logic` / `import config` risolvono.
sys.path.insert(0, str(Path(__file__).parent))

from logic import resolve_user_id


def test_resolve_user_id():
    member = SimpleNamespace(id="42")
    assert resolve_user_id(member) == "42"
