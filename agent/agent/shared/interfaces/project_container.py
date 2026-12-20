from abc import ABC

from .sandbox import ISandbox


class IProjectContainer(ABC):
    sandbox: ISandbox
