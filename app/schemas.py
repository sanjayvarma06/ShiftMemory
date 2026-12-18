"""Validated API input and LLM output shapes."""
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated
from typing import Literal

Category = Literal['ac','wifi','water','cleaning','noise','other']
ShiftName = Literal['Morning', 'Evening', 'Night']
ComplaintStatus = Literal['draft','open','in_progress','awaiting_verification','resolved','cancelled']
OutcomeResult = Literal['failed','worked','worked_not_verified','did_not_last','conflicting','Awaiting check']
StaffName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]

class ComplaintDetails(BaseModel):
    room: int = Field(gt=0)
    category: Category
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1200)]
    staff_name: StaffName = 'Reception'
    memory_on: bool = True
    shift: ShiftName | None = None
    promise: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=600)] = None
    deadline: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=100)] = None

class ComplaintInput(BaseModel):
    text: str = Field(min_length=3, max_length=1200)
    staff_name: StaffName = "Reception"
    memory_on: bool = True
    shift: ShiftName | None = None
    idempotency_key: Annotated[str | None, StringConstraints(pattern=r"^[A-Za-z0-9_-]{12,128}$")] = None

class ComplaintExtract(BaseModel):
    room: int | None = None
    guest_name: str | None = None
    category: Category | None = None
    description: str | None = None
    promise: str | None = None
    deadline: str | None = None

class OutcomeInput(BaseModel):
    complaint_id: int = Field(gt=0)
    action: str = Field(min_length=2, max_length=600)
    action_type: Literal['repair','workaround','service']
    result: OutcomeResult
    result_note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=600)] = 'No additional note.'
    staff_name: StaffName = 'Reception'
    memory_on: bool = True

class ComplaintUpdate(BaseModel):
    room: int | None = Field(default=None, gt=0)
    category: Category | None = None
    description: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=2, max_length=1200)] = None
    promise: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=600)] = None
    deadline: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=100)] = None
    assigned_to: StaffName | None = None  # actor-controlled in the route; client text is never stored as identity
    staff_name: StaffName = 'Reception'
    memory_on: bool = False

class CancelInput(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=600)]
    staff_name: StaffName = 'Reception'
    memory_on: bool = False

class VerifyInput(BaseModel):
    staff_name: StaffName = 'Reception'
    verified: bool = True
    memory_on: bool = True

class TaskInput(BaseModel):
    complaint_id: int | None = Field(default=None, gt=0)
    room: int | None = Field(default=None, gt=0)
    guest_id: int | None = Field(default=None, gt=0)
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=600)]
    deadline: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=100)] = None
    shift: ShiftName | None = None

class TaskUpdate(BaseModel):
    status: Literal['open', 'awaiting_check', 'completed', 'cancelled'] | None = None
