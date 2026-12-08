"""Projects: named groups of expenses (e.g. "Construction", "Goa Trip").

An expense belongs to at most one project (user_datas.project_id). Projects have no dates;
expenses join a project by being tagged in chat ("#slug" or active mode, handled by
finance-ai-backend) or by being assigned here.
"""
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from beanie import PydanticObjectId
from bson import ObjectId
from fastapi import APIRouter, Depends, Query, status
from pymongo.errors import DuplicateKeyError

from app.dependencies import get_current_user
from app.models.project import Project
from app.models.user import User
from app.models.user_data import UserData
from app.schemas.common import ResponseModel
from app.utils.exceptions import BadRequestException, ConflictException, NotFoundException
from app.api.v1.projects.schema import (
    AssignProjectRequest,
    ProjectBreakdownItem,
    ProjectCreateRequest,
    ProjectDetail,
    ProjectExpense,
    ProjectExpenseLine,
    ProjectSummary,
    ProjectUpdateRequest,
    SetActiveProjectRequest,
)

IST = timezone(timedelta(hours=5, minutes=30))

router = APIRouter(tags=["Projects"])

# Prices are stored as strings by the backend; anything unparseable counts as 0.
_PRICE = {"$convert": {"input": "$$it.price", "to": "double", "onError": 0, "onNull": 0}}
_DOC_TOTAL = {"$sum": {"$map": {"input": {"$ifNull": ["$items", []]}, "as": "it", "in": _PRICE}}}


# ───────────────────────── helpers ─────────────────────────

def project_slug(name: str) -> str:
    """Same as projectSlug() in the backend: "Goa Trip" / "goa-trip" → "goatrip"."""
    text = unicodedata.normalize("NFKD", name).lower()
    return "".join(c for c in text if unicodedata.category(c)[0] in ("L", "N"))


def _chat_ids(user: User) -> List[str]:
    return [cid for cid in (user.phone, user.telegram_id) if cid]


def _oid(value: str, what: str) -> PydanticObjectId:
    if not ObjectId.is_valid(value):
        raise NotFoundException(f"{what} not found")
    return PydanticObjectId(value)


async def _own_project(project_id: str, user: User) -> Project:
    project = await Project.find_one(Project.id == _oid(project_id, "Project"), Project.user_id == user.id)
    if project is None:
        raise NotFoundException("Project not found")
    return project


async def _totals(user: User, project_ids: List[PydanticObjectId]) -> Dict[PydanticObjectId, Dict[str, Any]]:
    """{project_id: {"total": float, "count": int}} for the given projects."""
    chat_ids = _chat_ids(user)
    if not chat_ids or not project_ids:
        return {}
    rows = await UserData.aggregate([
        {"$match": {"chat_id": {"$in": chat_ids}, "project_id": {"$in": project_ids}}},
        {"$group": {"_id": "$project_id", "total": {"$sum": _DOC_TOTAL}, "count": {"$sum": 1}}},
    ]).to_list()
    return {r["_id"]: {"total": round(float(r["total"]), 2), "count": int(r["count"])} for r in rows}


def _summary(project: Project, user: User, totals: Dict[PydanticObjectId, Dict[str, Any]]) -> ProjectSummary:
    t = totals.get(project.id, {"total": 0.0, "count": 0})
    return ProjectSummary(
        id=str(project.id),
        name=project.name,
        slug=project.slug,
        budget=project.budget,
        archived=project.archived,
        is_active=user.active_project_id is not None and user.active_project_id == project.id,
        total=t["total"],
        expense_count=t["count"],
        created_at=project.created_at.isoformat(),
    )


def _clean_name(name: str) -> tuple[str, str]:
    name = " ".join(name.split())
    slug = project_slug(name)
    if not slug:
        raise BadRequestException("Project name needs at least one letter or number")
    return name, slug


async def _set_active(user: User, project_id: Optional[PydanticObjectId]) -> None:
    # $set only this field, so nothing else on the user document is rewritten.
    await User.find_one(User.id == user.id).update({"$set": {"active_project_id": project_id}})
    user.active_project_id = project_id


# ───────────────────────── projects ─────────────────────────

@router.get("/projects", status_code=status.HTTP_200_OK, response_model=ResponseModel[List[ProjectSummary]])
async def list_projects(
    include_archived: bool = Query(False),
    current_user: User = Depends(get_current_user),
):
    """The user's projects with their totals, newest first."""
    query: Dict[str, Any] = {"user_id": current_user.id}
    if not include_archived:
        query["archived"] = False
    projects = await Project.find(query).sort(-Project.created_at).to_list()
    totals = await _totals(current_user, [p.id for p in projects])
    return ResponseModel(success=True, message="Projects retrieved successfully",
                         data=[_summary(p, current_user, totals) for p in projects])


@router.post("/projects", status_code=status.HTTP_201_CREATED, response_model=ResponseModel[ProjectSummary])
async def create_project(request: ProjectCreateRequest, current_user: User = Depends(get_current_user)):
    name, slug = _clean_name(request.name)
    project = Project(user_id=current_user.id, name=name, slug=slug, budget=request.budget)
    try:
        await project.insert()
    except DuplicateKeyError:
        raise ConflictException(f'A project matching "#{slug}" already exists (it may be archived)')
    return ResponseModel(success=True, message="Project created", data=_summary(project, current_user, {}))


@router.put("/projects/active", status_code=status.HTTP_200_OK, response_model=ResponseModel)
async def set_active_project(request: SetActiveProjectRequest, current_user: User = Depends(get_current_user)):
    """Chat "active mode": untagged expenses go to this project. null turns it off."""
    if request.project_id is None:
        await _set_active(current_user, None)
        return ResponseModel(success=True, message="Active project cleared")
    project = await _own_project(request.project_id, current_user)
    if project.archived:
        raise BadRequestException("Archived projects can't be active")
    await _set_active(current_user, project.id)
    return ResponseModel(success=True, message=f'"{project.name}" is now active')


@router.get("/projects/{project_id}", status_code=status.HTTP_200_OK, response_model=ResponseModel[ProjectDetail])
async def get_project(project_id: str, current_user: User = Depends(get_current_user)):
    """A project's total, category split and expenses (newest first)."""
    project = await _own_project(project_id, current_user)
    chat_ids = _chat_ids(current_user)
    docs = await UserData.find(
        {"chat_id": {"$in": chat_ids}, "project_id": project.id}
    ).sort(-UserData.created_at_ms).to_list() if chat_ids else []

    expenses: List[ProjectExpense] = []
    by_category: Dict[str, float] = {}
    total = 0.0
    for doc in docs:
        amount = sum(item.price for item in doc.items)
        total += amount
        # A multi-category expense is split evenly, so categories add up to the real total
        # (same rule as /analytics/breakdown).
        cats = doc.categories or ["other"]
        for cat in cats:
            by_category[cat] = by_category.get(cat, 0.0) + amount / len(cats)
        expenses.append(ProjectExpense(
            id=str(doc.id),
            date=datetime.fromtimestamp(doc.created_at_ms / 1000, tz=IST).strftime("%Y-%m-%d"),
            amount=round(amount, 2),
            categories=doc.categories,
            items=[ProjectExpenseLine(name=item.name, amount=item.price) for item in doc.items],
            source=doc.source,
        ))

    summary = _summary(project, current_user, {project.id: {"total": round(total, 2), "count": len(docs)}})
    breakdown = [
        ProjectBreakdownItem(name=name, amount=round(amount, 2))
        for name, amount in sorted(by_category.items(), key=lambda x: x[1], reverse=True)
    ]
    return ResponseModel(success=True, message="Project retrieved successfully",
                         data=ProjectDetail(**summary.model_dump(), breakdown=breakdown, expenses=expenses))


@router.patch("/projects/{project_id}", status_code=status.HTTP_200_OK, response_model=ResponseModel[ProjectSummary])
async def update_project(
    project_id: str,
    request: ProjectUpdateRequest,
    current_user: User = Depends(get_current_user),
):
    """Rename, set/clear the budget, or archive/unarchive. Only the fields sent change."""
    project = await _own_project(project_id, current_user)
    changes: Dict[str, Any] = {}
    sent = request.model_fields_set

    if "name" in sent and request.name is not None:
        changes["name"], changes["slug"] = _clean_name(request.name)
    if "budget" in sent:
        changes["budget"] = request.budget          # None removes the budget
    if "archived" in sent and request.archived is not None:
        changes["archived"] = request.archived

    if "slug" in changes and changes["slug"] != project.slug:
        clash = await Project.find_one(
            Project.user_id == current_user.id, Project.slug == changes["slug"], Project.id != project.id
        )
        if clash is not None:
            raise ConflictException(f'A project matching "#{changes["slug"]}" already exists')

    if changes:
        changes["updated_at"] = datetime.now(timezone.utc)
        try:
            # Plain $set (not project.set): Beanie's document update turns a duplicate key
            # (a concurrent rename) into RevisionIdWasChanged instead of DuplicateKeyError.
            await Project.find_one(Project.id == project.id).update({"$set": changes})
        except DuplicateKeyError:
            raise ConflictException(f'A project matching "#{changes.get("slug")}" already exists')
        for field, value in changes.items():
            setattr(project, field, value)
        if changes.get("archived") and current_user.active_project_id == project.id:
            await _set_active(current_user, None)

    totals = await _totals(current_user, [project.id])
    return ResponseModel(success=True, message="Project updated", data=_summary(project, current_user, totals))


@router.delete("/projects/{project_id}", status_code=status.HTTP_200_OK, response_model=ResponseModel)
async def delete_project(project_id: str, current_user: User = Depends(get_current_user)):
    """Deletes the project. Its expenses are kept and simply leave the project."""
    project = await _own_project(project_id, current_user)
    chat_ids = _chat_ids(current_user)
    if chat_ids:
        await UserData.find({"chat_id": {"$in": chat_ids}, "project_id": project.id}).update(
            {"$set": {"project_id": None}}
        )
    if current_user.active_project_id == project.id:
        await _set_active(current_user, None)
    await project.delete()
    return ResponseModel(success=True, message="Project deleted")


# ───────────────────────── expenses ─────────────────────────

@router.put("/expenses/{expense_id}/project", status_code=status.HTTP_200_OK, response_model=ResponseModel)
async def assign_expense_project(
    expense_id: str,
    request: AssignProjectRequest,
    current_user: User = Depends(get_current_user),
):
    """Moves an expense (a whole message/receipt) into a project, or out of it with null."""
    chat_ids = _chat_ids(current_user)
    expense = await UserData.find_one(
        {"_id": _oid(expense_id, "Expense"), "chat_id": {"$in": chat_ids}}
    ) if chat_ids else None
    if expense is None:
        raise NotFoundException("Expense not found")

    project_oid: Optional[PydanticObjectId] = None
    message = "Expense removed from its project"
    if request.project_id is not None:
        project = await _own_project(request.project_id, current_user)
        project_oid = project.id
        message = f'Expense moved to "{project.name}"'

    # $set only project_id: saving the whole document would rewrite the backend's string prices.
    await UserData.find_one(UserData.id == expense.id).update({"$set": {"project_id": project_oid}})
    return ResponseModel(success=True, message=message)
