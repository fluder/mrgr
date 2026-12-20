from common import Observable
from agent.infra.engines.code_search import get_code_search_engine
from agent.infra.engines.tech_debt import get_tech_debt_engine
from agent.shared.interfaces.project_container import IProjectContainer
from agent.shared.interfaces.sandbox_engine import ISandboxEngine
from .code_search.code_search_context import CodeSearchContext
from .tech_debt.tech_debt_context import TechDebtContext
from .sandbox import Sandbox


class SandboxContainer(Observable, IProjectContainer):
    sandbox: Sandbox
    tech_debt: TechDebtContext
    code_search: CodeSearchContext

    def __init__(self, *, engine: ISandboxEngine, **data):
        sandbox = Sandbox(engine=engine, kind="container")
        super().__init__(
            sandbox=sandbox,
            tech_debt=TechDebtContext(get_tech_debt_engine(engine.cwd), sandbox),
            code_search=CodeSearchContext(get_code_search_engine(engine.cwd)),
            **data,
        )
        self.tech_debt._start()
