from typing import List, Optional

from pydantic import BaseModel, Field


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    budget: Optional[float] = Field(None, gt=0)


class ProjectUpdateRequest(BaseModel):
    """Only the fields sent are changed. Send "budget": null to remove the budget."""
    name: Optional[str] = Field(None, min_length=1, max_length=60)
    budget: Optional[float] = Field(None, gt=0)
    archived: Optional[bool] = None


class SetActiveProjectRequest(BaseModel):
    project_id: Optional[str] = None   # null turns active mode off


class AssignProjectRequest(BaseModel):
    project_id: Optional[str] = None   # null removes the expense from its project


class ProjectSummary(BaseModel):
    id: str
    name: str
    slug: str                          # "#slug" tags an expense from chat
    budget: Optional[float] = None
    archived: bool
    is_active: bool                    # chat "active mode" project
    total: float                       # sum of its expenses
    expense_count: int
    created_at: str


class ProjectExpenseLine(BaseModel):
    name: str
    amount: float


class ProjectExpense(BaseModel):
    id: str
    date: str                          # YYYY-MM-DD (IST)
    amount: float
    categories: List[str]
    items: List[ProjectExpenseLine]
    source: str                        # whatsapp | telegram


class ProjectBreakdownItem(BaseModel):
    name: str
    amount: float


class ProjectDetail(ProjectSummary):
    breakdown: List[ProjectBreakdownItem] = []
    expenses: List[ProjectExpense] = []
