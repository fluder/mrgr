from .account import AccountSchema, EditableAccountSchema
from .project import ProjectSchema, ProjectStreamEventSchema
from .file_entry import FileEntrySchema, FileEntryStreamEventSchema
from .deployment_service import DeploymentServiceSchema, DeploymentServiceStreamEventSchema
from .stream import StreamPushRequestSchema, StreamPushResponseSchema
from app.entities import Account, Project, FileEntry, DeploymentService

ENTITY_SCHEMA_MAPPING = {
    Account: AccountSchema,
    Project: ProjectSchema,
    FileEntry: FileEntrySchema,
    DeploymentService: DeploymentServiceSchema,
}
