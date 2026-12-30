from common import Observable
from agent.infra.engines.code_search import get_code_search_engine
from agent.shared.interfaces.project_container import IProjectContainer
from agent.shared.interfaces.sandbox_engine import ISandboxEngine
from .code_search.code_search_context import CodeSearchContext
from .sandbox import Sandbox


class SandboxContainer(Observable, IProjectContainer):
    sandbox: Sandbox
    code_search: CodeSearchContext

    def __init__(self, *, engine: ISandboxEngine, **data):
        super().__init__(
            sandbox=Sandbox(engine=engine, kind="container"),
            code_search=CodeSearchContext(get_code_search_engine(engine.cwd)),
            **data,
        )
