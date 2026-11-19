from uuid import UUID

from fastapi import APIRouter, status
from sqlalchemy import select

from app.api.deps import DbSession, WorkspaceCtx, get_scoped
from app.models import Channel, Notification
from app.schemas.conversation import ChannelCreate, ChannelOut, ChannelUpdate

router = APIRouter(prefix="/workspaces/{workspace_id}/channels", tags=["channels"])

# Channels that need official platform approval before a real connection is possible.
REQUIRES_APPROVAL = {"instagram", "facebook", "whatsapp", "tiktok"}


@router.get("", response_model=list[ChannelOut])
def list_channels(ctx: WorkspaceCtx, db: DbSession):
    return db.scalars(select(Channel).where(Channel.workspace_id == ctx.id).order_by(Channel.created_at)).all()


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
def create_channel(payload: ChannelCreate, ctx: WorkspaceCtx, db: DbSession):
    """Add a channel. All channels are MOCK (simulated) until real OAuth integrations exist."""
    ctx.require_role("admin")
    ch = Channel(
        workspace_id=ctx.id,
        type=payload.type,
        name=payload.name,
        status="connected",
        is_mock=True,
        config={"note": "Simulated channel - official API integration pending"}
        if payload.type in REQUIRES_APPROVAL
        else {},
    )
    db.add(ch)
    db.commit()
    db.refresh(ch)
    return ch


@router.patch("/{channel_id}", response_model=ChannelOut)
def update_channel(channel_id: UUID, payload: ChannelUpdate, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    ch = get_scoped(db, Channel, channel_id, ctx.id, "Channel")
    if payload.name is not None:
        ch.name = payload.name
    if payload.status is not None and payload.status != ch.status:
        ch.status = payload.status
        if payload.status == "disconnected":
            db.add(
                Notification(
                    workspace_id=ctx.id,
                    type="integration_disconnected",
                    title=f"{ch.name} disconnected",
                    body=f"The {ch.type} channel is disconnected; customers on it will not get replies.",
                )
            )
    db.commit()
    db.refresh(ch)
    return ch


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel(channel_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    ch = get_scoped(db, Channel, channel_id, ctx.id, "Channel")
    db.delete(ch)
    db.commit()
