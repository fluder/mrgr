from __future__ import annotations

import os
from typing import Optional

import agent.settings as settings
from agent.shared.interfaces.deployment_engine import IDeploymentEngine
from agent.utils import to_abs


def detect_deployment_engine(path: Optional[str]) -> Optional[IDeploymentEngine]:
    if not path:
        return None
    abs_path = to_abs(path, settings.ROOT_FOLDER)
    if os.path.isdir(os.path.join(abs_path, "_stack")):
        from agent.infra.engines.deployment.dtool.dtool import DToolDeploymentEngine
        return DToolDeploymentEngine(project_dir=abs_path)
    for name in ("docker-compose.yml", "docker-compose.yaml"):
        compose_file = os.path.join(abs_path, name)
        if os.path.isfile(compose_file):
            from agent.infra.engines.deployment.docker_compose.docker_compose import DockerComposeDeploymentEngine
            return DockerComposeDeploymentEngine(compose_file=compose_file)
    return None
