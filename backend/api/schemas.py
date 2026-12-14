from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class SearchRequest(BaseModel):
    keyword: str = Field(..., description="Service / Keyword")
    country: str = "United States"
    state: str = ""
    county: str = ""
    province: Optional[str] = None
    emirate: Optional[str] = None
    administrative_region: Optional[str] = None
    district: str = ""
    city: str = ""
    zip_code: str = ""
    limit: Optional[int] = Field(None, ge=1, le=5000, description="Optional maximum results")
    quantity_enabled: bool = False
    search_sources: Optional[List[str]] = None

    @field_validator("keyword")
    @classmethod
    def keyword_not_blank(cls, v):
        if not v or not v.strip():
            raise ValueError("Please enter a business keyword.")
        return v


class QualifyRequest(BaseModel):
    # The original used the current sidebar values for scoring.
    keyword: str = ""
    state: Optional[str] = ""
    city: str = ""


class SendRequest(BaseModel):
    dry_run: bool = True
    max_send: int = Field(10, ge=1, le=100, description="Max emails/run (1-100)")
    confirm_live_send: bool = Field(
        False,
        description="Must be true when dry_run is false. Prevents accidental real sends.",
    )
    lead_ids: Optional[List[int]] = Field(
        None,
        description="Send only these leads (must still be eligible). Max 100. "
        "When omitted, the first max_send eligible leads are used.",
    )


class ExportQuery(BaseModel):
    scope: str = "qualified"
    ids: Optional[List[int]] = None


class DiscardRequest(BaseModel):
    reason: str = Field("", max_length=200, description="Why the lead is being discarded.")
    note: str = Field("", max_length=1000, description="Optional free-text detail.")
