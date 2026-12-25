from typing import Any

from .db import Tx

_HIDE = {"password", "api_key", "key", "secrets", "token", "phone", "email", "value", "body"}


async def record(tx: Tx, actor: str, action: str, entity: str | None = None, entity_id: Any = None,
                 actor_id: Any = None, ip: str | None = None, **detail: Any) -> None:
    """Who did what. Contact details and secrets are recorded as changed, never copied in."""
    clean = {k: ("(changed)" if k in _HIDE else v) for k, v in detail.items()}
    await tx.insert("audit_log", actor=actor, actor_id=actor_id, action=action, entity=entity,
                    entity_id=str(entity_id) if entity_id else None, detail=clean, ip=ip)
