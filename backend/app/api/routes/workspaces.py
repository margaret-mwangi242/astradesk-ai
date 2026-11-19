from fastapi import APIRouter, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, WorkspaceCtx
from app.models import Assistant, Channel, Workspace, WorkspaceMember
from app.schemas.workspace import WorkspaceCreate, WorkspaceResponse, WorkspaceUpdate

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _out(ws: Workspace, role: str) -> WorkspaceResponse:
    data = WorkspaceResponse.model_validate(ws)
    data.role = role
    return data


@router.get("", response_model=list[WorkspaceResponse])
def list_workspaces(db: DbSession, user: CurrentUser):
    rows = db.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user.id)
        .order_by(Workspace.created_at)
    ).all()
    return [_out(ws, role) for ws, role in rows]


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(payload: WorkspaceCreate, db: DbSession, user: CurrentUser):
    ws = Workspace(**payload.model_dump())
    db.add(ws)
    db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="owner"))
    # Every workspace starts with its own assistant and a built-in test channel.
    db.add(
        Assistant(
            workspace_id=ws.id,
            name=f"{ws.name} Assistant",
            purpose=f"Answer customer questions for {ws.name} using the approved product catalogue.",
            instructions="Be helpful and accurate. Only mention products and prices from the approved catalogue.",
            status="active",
        )
    )
    db.add(Channel(workspace_id=ws.id, type="test", name="Test chat (simulator)", status="connected", is_mock=True))
    db.commit()
    db.refresh(ws)
    return _out(ws, "owner")


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
def get_workspace(ctx: WorkspaceCtx):
    return _out(ctx.workspace, ctx.member.role)


@router.patch("/{workspace_id}", response_model=WorkspaceResponse)
def update_workspace(payload: WorkspaceUpdate, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(ctx.workspace, k, v)
    db.commit()
    db.refresh(ctx.workspace)
    return _out(ctx.workspace, ctx.member.role)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("owner")
    db.delete(ctx.workspace)
    db.commit()
