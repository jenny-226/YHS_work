"""기존 검역이력 시트 이관 API. a2_registry 영역 라우터에 포함된다. 담당: YHS

POST /registry/sheet/import?shipper_id=   Supabase 검역이력 시트(화주 탭, 읽기만) → 제품·실적 등록
  새 것은 등록, 겹치고 값이 다른 것은 검수 대기(pending_upload_id → GET /registry/upload/{id}로 검수 창)
"""

from fastapi import APIRouter, Request

from app.a1_history.rows import service as rows_service
from app.a2_registry.law_codes import service as law_codes
from app.a2_registry.sheet_import import service
from app.a3_judge.material.codes import load_known_names

router = APIRouter()


@router.post("/sheet/import")
def sheet_import(request: Request, shipper_id: str) -> dict:
    sess = getattr(request.state, "session", None) or {}
    out = service.import_sheet(
        shipper_id,
        sess.get("remote_token"),
        set(load_known_names()),
        law_codes.material_code_map(),
    )
    out["rejudged"] = rows_service.rejudge(shipper_id) if out["products"] or out["records"] else 0
    return out
