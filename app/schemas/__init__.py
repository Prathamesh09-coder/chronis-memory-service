from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    field_validator,
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    @field_validator("*", mode="before")
    @classmethod
    def safe_strings(cls, value):
        if isinstance(value, str) and (
            "\x00" in value or not value.strip() or any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)
        ):
            raise ValueError("Missing text or unsupported character")
        return value


class Account(Input):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: SecretStr = Field(min_length=8, max_length=256)

    @field_validator("email")
    @classmethod
    def canonical(cls, value):
        normalized = value.lower()
        if len(normalized) > 254:
            raise ValueError("Email address is too long")
        return normalized


class Registration(Input):
    name: str = Field(max_length=80)


class Switch(Input):
    report_id: UUID
    is_on: StrictBool


class Capture(Input):
    event_id: str = Field(max_length=128)
    captured_at: AwareDatetime
    text: str
    sequence: int = Field(strict=True, ge=0, le=2**63 - 1)

    @field_validator("captured_at", mode="before")
    @classmethod
    def timestamp(cls, value):
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("ISO timestamp with offset required")
        return value


class Batch(Input):
    events: list[Capture] = Field(min_length=1, max_length=100)


class Question(Input):
    question: str = Field(max_length=500)
