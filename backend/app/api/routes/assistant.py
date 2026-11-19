from fastapi import APIRouter, HTTPException, status

from app.api.deps import DbSession, WorkspaceCtx
from app.schemas.assistant import AssistantOut, AssistantUpdate
from app.services.conversations import get_assistant

router = APIRouter(prefix="/workspaces/{workspace_id}/assistant", tags=["assistant"])


@router.get("", response_model=AssistantOut)
def read_assistant(ctx: WorkspaceCtx, db: DbSession):
    a = get_assistant(db, ctx.id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assistant not found")
    return a


@router.patch("", response_model=AssistantOut)
def update_assistant(payload: AssistantUpdate, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    a = get_assistant(db, ctx.id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assistant not found")
    data = payload.model_dump(exclude_unset=True)
    if "handover_keywords" in data and data["handover_keywords"] is not None:
        data["handover_keywords"] = [k.strip().lower() for k in data["handover_keywords"] if k and k.strip()]
    for k, v in data.items():
        if v is not None:
            setattr(a, k, v)
    db.commit()
    db.refresh(a)
    return a
