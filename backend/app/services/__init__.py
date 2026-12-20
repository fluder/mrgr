def or_not_found(result):
    if result is None:
        raise NotFound("Not found")
    return result


def check_account(result, account_id):
    if account_id and result and result.account_id != account_id:
        raise Forbidden("Entity is for different account")


from app.exceptions import Forbidden, NotFound
from .projects import *
from .accounts import *
from .login import *
from .file_entries import *
from .deployment_services import *
from .notifications import *
