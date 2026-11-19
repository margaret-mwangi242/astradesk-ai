"""Shared FastAPI dependencies: authentication and workspace isolation."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User, Workspace, WorkspaceMember

bearer = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]

ROLE_RANK = {"member": 1, "admin": 2, "owner": 3}


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized
    user_id = decode_access_token(credentials.credentials)
    if user_id is None:
        raise unauthorized
    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@dataclass
class WorkspaceContext:
    workspace: Workspace
    member: WorkspaceMember
    user: User

    @property
    def id(self) -> UUID:
        return self.workspace.id

    def require_role(self, role: str) -> None:
        if ROLE_RANK.get(self.member.role, 0) < ROLE_RANK[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient workspace role")


def get_workspace_context(workspace_id: UUID, db: DbSession, user: CurrentUser) -> WorkspaceContext:
    """Resolve the workspace from the path and verify the user belongs to it.

    Returns 404 (not 403) for workspaces the user is not a member of so that
    workspace ids cannot be probed.
    """
    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    workspace = db.get(Workspace, workspace_id) if member else None
    if member is None or workspace is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workspace not found")
    return WorkspaceContext(workspace=workspace, member=member, user=user)


WorkspaceCtx = Annotated[WorkspaceContext, Depends(get_workspace_context)]


def get_scoped(db: Session, model, obj_id: UUID, workspace_id: UUID, label: str):
    """Fetch an object by id only if it belongs to the workspace; 404 otherwise."""
    obj = db.scalar(select(model).where(model.id == obj_id, model.workspace_id == workspace_id))
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} not found")
    return obj
