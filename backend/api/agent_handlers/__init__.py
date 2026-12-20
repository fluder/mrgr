from common.router import Router

from .default import agent_router as default_router
from .misc import agent_router as misc_router
from .notify import agent_router as notify_router

router = Router()
router.include(misc_router)
router.include(notify_router)
router.include(default_router)
