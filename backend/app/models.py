from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, List, Dict, Any, Literal


ChatMode = Literal["answer", "hint", "quiz", "check_answer"]
VALID_SUBJECTS = {"maths", "science", "social_science", "physics", "chemistry", "biology"}


class UserResponse(BaseModel):
    id: str
    email: str
    role: str
    name: Optional[str] = ""
    username: Optional[str] = ""
    standard: Optional[str] = ""
    school: Optional[str] = ""
    created_at: str


class UserProfileUpdate(BaseModel):
    name: Optional[str] = None
    username: Optional[str] = None
    standard: Optional[str] = None
    school: Optional[str] = None


class ChatScope(BaseModel):
    standard: Optional[int] = Field(default=None, ge=9, le=12)
    subject: Optional[str] = None
    medium: Optional[Literal["en", "gu"]] = None

    @field_validator("subject", mode="before")
    @classmethod
    def normalize_subject(cls, v: Any) -> Optional[str]:
        if v is None or v == "":
            return None
        s = str(v).strip().lower()
        if s not in VALID_SUBJECTS:
            raise ValueError(f"Unsupported subject: {v}")
        return s


class MessageCreate(BaseModel):
    session_id: str
    content: str
    mode: ChatMode = "answer"
    scope: Optional[ChatScope] = None

    @field_validator("mode", mode="before")
    @classmethod
    def default_mode(cls, v: Any) -> str:
        return "answer" if v is None else v


class QuizAttemptCreate(BaseModel):
    session_id: str
    standard: int = Field(ge=9, le=12)
    subject: str
    topic: str = Field(min_length=1, max_length=255)
    score: int = Field(ge=0)
    total: int = Field(ge=1)
    # the quiz message and the student's picks, so a reloaded chat shows the graded card
    message_id: Optional[str] = None
    responses: Optional[Dict[str, Any]] = None

    @field_validator("subject", mode="before")
    @classmethod
    def validate_subject(cls, v: Any) -> str:
        s = str(v).strip().lower()
        if s not in VALID_SUBJECTS:
            raise ValueError(f"Unsupported subject: {v}")
        return s

    @field_validator("topic", mode="before")
    @classmethod
    def strip_topic(cls, v: Any) -> str:
        return str(v or "").strip()

    @model_validator(mode="after")
    def validate_score_le_total(self):
        if self.score > self.total:
            raise ValueError("score cannot exceed total")
        return self


class QuizAttemptResponse(BaseModel):
    id: str


class WeakTopicResponse(BaseModel):
    standard: int
    subject: str
    topic: str
    attempts: int
    avg_score: float


class ChatMessage(BaseModel):
    id: str
    role: str
    content: str
    citations: Optional[List[Dict[str, Any]]] = None
    refused: bool = False
    created_at: str
    mode: Optional[str] = None
    quiz: Optional[Dict[str, Any]] = None
    verdict: Optional[str] = None
    quiz_result: Optional[Dict[str, Any]] = None


class SessionResponse(BaseModel):
    id: str
    user_id: Optional[str] = None
    title: Optional[str] = None
    created_at: str
    updated_at: str


class DocumentResponse(BaseModel):
    id: str
    filename: str
    textbook_name: Optional[str] = None
    standard: Optional[str] = None
    subject: Optional[str] = None
    status: str
    page_count: Optional[int] = None
    chunk_count: Optional[int] = None
    created_at: str
