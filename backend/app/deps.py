"""Request dependencies: Supabase token verification and project ownership."""
from __future__ import annotations

from sqlalchemy.orm import Session
from fastapi import Depends, Request

from .config import settings
from .db import get_db
from .errors import AuthError, ForbiddenError, NotFoundError
from .models import Project, User
from .services import supabase_auth


def _extract_token(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def sync_supabase_profile(db: Session, auth_user: dict) -> User:
    user_id = str(auth_user.get("id") or "")
    email = str(auth_user.get("email") or "").strip().lower()
    if not user_id or not email:
        raise AuthError("Supabase did not return a valid user identity.")
    metadata = auth_user.get("user_metadata") or auth_user.get("user_metadata", {}) or {}
    name = str(metadata.get("name") or metadata.get("full_name") or email.split("@")[0])[:120]
    user = db.get(User, user_id)
    changed = False
    if user is None:
        user = User(id=user_id, email=email, name=name)
        db.add(user)
        changed = True
    else:
        if user.email != email:
            user.email = email
            changed = True
        if name and user.name != name:
            user.name = name
            changed = True
    if changed:
        db.commit()
        db.refresh(user)
    return user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    if not settings.auth_enabled:
        return None
    token = _extract_token(request)
    if not token:
        return None
    auth_user = supabase_auth.get_user(token)
    return sync_supabase_profile(db, auth_user)


def require_user(user: User | None = Depends(get_current_user)) -> User | None:
    if not settings.auth_enabled:
        return None
    if user is None:
        raise AuthError("Sign in to continue.")
    return user


def scoped_project(db: Session, project_id: str, user: User | None) -> Project:
    query = db.query(Project).filter(Project.id == project_id)
    if settings.auth_enabled:
        if user is None:
            raise AuthError("Sign in to continue.")
        query = query.filter(Project.user_id == user.id)
    project = query.first()
    if not project:
        raise NotFoundError("Project not found.")
    return project


def project_owner_guard(db: Session, project: Project, user: User | None) -> Project:
    if settings.auth_enabled and project.user_id and user and project.user_id != user.id:
        raise ForbiddenError("You do not have access to this project.")
    return project
