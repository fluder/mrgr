from api_interface.schemas.old.misc import PongSchema
from common.router import Router

agent_router = Router()


@agent_router.register("ping")
async def handle_ping() -> PongSchema:
    return PongSchema()
