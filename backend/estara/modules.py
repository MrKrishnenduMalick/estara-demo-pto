"""Loads every module, so its records, jobs and tools are registered in each process."""
from . import realestate
from .agents import router as agents
from .crm import followup, messaging, reports
from .crm import router as crm
from .identity import auth
from .identity import router as identity
from .knowledge import router as knowledge
from .llm import router as llm
from .platform import crud, integrations
from .realestate import dograh_bridge
from .telephony import router as telephony

ROUTERS = [auth.router, identity.router, crm.router, realestate.router, dograh_bridge.router, knowledge.router, llm.router, agents.router, telephony.router, followup.router, followup.public, reports.router, integrations.router, crud.router]
__all__ = ["ROUTERS", "followup", "messaging"]
