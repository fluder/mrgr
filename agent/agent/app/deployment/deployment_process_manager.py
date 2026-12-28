from __future__ import annotations

import uuid
from typing import Callable

from pydantic import Field, PrivateAttr

from common import Observable
from .deployment_process import DeploymentProcess
from agent.shared.exposure import ui_exposed

_FINISHED_READS = 4  # finished log reads kept per service


class DeploymentProcessManager(Observable):
    processes: dict[str, DeploymentProcess] = Field(default_factory=dict)
    _session_label: Callable[[str], str] = PrivateAttr(default=None)

    @ui_exposed
    def begin(self, name: str) -> DeploymentProcess:
        previous = next((p for p in self.processes.values() if p.name == name), None)
        if previous is not None:
            previous.stop()
            del self.processes[previous.id]
        process = DeploymentProcess(id=str(uuid.uuid4()), name=name, output_lines=[], is_finished=False)
        self.processes[process.id] = process
        return process

    def begin_read(self, name: str, caller: str | None) -> DeploymentProcess:
        """A process beside the others of its name: it ends none of them. The last finished ones stay,
        their readers may still fetch the output."""
        finished = [p.id for p in self.processes.values() if p.name == name and p.is_finished]
        for process_id in finished[:-_FINISHED_READS]:
            del self.processes[process_id]
        process = DeploymentProcess(id=str(uuid.uuid4()), name=name, output_lines=[], is_finished=False,
                                    owner=self._session_label(caller) if caller else None)
        self.processes[process.id] = process
        return process
