"""영역 라우터 (서류 등록·실적·만료 알림). 담당: YHS

POST /registry/upload, GET /registry/upload/{upload_id}, POST /registry/upload/{upload_id}/commit
  겹치는 서류는 Diff 검수(edits[].accept에 든 칸만 반영, HS 요청 12/01)
GET /registry/records, GET·PATCH /registry/records/{record_no}, POST /registry/records/{no}/approval
GET /registry/alerts, GET /registry/alerts/preview, POST /registry/alerts/send
GET /registry/factories, PATCH /registry/factories/{code} (A2-5, factory_codes/router.py)
POST /registry/drive/sync, GET·PATCH /registry/products, GET·POST /registry/law/* (A2-4, drive_sync/router.py)
POST /registry/sheet/import (기존 검역이력 시트 이관, sheet_import/router.py)
조회 API는 구글 드라이브에서 가져온 자료만 내보낸다. 더미(가상·시연) 자료는 넣지도 보이지도 않는다(HS 요청 11/30·12/01).
"""

from datetime import date

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel
from pydantic import Field as PField

from app.a1_history.rows import service as rows_service
from app.a2_registry.alerts import service as alerts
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
from app.core.unipass import client as unipass

router = APIRouter(prefix="/registry", tags=["registry"])
router.include_router(factory_codes_router)
router.include_router(drive_sync_router)
router.include_router(sheet_import_router)
DEFAULT_PREFIXES = ["2BB", "2BD", "2BH", "2CE", "2BC"]  # 기존 도구에서 확인된 통지번호 앞 글자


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
    # 구글 드라이브에서 가져온 실적만(더미·다른 경로 자료는 보이지 않음, HS 요청 12/01)
    recs = [
        r
        for r in records.list_records(shipper_id, maker, model, status)
        if records.from_drive(r) and not records.record_is_dummy(r)
    ]
    rows = rows_service.list_history(shipper_id) if shipper_id else []
    # 빈 필수 칸(보완 필요): 해외제조업소 코드·재질·승인일 (HS 요청 12/01)
    return [
        {**r.model_dump(mode="json"), "missing": records.missing_fields(r)}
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
    """유니패스 검사검역내역으로 승인일(검사/검역 결정일) 조회. live 모드에서만."""
    got = store.get_record(record_no)
    if not got:
        raise AppError("not_found", f"실적 {record_no}이(가) 없습니다.", 404)
    rec, sid = got
    prefixes = [r.ntfc_no[:3] for r, _ in store.list_records() if r.ntfc_no] + DEFAULT_PREFIXES
    info = unipass.find_approval(record_no, list(dict.fromkeys(prefixes)))
    if not info:
        raise AppError(
            "not_found", "유니패스에서 승인일을 찾지 못했습니다(live 모드·키 확인).", 404
        )
    rec.ntfc_no = info["ntfc"]
    rec.approved_on = info["approved"] or rec.approved_on
    rec.applied_on = info["applied"] or rec.applied_on
    rec.memo = f"유니패스 검사검역내역 {info['ntfc']} ({info.get('office', '')})"
    return records.save(rec, sid)


@router.get("/alerts")
def get_alerts(shipper_id: str | None = None, within_days: int | None = None) -> dict:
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
    items = [a for a in alerts.expiring(shipper_id) if not a.sent]
    label = get_rules(shipper_id).display_name if shipper_id else "전체"
    subject, body = alerts.mail_text(items, label)
    return {"subject": subject, "body": body, "count": len(items)}


@router.post("/alerts/send")
def send_alerts(shipper_id: str | None = None) -> dict:
    label = get_rules(shipper_id).display_name if shipper_id else "전체"
    return alerts.send(shipper_id, label)
