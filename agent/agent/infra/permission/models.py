import fnmatch
from dataclasses import dataclass, field


@dataclass
class Permission:
    action: str

    def matches(self, other: "Permission") -> bool:
        """Check if this (granted) permission covers `other` (requested). Glob matching on all fields."""
        if type(self) is not type(other):
            return False
        return self._matches(other)

    def to_dict(self) -> dict:
        return {"type": type(self).__name__, **{k: v for k, v in vars(self).items()}}

    def _matches(self, other: "Permission") -> bool:
        return fnmatch.fnmatch(other.action, self.action)


@dataclass
class DeploymentPermission(Permission):
    service: str = "*"
    env: str = "*"

    def _matches(self, other: "DeploymentPermission") -> bool:
        return (
            fnmatch.fnmatch(other.action, self.action)
            and fnmatch.fnmatch(other.service, self.service)
            and fnmatch.fnmatch(other.env, self.env)
        )


@dataclass
class BrowserPermission(Permission):
    browser_id: str = "*"

    def _matches(self, other: "BrowserPermission") -> bool:
        return fnmatch.fnmatch(other.action, self.action) and fnmatch.fnmatch(other.browser_id, self.browser_id)


@dataclass
class TerminalPermission(Permission):
    terminal_id: str = "*"

    def _matches(self, other: "TerminalPermission") -> bool:
        return fnmatch.fnmatch(other.action, self.action) and fnmatch.fnmatch(other.terminal_id, self.terminal_id)


PERMISSION_TYPES: dict[str, type[Permission]] = {
    "deployment": DeploymentPermission,
    "browser": BrowserPermission,
    "terminal": TerminalPermission,
}
