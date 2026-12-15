import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ImportRun(Base):
    """一次每日任務的結果：抓了幾筆、新增／更新／下架了哪些物件。

    物件清單存當下的快照（標題、行政區、坪數、租金），物件之後被改或刪也看得到當時的樣子。
    """

    __tablename__ = "import_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    # 補登舊紀錄時可能不知道，所以允許空值
    fetched: Mapped[int | None] = mapped_column(Integer, nullable=True)
    skipped: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checked: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    updated: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    offline: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
