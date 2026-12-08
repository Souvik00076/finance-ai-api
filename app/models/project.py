from datetime import datetime, timezone
from typing import Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Project(Document):
    """A group of expenses, e.g. "Construction" or "Goa Trip".

    Shared with finance-ai-backend (src/lib/schemas/schema.Project.ts) — keep the two in step.
    An expense belongs to at most one project (user_datas.project_id). Projects have no dates.
    """

    user_id: PydanticObjectId
    name: str
    slug: str                        # lowercase letters/digits only; matches "#tag" in chat
    budget: Optional[float] = None   # optional, set from the UI
    archived: bool = False           # archived projects are not matched by #tag
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    class Settings:
        name = "projects"
        indexes = [
            IndexModel([("user_id", pymongo.ASCENDING), ("slug", pymongo.ASCENDING)], unique=True),
        ]
