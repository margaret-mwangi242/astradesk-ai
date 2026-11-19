"""Workspace team management: members, roles and invitations.

Role rules (rank: owner 3 > admin 2 > member 1):
* Anyone in the workspace can see the member list.
* Inviting requires admin+, and you can only grant a role *below* your own
  (owners invite admins/members, admins invite members).
* Only owners change roles; the owner role itself cannot be granted or removed here.
* Admins+ can remove members ranked below them; anyone except the owner can leave.

Invitation tokens are random, shown once, stored only as SHA-256 hashes,
expire after 7 days and can only be accepted by a logged-in user whose email
matches the invitation.
"""

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select, update

from app.api.deps import ROLE_RANK, CurrentUser, DbSession, WorkspaceCtx
from app.core.config import settings
from app.models import Conversation, Invitation, User, Workspace, WorkspaceMember
from app.models._common import utcnow

router = APIRouter(tags=["team"])

INVITE_TTL = timedelta(days=7)


# --------------------------------------------------------------------------- schemas


class MemberOut(BaseModel):
    id: UUID  # membership id
    user_id: UUID
    full_name: str
    email: str
    role: str
    joined_at: datetime
    is_you: bool


class MemberUpdate(BaseModel):
    role: Literal["admin", "member"]


class InvitationCreate(BaseModel):
    email: EmailStr
    role: Literal["admin", "member"] = "member"


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: str
    invited_by: str | None
    created_at: datetime
    expires_at: datetime
    # Only present in the response that creates the invitation.
    invite_url: str | None = None


class InvitationPreview(BaseModel):
    workspace_name: str
    invited_by: str | None
    email: str
    role: str
    expires_at: datetime


class AcceptResult(BaseModel):
    workspace_id: UUID
    role: str


# --------------------------------------------------------------------------- helpers


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _invite_out(inv: Invitation, inviter: str | None, url: str | None = None) -> InvitationOut:
    return InvitationOut(
        id=inv.id,
        email=inv.email,
        role=inv.role,
        invited_by=inviter,
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        invite_url=url,
    )


def _pending_invite_by_token(db, token: str) -> Invitation:
    inv = db.scalar(select(Invitation).where(Invitation.token_hash == hash_token(token)))
    if inv is None or not inv.is_pending(utcnow()):
        # Same response for unknown, used, revoked and expired tokens.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This invitation is invalid or has expired")
    return inv


# --------------------------------------------------------------------------- members


@router.get("/api/workspaces/{workspace_id}/members", response_model=list[MemberOut])
def list_members(ctx: WorkspaceCtx, db: DbSession):
    rows = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == ctx.id)
        .order_by(WorkspaceMember.created_at)
    ).all()
    return [
        MemberOut(
            id=m.id,
            user_id=u.id,
            full_name=u.full_name,
            email=u.email,
            role=m.role,
            joined_at=m.created_at,
            is_you=u.id == ctx.user.id,
        )
        for m, u in rows
    ]


def _get_member(db, ctx, member_id: UUID) -> WorkspaceMember:
    m = db.scalar(
        select(WorkspaceMember).where(WorkspaceMember.id == member_id, WorkspaceMember.workspace_id == ctx.id)
    )
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return m


@router.patch("/api/workspaces/{workspace_id}/members/{member_id}", response_model=MemberOut)
def change_role(member_id: UUID, payload: MemberUpdate, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("owner")
    m = _get_member(db, ctx, member_id)
    if m.role == "owner":
        raise HTTPException(status.HTTP_409_CONFLICT, "The owner's role cannot be changed")
    m.role = payload.role
    db.commit()
    u = db.get(User, m.user_id)
    return MemberOut(
        id=m.id, user_id=u.id, full_name=u.full_name, email=u.email, role=m.role, joined_at=m.created_at,
        is_you=u.id == ctx.user.id,
    )


@router.delete("/api/workspaces/{workspace_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(member_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    m = _get_member(db, ctx, member_id)
    leaving_self = m.user_id == ctx.user.id
    if m.role == "owner":
        raise HTTPException(status.HTTP_409_CONFLICT, "The owner cannot be removed")
    if not leaving_self and ROLE_RANK[ctx.member.role] <= ROLE_RANK[m.role]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only remove members with a lower role")
    # Unassign their conversations so nothing is left with a former teammate.
    db.execute(
        update(Conversation)
        .where(Conversation.workspace_id == ctx.id, Conversation.assignee_id == m.user_id)
        .values(assignee_id=None)
    )
    db.delete(m)
    db.commit()


# --------------------------------------------------------------------------- invitations (admin side)


@router.get("/api/workspaces/{workspace_id}/invitations", response_model=list[InvitationOut])
def list_invitations(ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    now = utcnow()
    rows = db.execute(
        select(Invitation, User.full_name)
        .outerjoin(User, User.id == Invitation.invited_by_id)
        .where(
            Invitation.workspace_id == ctx.id,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
            Invitation.expires_at > now,
        )
        .order_by(Invitation.created_at.desc())
    ).all()
    return [_invite_out(inv, name) for inv, name in rows]


@router.post(
    "/api/workspaces/{workspace_id}/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED
)
def create_invitation(payload: InvitationCreate, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    if ROLE_RANK[payload.role] >= ROLE_RANK[ctx.member.role]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only invite people to a role below your own")
    email = payload.email.lower()

    already = db.scalar(
        select(WorkspaceMember)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == ctx.id, func.lower(User.email) == email)
    )
    if already:
        raise HTTPException(status.HTTP_409_CONFLICT, "This person is already a member")

    now = utcnow()
    # Re-inviting replaces any pending invitation for the same email.
    db.execute(
        update(Invitation)
        .where(
            Invitation.workspace_id == ctx.id,
            Invitation.email == email,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    token = secrets.token_urlsafe(32)
    inv = Invitation(
        workspace_id=ctx.id,
        email=email,
        role=payload.role,
        token_hash=hash_token(token),
        invited_by_id=ctx.user.id,
        expires_at=now + INVITE_TTL,
        created_at=now,
    )
    db.add(inv)
    db.commit()
    url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/invite/{token}"
    return _invite_out(inv, ctx.user.full_name, url)


@router.delete("/api/workspaces/{workspace_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invitation(invitation_id: UUID, ctx: WorkspaceCtx, db: DbSession):
    ctx.require_role("admin")
    inv = db.scalar(select(Invitation).where(Invitation.id == invitation_id, Invitation.workspace_id == ctx.id))
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    if inv.revoked_at is None and inv.accepted_at is None:
        inv.revoked_at = utcnow()
        db.commit()


# --------------------------------------------------------------------------- invitations (invitee side)


@router.get("/api/invitations/{token}", response_model=InvitationPreview)
def preview_invitation(token: str, db: DbSession):
    """Unauthenticated preview so the invitee knows what they're joining before signing in."""
    inv = _pending_invite_by_token(db, token)
    ws = db.get(Workspace, inv.workspace_id)
    inviter = db.get(User, inv.invited_by_id) if inv.invited_by_id else None
    return InvitationPreview(
        workspace_name=ws.name,
        invited_by=inviter.full_name if inviter else None,
        email=inv.email,
        role=inv.role,
        expires_at=inv.expires_at,
    )


@router.post("/api/invitations/{token}/accept", response_model=AcceptResult)
def accept_invitation(token: str, user: CurrentUser, db: DbSession):
    inv = _pending_invite_by_token(db, token)
    if user.email.lower() != inv.email:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "This invitation was sent to a different email address. Sign in with that account."
        )
    existing = db.scalar(
        select(WorkspaceMember).where(WorkspaceMember.workspace_id == inv.workspace_id, WorkspaceMember.user_id == user.id)
    )
    if existing is None:
        db.add(WorkspaceMember(workspace_id=inv.workspace_id, user_id=user.id, role=inv.role))
    inv.accepted_at = utcnow()
    db.commit()
    role = existing.role if existing else inv.role
    return AcceptResult(workspace_id=inv.workspace_id, role=role)
