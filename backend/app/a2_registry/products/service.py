"""제품별 재질·해외제조업소(수입신고서 등록·기존 검역이력 시트 이관). 담당: YHS [개선] A2-1 (기존 material_json.py, declarations.py)

공개 함수(A3 재질 판단 ②가 부른다): latest_for_model, products_for, save_product
화면용: get_product, missing_fields, update_product, color_required
저장 형태(dict): model, product_ko, product_en, materials[이름], material_codes[코드], colors[색상],
  maker_code, maker_name, maker_address, receipt_no, receipt_date, accepted_date, inspection_type, source

보완 필요(HS 요청 12/01): 필수 칸(재질·해외제조업소 코드·접수번호, 색상 규칙 화주는 색상)이 비면 화면에 '보완 필요'.
값은 지어내지 않고 비워 둔다. 담당자가 표에서 칸을 눌러 채운다(update_product).
"""

import re

from app.a2_registry.records.service import to_date
from app.a4_settings.engine.service import get_rules, rule
from app.core.errors import AppError
from app.core.storage import work_db_more as store

NEED_FIX = "보완 필요"
# 담당자가 표에서 고칠 수 있는 칸(모델·접수번호는 제품 id라 고치지 않는다)
EDITABLE = {
    "product_ko",
    "product_en",
    "materials",
    "material_codes",
    "colors",
    "maker_code",
    "maker_name",
    "maker_address",
    "receipt_date",
    "accepted_date",
    "inspection_type",
}
LIST_FIELDS = {"materials", "material_codes", "colors"}
DATE_FIELDS = {"receipt_date", "accepted_date"}


def product_id(shipper_id: str, model: str, receipt_no: str) -> str:
    return f"{shipper_id}:{model.upper()}:{receipt_no}"


def save_product(shipper_id: str, data: dict) -> None:
    model = (data.get("model") or "").upper()
    store.save_product(
        product_id(shipper_id, model, data.get("receipt_no") or ""), shipper_id, model, data
    )


def products_for(shipper_id: str, model: str | None = None) -> list[dict]:
    return store.list_products(shipper_id, model)


def get_product(shipper_id: str, model: str, receipt_no: str) -> dict | None:
    """같은 제품 id(화주·모델·접수번호)의 등록. 없으면 None."""
    for p in products_for(shipper_id, model or None):
        if (p.get("model") or "").upper() == (model or "").upper() and (
            p.get("receipt_no") or ""
        ) == (receipt_no or ""):
            return p
    return None


def latest_for_model(shipper_id: str, model: str) -> dict | None:
    """같은 모델의 가장 최근 수입신고서(접수일 기준)."""
    if not model:
        return None
    rows = products_for(shipper_id, model)
    if not rows:
        return None
    return max(rows, key=lambda d: (d.get("receipt_date") or "", d.get("receipt_no") or ""))


def color_required(shipper_id: str) -> bool:
    """색상으로 신고건을 나누거나 색상을 비교하는 화주(기업 설정 group_by_color·color_check)는 색상이 필수."""
    try:
        s = get_rules(shipper_id)
    except Exception:  # noqa: BLE001 - 설정을 못 읽으면 색상은 필수로 보지 않는다
        return False
    return bool(rule(s, "group_by_color", False) or rule(s, "color_check", False))


def missing_fields(p: dict, need_color: bool) -> list[str]:
    """빈 필수 칸 이름(화면 글자). 순수 함수."""
    out = []
    if not p.get("materials"):
        out.append("재질")
    if not p.get("maker_code"):
        out.append("해외제조업소 코드")
    if not p.get("receipt_no"):
        out.append("실적접수번호")
    if need_color and not p.get("colors"):
        out.append("색상")
    return out


def _clean(key: str, value: object) -> object:
    if key in LIST_FIELDS:
        items = value if isinstance(value, list) else re.split(r"[,\n]", str(value or ""))
        vals = [str(x).strip() for x in items if str(x).strip()]
        return sorted(vals, key=str) if key == "materials" else vals
    text = str(value or "").strip()
    if key in DATE_FIELDS:
        if not text:
            return ""
        d = to_date(text)
        if not d:
            raise AppError("invalid_input", f"날짜 형식이 아닙니다: {text} (YYYY-MM-DD)")
        return d.isoformat()
    if key == "maker_code":
        return text.upper()
    return text


def update_product(shipper_id: str, model: str, receipt_no: str, changes: dict) -> dict:
    """담당자가 표에서 고친 칸 저장. 재질을 고치면 재질 코드 짝이 어긋날 수 있어 코드는 그대로 두고 화면이 '코드 확인 필요'를 보인다."""
    cur = get_product(shipper_id, model, receipt_no)
    if not cur:
        raise AppError("not_found", f"등록된 제품이 없습니다: {model} {receipt_no}", 404)
    bad = set(changes) - EDITABLE
    if bad:
        raise AppError("invalid_input", f"고칠 수 없는 칸: {', '.join(sorted(bad))}")
    new = {**cur, **{k: _clean(k, v) for k, v in changes.items()}}
    if "materials" in changes and "material_codes" not in changes:
        old_codes = dict(
            zip(cur.get("materials") or [], cur.get("material_codes") or [], strict=False)
        )
        new["material_codes"] = [old_codes.get(m, "") for m in new["materials"]]
    edited = sorted(set(new.get("edited") or []) | set(changes))
    new["edited"] = edited  # 담당자가 고친 칸(다시 가져와도 이 칸은 Diff로만 제안)
    save_product(shipper_id, new)
    return new
