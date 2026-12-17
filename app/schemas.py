"""Validated API input and LLM output shapes."""
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated
from typing import Literal

Category = Literal['ac','wifi','water','cleaning','noise','other']

class ComplaintDetails(BaseModel):
    room: int = Field(gt=0)
    category: Category
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1200)]
    staff_name: str = 'Reception'
    memory_on: bool = True

class ComplaintInput(BaseModel):
    text: str = Field(min_length=3, max_length=1200)
    staff_name: str = "Reception"
    memory_on: bool = True

class ComplaintExtract(BaseModel):
    room: int | None = None
    guest_name: str | None = None
    category: Category | None = None
    description: str | None = None
    promise: str | None = None
    deadline: str | None = None

class OutcomeInput(BaseModel):
    complaint_id: int
    action: str = Field(min_length=2, max_length=600)
    action_type: Literal['repair','workaround','service']
    result: str = Field(min_length=2, max_length=300)
    staff_name: str = 'Reception'
    memory_on: bool = True
