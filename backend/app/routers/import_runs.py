"""匯入紀錄：每日任務結束時送來一筆，網站上依日期查看。"""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models.import_run import ImportRun
from app.models.user import User
from app.services.import_runs import ImportRunCreate, ImportRunOut, build_import_run

__all__ = ["router", "ImportRunCreate", "ImportRunOut", "create_import_run", "list_import_runs"]

router = APIRouter(prefix="/api/import-runs", tags=["ImportRuns"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ImportRunOut)
def create_import_run(
    payload: ImportRunCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    run = build_import_run(payload)
    db.add(run)
    db.commit()
    return ImportRunOut.model_validate(run)


@router.get("", response_model=list[ImportRunOut])
def list_import_runs(
    limit: int = Query(30, ge=1, le=50),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    runs = (
        db.query(ImportRun)
        .order_by(ImportRun.ran_at.desc(), ImportRun.id.desc())
        .limit(limit)
        .all()
    )
    return [ImportRunOut.model_validate(r) for r in runs]
