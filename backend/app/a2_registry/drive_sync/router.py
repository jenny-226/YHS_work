"""드라이브 공유본 연동 API (A2-4). a2_registry 영역 라우터에 포함된다. 담당: YHS

POST /registry/drive/sync?shipper_id=&force=   서류 접수 폴더의 모델 폴더 JSON(수입신고서·시험성적서·정밀실적) 등록
GET  /registry/law/status                      법령자료 재질 코드표 상태(개수·문서 이름)
POST /registry/law/refresh                     법령자료 폴더에서 재질 코드표 다시 읽기
GET  /registry/products?shipper_id=&model=     구글 드라이브에서 가져온 수입신고서 항목(제품별 재질·코드·제조업소)
                                               빈 필수 칸 missing·status('보완 필요', HS 요청 12/01)
PATCH /registry/products?shipper_id=&model=&receipt_no=   표에서 칸 직접 수정(코드·날짜·재질·색상)
"""

from fastapi import APIRouter
from pydantic import BaseModel

from app.a1_history.rows import service as rows_service
from app.a2_registry.drive_sync import service
from app.a2_registry.law_codes import service as law_codes
from app.a2_registry.products import service as products
from app.a2_registry.products.service import products_for
from app.a2_registry.records.service import is_dummy, product_from_drive
from app.a3_judge.material.codes import load_known_names

router = APIRouter()


class ProductPatch(BaseModel):
    changes: dict


@router.post("/drive/sync")
def drive_sync(shipper_id: str, force: bool = False) -> dict:
    law = law_codes.status()
    if not law["loaded"]:
        law = {**law, "refresh": law_codes.refresh()}  # 처음 한 번은 법령자료도 같이 읽는다
    out = service.sync_shipper(shipper_id, set(load_known_names()), force)
    out["law"] = law_codes.status()
    out["rejudged"] = rows_service.rejudge(shipper_id) if out["records"] or out["products"] else 0
    return out


@router.get("/law/status")
def law_status() -> dict:
    return law_codes.status()


@router.post("/law/refresh")
def law_refresh() -> dict:
    return law_codes.refresh()


@router.get("/products")
def list_products(shipper_id: str, model: str = "") -> list[dict]:
    codes = law_codes.material_code_map()
    need_color = products.color_required(shipper_id)
    out = []
    for p in products_for(shipper_id, model or None):
        if not product_from_drive(p):
            continue  # 구글 드라이브에서 가져온 수입신고서만
        if is_dummy(p.get("maker_name"), p.get("maker_address"), p.get("product_en")):
            continue
        mats = p.get("materials") or []
        given = p.get("material_codes") or []
        missing = products.missing_fields(p, need_color)
        p = {
            **p,
            "colors": p.get("colors") or [],
            "missing": missing,
            "status": products.NEED_FIX if missing else "",
            # 비어 있는 코드는 법령자료 재질 코드표로 보여 준다(저장 값은 그대로)
            "material_codes": [
                (given[i] if i < len(given) and given[i] else codes.get(m, ""))
                for i, m in enumerate(mats)
            ],
        }
        out.append(p)
    return sorted(out, key=lambda d: (d.get("model") or "", d.get("receipt_date") or ""))


@router.patch("/products")
def patch_product(shipper_id: str, model: str, body: ProductPatch, receipt_no: str = "") -> dict:
    # receipt_no 빈 글자 = 실적접수번호가 비어 있는 이관 행(보완 필요)
    p = products.update_product(shipper_id, model, receipt_no, body.changes)
    rows_service.rejudge(
        shipper_id
    )  # 재질·제조업소가 바뀌면 검역이력 판단을 다시(확정 값은 그대로)
    return {**p, "missing": products.missing_fields(p, products.color_required(shipper_id))}
