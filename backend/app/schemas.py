from pydantic import BaseModel, Field
from typing import Optional

class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""

class RequirementCreate(BaseModel):
    description: str = Field(min_length=8, max_length=10000)

class CriterionOut(BaseModel):
    id: str
    code: str
    text: str
    priority: str
    verification_method: str
    status: str

class ProjectOut(BaseModel):
    id: str
    name: str
    description: str

class TestRequest(BaseModel):
    files: list[str] = Field(min_length=1, max_length=20)
