"""Pydantic request and response schemas for Nirmaan API."""

from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(default="", max_length=120)

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Username must be at least 3 characters.")
        if " " in cleaned:
            raise ValueError("Username cannot contain spaces.")
        return cleaned


class ProjectBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    location: str = Field(..., min_length=1, max_length=200)
    type: str = Field(default="Commercial", max_length=100)
    owner_name: str = Field(..., min_length=1, max_length=200)
    owner_contact: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=1000)
    initial_budget: float = Field(..., ge=0)
    current_stage: int = Field(default=0, ge=0, le=5)

    @field_validator("current_stage", mode="before")
    @classmethod
    def coerce_stage(cls, value: object) -> int:
        return int(value)

    @field_validator("initial_budget", mode="before")
    @classmethod
    def coerce_budget(cls, value: object) -> float:
        return float(value)


class ProjectCreate(ProjectBase):
    pass


class ProjectUpdate(ProjectBase):
    pass


class StageUpdate(BaseModel):
    current_stage: int = Field(..., ge=0, le=5)


class TransactionCreate(BaseModel):
    type: Literal["receivable", "payment", "direct"]
    name: Optional[str] = None
    paid_by: Optional[str] = Field(default=None, alias="paidBy")
    paid_to: Optional[str] = Field(default=None, alias="paidTo")
    description: str = ""
    amount: float = Field(..., gt=0)
    date: str = Field(..., min_length=1)
    mode: str = "Bank Transfer"

    model_config = {"populate_by_name": True}


class TransactionUpdate(BaseModel):
    type: Literal["receivable", "payment", "direct"]
    name: Optional[str] = None
    paid_by: Optional[str] = Field(default=None, alias="paidBy")
    paid_to: Optional[str] = Field(default=None, alias="paidTo")
    description: str = ""
    amount: float = Field(..., gt=0)
    date: str = Field(..., min_length=1)
    mode: str = "Bank Transfer"

    model_config = {"populate_by_name": True}


class BankAccountSchema(BaseModel):
    id: Optional[int] = None
    bank_name: str = Field(..., min_length=1)
    account_number: str = Field(..., min_length=1)
    ifsc_code: str = ""


class AffiliatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    shop_name: str = ""
    service: str = ""
    type: Literal["Vendor", "Owner"]
    phone: str = ""
    upi_id: str = ""
    bank_accounts: list[BankAccountSchema] = Field(default_factory=list)
