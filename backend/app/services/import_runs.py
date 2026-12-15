"""匯入紀錄的資料格式與建立方式：API（本機每日任務送來）與伺服器排程共用同一套驗證。"""

import uuid
from datetime import datetime, timedelta, timezone

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.import_run import ImportRun

# 一天的物件數量不會到這麼多；三份清單合計設上限，避免單筆紀錄把資料庫和列表回應撐大
MAX_ENTRIES = 2000
# 本機與伺服器時鐘可能有些微差距，容許一點點未來時間
_CLOCK_SKEW = timedelta(hours=1)
# 計數欄位在資料庫是 32 位元整數，超過會在寫入時變成 500，先在驗證擋下
_MAX_COUNT = 1_000_000


def _no_nul(value: str | None) -> str | None:
    # PostgreSQL 的 JSONB 不收 NUL 字元，寫入會直接失敗
    if value is not None and "\x00" in value:
        raise ValueError("不可包含 NUL 字元")
    return value


class ImportEntry(BaseModel):
    house_id: uuid.UUID | None = None
    title: str = Field(max_length=500)
    district: str | None = Field(default=None, max_length=100)
    size_ping: float | None = Field(default=None, ge=0, le=10_000, allow_inf_nan=False)
    rent_price: int | None = Field(default=None, ge=0, le=10_000_000)
    source: str | None = Field(default=None, max_length=50)

    _strings_without_nul = field_validator("title", "district", "source")(_no_nul)


EntryList = list[ImportEntry]


class ImportRunCreate(BaseModel):
    ran_at: AwareDatetime | None = None
    fetched: int | None = Field(default=None, ge=0, le=_MAX_COUNT)
    skipped: int | None = Field(default=None, ge=0, le=_MAX_COUNT)
    checked: int | None = Field(default=None, ge=0, le=_MAX_COUNT)
    created: EntryList = Field(default_factory=list, max_length=MAX_ENTRIES)
    updated: EntryList = Field(default_factory=list, max_length=MAX_ENTRIES)
    offline: EntryList = Field(default_factory=list, max_length=MAX_ENTRIES)

    @field_validator("ran_at")
    @classmethod
    def _not_in_future(cls, value: datetime | None) -> datetime | None:
        if value is not None and value > datetime.now(timezone.utc) + _CLOCK_SKEW:
            raise ValueError("執行時間不能是未來")
        return value

    @model_validator(mode="after")
    def _total_within_limit(self) -> "ImportRunCreate":
        if len(self.created) + len(self.updated) + len(self.offline) > MAX_ENTRIES:
            raise ValueError(f"新增、更新、下架合計不能超過 {MAX_ENTRIES} 筆")
        return self


class ImportRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ran_at: datetime
    fetched: int | None
    skipped: int | None
    checked: int | None
    created: EntryList
    updated: EntryList
    offline: EntryList


def _dump(entries: EntryList) -> list[dict]:
    return [e.model_dump(mode="json") for e in entries]


def build_import_run(payload: ImportRunCreate) -> ImportRun:
    return ImportRun(
        id=uuid.uuid4(),
        ran_at=payload.ran_at or datetime.now(timezone.utc),
        fetched=payload.fetched,
        skipped=payload.skipped,
        checked=payload.checked,
        created=_dump(payload.created),
        updated=_dump(payload.updated),
        offline=_dump(payload.offline),
    )
