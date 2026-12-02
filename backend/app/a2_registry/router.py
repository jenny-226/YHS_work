"""영역 라우터 (서류 등록·실적·만료 알림). 담당: YHS

POST /registry/upload, GET /registry/upload/{upload_id}, POST /registry/upload/{upload_id}/commit
  겹치는 서류는 Diff 검수(edits[].accept에 든 칸만 반영, HS 요청 12/01)
GET /registry/records, GET·PATCH /registry/records/{record_no}, POST /registry/records/{no}/approval
POST /registry/approval/check (판정일자 자동 조회: 접수번호 → 통지번호 → 유니패스 API004, approval/service.py)
GET /registry/alerts, GET /registry/alerts/preview, POST /registry/alerts/send
GET /registry/factories, PATCH /registry/factories/{code} (A2-5, factory_codes/router.py)
POST /registry/drive/sync, GET·PATCH /registry/products, GET·POST /registry/law/* (A2-4, drive_sync/router.py)
POST /registry/sheet/import (기존 검역이력 시트 이관, sheet_import/router.py)
조회 API는 구글 드라이브에서 가져온 자료만 내보낸다. 더미(가상·시연) 자료는 넣지도 보이지도 않는다(HS 요청 11/30·12/01).
"""

import threading
from datetime import date

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel
from pydantic import Field as PField

from app.a1_history.rows import service as rows_service
from app.a2_registry.alerts import service as alerts
from app.a2_registry.approval import service as approval
from app.a2_registry.approval import unipass_api as approval_api
from app.a2_registry.drive_sync import service as drive_sync
from app.a2_registry.drive_sync.router import router as drive_sync_router
from app.a2_registry.factory_codes.router import router as factory_codes_router
from app.a2_registry.law_codes import service as law_codes
from app.a2_registry.records import service as records
from app.a2_registry.sheet_import.router import router as sheet_import_router
from app.a2_registry.upload import service as upload
from app.a3_judge.material.codes import load_known_names
from app.a4_settings.engine.service import get_rules
from app.core.errors import AppError
from app.core.schema.record import Record
from app.core.storage import drive, gmail
from app.core.storage import work_db_more as store

router = APIRouter(prefix="/registry", tags=["registry"])
router.include_router(factory_codes_router)
router.include_router(drive_sync_router)
router.include_router(sheet_import_router)
_approval_started = threading.Event()


def _approval_check_once() -> None:
    """판정일자 조회.
    - 유니패스 live: 프로그램 시작 후 첫 실적 조회 때 1번, 뒤에서(판정 전은 다음 날, 못 찾음은 7일 뒤 다시).
    - mock·키 없음: 네트워크 없이 드라이브 서류(성적서 PDF 판정일자 → 수입신고서 수리일자)만 보므로
      목록을 줄 때마다 바로 한다. 이미 본 실적은 하루 한 번만 다시 보고, 새로 등록한 실적은 바로 본다."""
    if not approval_api.live_ready():
        approval.check_all()
        return
    if _approval_started.is_set():
        return
    _approval_started.set()

    def run() -> None:
        try:
            approval.check_all()
        except Exception:  # noqa: BLE001 - 시작 확인이 실패해도 화면은 계속(오류는 다시 조회 때 보인다)
            pass

    threading.Thread(target=run, daemon=True).start()


class CommitIn(BaseModel):
    edits: list[dict] = PField(default_factory=list)


class RecordPatch(BaseModel):
    changes: dict


@router.post("/upload")
async def upload_docs(shipper_id: str = Form(...), files: list[UploadFile] = File(...)) -> dict:
    got = [(f.filename or "file", await f.read()) for f in files]
    if not got:
        raise AppError("invalid_input", "파일을 골라 주세요.")
    body = upload.create_upload(
        shipper_id, got, set(load_known_names()), code_map=law_codes.material_code_map()
    )
    body["drive"] = drive.status()
    return body


@router.get("/upload/{upload_id}")
def get_upload(upload_id: str) -> dict:
    """등록 대기 묶음(드라이브·시트 이관의 검수 대기) 다시 보기. Diff는 지금 DB 기준."""
    body = upload.get_upload(upload_id)
    body["drive"] = drive.status()
    return body


@router.post("/upload/{upload_id}/commit")
def commit(upload_id: str, body: CommitIn) -> dict:
    out = upload.commit_upload(upload_id, body.edits)
    # 등록하면 재질·제조사·실적 판단을 이 데이터로 다시 계산한다(DESIGN 6장)
    out["rejudged"] = rows_service.rejudge(out["shipper_id"])
    up = store.get_upload(upload_id) or {}
    out["drive"] = drive.write_status()
    out["drive_saved"], out["drive_skipped"] = 0, []
    if not out["drive"]["ok"]:
        return out
    skip = {e.get("cand_id") for e in body.edits if e.get("skip")}
    for c in up.get("candidates", []):
        if (
            c["cand_id"] in skip
            or c.get("kind") == "검역이력"
            or upload.W_ALREADY in c.get("warnings", [])
        ):
            continue  # 뺀 후보·시트 이관 행·이미 등록된 같은 서류는 사본을 올리지 않는다
        folder = store_folder(out["shipper_id"], c)
        path = next(iter(sorted((records_dir(out["shipper_id"])).glob(f"{c['doc_id']}_*"))), None)
        if not path:
            continue
        # 폴더가 없으면 새로 만들지 않고 건너뛴다(HS 요청 12/01: 빈 폴더 금지). drive.upload는 없는 폴더를 만든다
        if not existing_write_folder(folder):
            out["drive_skipped"].append(f"{c['filename']}: 드라이브 폴더 없음({'/'.join(folder)})")
            continue
        got = drive.upload(path, c["filename"], folder)
        if got.get("ok"):
            out["drive_saved"] += 1
        else:
            out["drive_skipped"].append(f"{c['filename']}: {got.get('reason', '')}")
    return out


def existing_write_folder(parts: list[str]) -> bool:
    """쓰기 폴더(연습용 드라이브) 아래 parts 경로가 모두 이미 있는지(찾기만, 만들지 않음)."""
    from app.core.config import get_settings
    from app.core.storage import google_auth

    h = google_auth.headers()
    parent: str | None = get_settings().drive_write_folder_id
    if not h or not parent:
        return False
    try:
        for p in parts:
            parent = drive.find_child(p, parent, h)
            if not parent:
                return False
    except Exception:  # noqa: BLE001 - 찾지 못하면 올리지 않는다
        return False
    return True


def records_dir(shipper_id: str):
    from app.core.config import get_settings

    return get_settings().data_path / "registry" / shipper_id


def store_folder(shipper_id: str, c: dict) -> list[str]:
    """드라이브 폴더(RULES 11-1): {화주}/재질 시험성적서/, {화주}/현품사진 및 한글표시 사항/{모델}/
    {화주}는 기업 설정의 드라이브 폴더 이름(예: A기업). 쓰기는 core drive.upload가 쓰기용 드라이브 안에서만 한다."""
    folder = drive_sync.shipper_folder_names(shipper_id)[0]
    if c.get("kind") == "시험성적서":
        return [folder, "재질 시험성적서"]
    return [
        folder,
        drive_sync.MODEL_DOCS_DIR,
        c.get("model") or "모델 미상",
    ]  # 모델 미상 폴더는 없으므로 건너뜀


@router.get("/records")
def list_records(
    shipper_id: str | None = None, maker: str = "", model: str = "", status: str = ""
) -> list[dict]:
    _approval_check_once()
    # 구글 드라이브에서 가져온 실적만(더미·다른 경로 자료는 보이지 않음, HS 요청 12/01)
    recs = [
        r
        for r in records.list_records(shipper_id, maker, model, status)
        if records.from_drive(r) and not records.record_is_dummy(r)
    ]
    rows = rows_service.list_history(shipper_id) if shipper_id else []
    # 빈 필수 칸(보완 필요): 해외제조업소 코드·재질·판정일자 (HS 요청 12/01)
    # approval_state: 유효·만료 임박·만료·판정 전·확인 필요 / approval: 통지번호·접수일자·판정일자·출처·이유
    return [
        {
            **r.model_dump(mode="json"),
            "missing": records.missing_fields(r),
            "approval_state": records.approval_state(r),
            "approval": approval.view(r.record_no),
        }
        for r in records.attach_uses(recs, rows)
    ]


@router.get("/records/{record_no}")
def get_record(record_no: str) -> Record:
    return records.get_record(record_no)


@router.patch("/records/{record_no}")
def patch_record(record_no: str, body: RecordPatch) -> Record:
    rec = records.update_record(record_no, body.changes)
    got = store.get_record(record_no)
    if got and got[1]:
        rows_service.rejudge(got[1])
    return rec


@router.post("/records/{record_no}/approval")
def lookup_approval(record_no: str) -> Record:
    """판정일자 다시 조회(접수번호 → 통지번호 → 유니패스 검사검역내역 API004). 담당자 입력(MANUAL)은 유지."""
    if not store.get_record(record_no):
        raise AppError("not_found", f"실적 {record_no}이(가) 없습니다.", 404)
    info = approval.lookup(record_no, force=True)
    if info.error:
        raise AppError("unipass_error", f"{info.error} - 다음 실행에서 다시 조회합니다.", 502)
    return records.get_record(record_no)


@router.get("/records/{record_no}/approval")
def get_approval(record_no: str) -> dict:
    """판정일자 조회 정보: 통지번호·접수일자·판정일자·합격·검사소·출처·인정 모델·확인 필요 이유."""
    return approval.view(record_no)


@router.post("/approval/check")
def check_approvals(shipper_id: str | None = None, force: bool = False) -> dict:
    """드라이브 실적 전체 판정일자 조회. 통신·인증 오류가 나면 멈추고 다음 실행에서 다시 한다."""
    return approval.check_all(shipper_id, force=force)


@router.get("/alerts")
def get_alerts(shipper_id: str | None = None, within_days: int | None = None) -> dict:
    _approval_check_once()
    items = alerts.expiring(shipper_id, within_days)
    ok, why = gmail.configured()
    return {
        "items": [a.model_dump() for a in items],
        "summary": alerts.summary(items),
        "mail": {"ok": ok, "reason": why},
        "today": date.today().isoformat(),
    }


@router.get("/alerts/preview")
def preview(shipper_id: str | None = None) -> dict:
    _approval_check_once()
    items = [a for a in alerts.expiring(shipper_id) if not a.sent]
    label = get_rules(shipper_id).display_name if shipper_id else "전체"
    subject, body = alerts.mail_text(items, label)
    return {"subject": subject, "body": body, "count": len(items)}


@router.post("/alerts/send")
def send_alerts(shipper_id: str | None = None) -> dict:
    _approval_check_once()
    label = get_rules(shipper_id).display_name if shipper_id else "전체"
    return alerts.send(shipper_id, label)
