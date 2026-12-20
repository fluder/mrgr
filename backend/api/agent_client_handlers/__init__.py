from common.router import Router

from .default import agent_client_router as default_router
from .misc import agent_client_router as misc_router
from .presence import agent_client_router as presence_router

router = Router()
router.include(misc_router)
router.include(presence_router)
router.include(default_router)
