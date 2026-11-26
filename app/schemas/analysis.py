import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LLMSectionScore(BaseModel):
    score: float = Field(ge=0, le=100)
    matched: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    reasoning: str = ""


class LLMSections(BaseModel):
    skills: LLMSectionScore
    experience: LLMSectionScore
    education: LLMSectionScore
    certifications: LLMSectionScore


class LLMEvaluationResult(BaseModel):
    candidate_name: str | None = None
    sections: LLMSections
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


class ATSResultItem(BaseModel):
    resume_id: uuid.UUID
    rank: int | None = None
    status: str
    candidate_name: str | None = None
    overall_score: float | None = None
    verdict: str | None = None
    section_scores: dict[str, float] = Field(default_factory=dict)
    details: dict[str, Any] = Field(default_factory=dict)
    report_text: str | None = None
    summary: str | None = None
    error_message: str | None = None


class ATSAnalyzeResponse(BaseModel):
    status: str
    model_used: str
    results: list[ATSResultItem] = Field(default_factory=list)


class SectionCardSummary(BaseModel):
    score: float
    matched: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class ResumeCardItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    resume_id: uuid.UUID
    rank: int | None = None
    original_filename: str
    candidate_name: str | None = None
    status: str
    error_message: str | None = None
    overall_score: float | None = None
    verdict: str | None = None
    model_used: str | None = None
    sections: dict[str, SectionCardSummary] | None = None
    created_at: datetime


class JobProgressStats(BaseModel):
    done_count: int
    processing_count: int
    pending_count: int
    failed_count: int
    has_partial_failures: bool = False
    progress_percent: int
    top_score: float | None = None
    strong_count: int
    moderate_count: int
    weak_count: int


class AnalysisJobDetailResponse(BaseModel):
    job_id: uuid.UUID
    jd_title: str | None = None
    status: str
    total_resumes: int
    section_weights: dict[str, float]
    model_used: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    progress: JobProgressStats
    resumes: list[ResumeCardItem]


class SectionDetailItem(BaseModel):
    score: float
    weight: float
    weighted_points: float
    matched: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    reasoning: str = ""


class ResumeDetailResponse(BaseModel):
    resume_id: uuid.UUID
    job_id: uuid.UUID
    jd_title: str | None = None
    original_filename: str
    file_type: str
    status: str
    error_message: str | None = None
    candidate_name: str | None = None
    rank: int | None = None
    total_resumes: int
    overall_score: float | None = None
    verdict: str | None = None
    model_used: str | None = None
    summary: str | None = None
    report_text: str | None = None
    extracted_text: str | None = None
    sections: dict[str, SectionDetailItem] | None = None
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    created_at: datetime


class HistorySummaryStats(BaseModel):
    total_analyses: int
    resumes_scored: int
    avg_top_score: float | None = None
    this_month_count: int


class AnalysisHistoryItem(BaseModel):
    job_id: uuid.UUID
    jd_title: str | None = None
    status: str
    total_resumes: int
    top_score: float | None = None
    top_verdict: str | None = None
    model_used: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class AnalysisHistoryResponse(BaseModel):
    stats: HistorySummaryStats
    items: list[AnalysisHistoryItem]
    total: int
    page: int
    page_size: int
    total_pages: int
class AnalysisCreateResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    total_resumes: int
