"""Funzioni pure del bot AniSearch.

Niente dipendenza dal client Discord: ogni qui' è testabile senza
`discord`. I comandi in `main.py` sono thin wrapper su queste funzioni.
"""


def resolve_user_id(member) -> str:
    """L'id Discord del chiamante, come stringa.

    È la chiave per `resolve_user_by_discord` / `unlink_discord` del
    backend.
    """
    return str(member.id)
