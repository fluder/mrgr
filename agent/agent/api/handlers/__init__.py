from common.router import Router

from .old.proxy import router as proxy_router
from .rpc import router as rpc_router
from .session import router as session_router

router = Router()
router.include(session_router)
router.include(rpc_router)
router.include(proxy_router)
