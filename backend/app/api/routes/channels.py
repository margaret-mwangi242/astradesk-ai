import secrets
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import DbSession, WorkspaceCtx, get_scoped
from app.core.config import settings
from app.models import Channel, Notification
from app.schemas.conversation import ChannelCreate, ChannelOut, ChannelUpdate

router = APIRouter(prefix="/workspaces/{workspace_id}/channels", tags=["channels"])

# Channels that need official platform approval before a real connection is possible.
REQUIRES_APPROVAL = {"instagram", "facebook", "whatsapp", "tiktok"}
# Channels AstraDesk can run for real without third-party approval.
REAL_CHANNELS = {"website"}


def new_public_token() -> str:
    return "wdg_" + secrets.token_urlsafe(24)


def embed_snippet(token: str) -> str:
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f'<script src="{base}/widget/loader.js" data-astradesk-token="{token}" async></script>'


def channel_out(ch: Channel) -> ChannelOut:
    out = ChannelOut.model_validate(ch)
    out.allowed_origins = list((ch.config or {}).get("allowed_origins", []))
    if ch.type == "website" and ch.public_token:
        out.embed_snippet = embed_snippet(ch.public_token)
        out.demo_url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/widget/demo?token={ch.public_token}"
    return out


@router.get("", response_model=list[ChannelOut])
def list_channels(ctx: WorkspaceCtx, db: DbSession):
    rows = db.scalars(select(Channel).where(Channel.workspace_id == ctx.id).order_by(Channel.created_at)).all()
    return [channel_out(c) for c in rows]


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
def create_channel(payload: ChannelCreate, ctx: WorkspaceCtx, db: DbSession):
    """Add a channel. Website chat is real; social channels are MOCK until official integrations exist."""
    ctx.require_role("admin")
    if payload.type == "test":
        raise HTTPException(422, "The test channel is created automatically")
    is_real = payload.type in REAL_CHANNELS
    ch = Channel(
        workspace_id=ctx.id,
        type=payload.type,
        name=payload.name,
        status="connected",
        is_mock=not is_real,
        public_token=new_public_token() if payload.type == "website" else None,
        config={"allowed_origins": []}
        if payload.type == "website"
        else {"note": "Simulated channel - official API integration pending"}
        if payload.type in REQUIRES_APPROVAL
        else {},
    )
    db.add(ch)
    db.commit()
    db.refresh(ch)
    return channel_out(ch)


@router.patch("/{channel_id}", response_model=ChannelOut)
def update_channel(channel_id: UUID, payload: ChannelUpdate, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    ch = get_scoped(db, Channel, channel_id, ctx.id, "Channel")
    if payload.name is not None:
        ch.name = payload.name
    if payload.allowed_origins is not None:
        if ch.type != "website":
            raise HTTPException(422, "Allowed origins apply to website channels only")
        ch.config = {**(ch.config or {}), "allowed_origins": payload.allowed_origins}  # new dict -> change tracked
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
    return channel_out(ch)


@router.post("/{channel_id}/rotate-token", response_model=ChannelOut)
def rotate_token(channel_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    """Issue a new widget token. The old embed code stops working immediately."""
    ctx.require_role("admin")
    ch = get_scoped(db, Channel, channel_id, ctx.id, "Channel")
    if ch.type != "website":
        raise HTTPException(422, "Only website channels have a widget token")
    ch.public_token = new_public_token()
    db.commit()
    db.refresh(ch)
    return channel_out(ch)


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel(channel_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    ch = get_scoped(db, Channel, channel_id, ctx.id, "Channel")
    if ch.type == "test":
        raise HTTPException(422, "The test channel cannot be removed")
    db.delete(ch)
    db.commit()
