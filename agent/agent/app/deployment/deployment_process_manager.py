from __future__ import annotations

import uuid

from pydantic import Field

from common import Observable
from .deployment_process import DeploymentProcess
from agent.shared.exposure import ui_exposed


class DeploymentProcessManager(Observable):
    processes: dict[str, DeploymentProcess] = Field(default_factory=dict)

    @ui_exposed
    def begin(self, name: str) -> DeploymentProcess:
        previous = next((p for p in self.processes.values() if p.name == name), None)
        if previous is not None:
            previous.stop()
            del self.processes[previous.id]
        process = DeploymentProcess(id=str(uuid.uuid4()), name=name, output_lines=[], is_finished=False)
        self.processes[process.id] = process
        return process
