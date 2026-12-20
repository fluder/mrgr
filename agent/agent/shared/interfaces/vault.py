from __future__ import annotations

from abc import ABC, abstractmethod


class IVault(ABC):
    @abstractmethod
    async def resolve(self, requirements: dict) -> dict: ...
