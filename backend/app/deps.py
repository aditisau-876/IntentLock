"""Request dependencies: authentication and project ownership."""

from __future__ import annotations

from datetime import timedelta

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .errors import AuthError, ForbiddenError, NotFoundError
from .models import Project, User, UserSession, utcnow
from .security.passwords import hash_token


def _extract_token(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        return token or None
    return None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    if not settings.auth_enabled:
        return None
    token = _extract_token(request)
    if not token:
        return None
    session = (
        db.query(UserSession)
        .filter(UserSession.token_hash == hash_token(token))
        .first()
    )
    if not session:
        return None
    if session.expires_at <= utcnow():
        db.delete(session)
        db.commit()
        return None
    if (utcnow() - session.last_used_at) > timedelta(minutes=5):
        session.last_used_at = utcnow()
        db.commit()
    return db.get(User, session.user_id)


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
        # Never reveal whether another user's project exists.
        raise NotFoundError("Project not found.")
    return project


def project_owner_guard(db: Session, project: Project, user: User | None) -> Project:
    if settings.auth_enabled and project.user_id and user and project.user_id != user.id:
        raise ForbiddenError("You do not have access to this project.")
    return project
