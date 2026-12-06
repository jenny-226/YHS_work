"""기존 DB와 겹치는 등록 후보의 변경점(Diff) 계산·반영. 순수 함수만. 담당: YHS [신규] (HS 요청 12/01)

- 겹침: 같은 제품(화주·모델·접수번호) 또는 같은 실적번호가 이미 등록돼 있으면 바로 덮어쓰지 않는다.
- 제안 값(proposed) = 기존 값에 후보 값을 얹은 것. 빈 값은 기존 값을 지우지 않는다.
  · 수입신고서·시험성적서: 후보 값이 이긴다(새 서류 기준). 단 수입신고서의 실적 재질은 합치고(RULES 11-8),
    승인일·신청일은 비어 있을 때만 채운다(승인일은 시험성적서·유니패스가 기준).
  · 검역이력(기존 시트 이관): 빈 칸만 채운다(서류가 더 정확하므로 이미 있는 값은 바꾸지 않는다).
- Diff = 기존과 제안이 다른 칸. change=filled(빈 칸을 채움) · changed(값이 바뀜). 담당자가 승인한 칸만 반영한다.

공개 함수: product_data, propose_product, propose_record, diff, apply, key, show
"""

from typing import Any

from app.a2_registry.upload.models import Candidate, DiffItem

PRODUCT_FIELDS: tuple[tuple[str, str], ...] = (
    ("product_ko", "한글 제품명"),
    ("product_en", "영문 제품명"),
    ("materials", "재질"),
    ("material_codes", "재질 코드"),
    ("colors", "색상"),
    ("maker_code", "해외제조업소 코드"),
    ("maker_name", "해외제조업소 회사명"),
    ("maker_address", "해외제조업소 주소"),
    ("receipt_date", "접수일"),
    ("accepted_date", "수리일"),
    ("inspection_type", "검사 종류"),
)
RECORD_FIELDS: tuple[tuple[str, str], ...] = (
    ("factory_code", "해외제조업소 코드"),
    ("factory_name", "해외제조업소 회사명"),
    ("factory_address", "해외제조업소 주소"),
    ("materials", "실적 재질"),
    ("sample_parts", "시험성적서 검체"),
    ("applied_on", "신청일"),
    ("approved_on", "판정일"),
)


def _empty(v: Any) -> bool:
    return v in (None, "", [], {})


def show(v: Any) -> str:
    """화면에 보일 글자. 검체는 '부위: 재질 (색상)'."""
    if _empty(v):
        return ""
    if isinstance(v, list):
        parts = []
        for x in v:
            if isinstance(x, dict):
                color = f" ({x.get('color')})" if x.get("color") else ""
                parts.append(f"{x.get('part') or '-'}: {x.get('material') or ''}{color}")
            else:
                parts.append(str(x))
        return ", ".join(parts)
    return str(v)


def product_data(c: Candidate) -> dict:
    """후보 → 제품 저장 형태(products.service 저장 dict)."""
    return {
        "model": c.model,
        "product_ko": c.product_ko,
        "product_en": c.product_en,
        "materials": list(c.materials),
        "material_codes": list(c.material_codes),
        "colors": list(c.colors),
        "maker_code": c.maker_code,
        "maker_name": c.maker_name,
        "maker_address": c.maker_address,
        "receipt_no": c.receipt_no,
        "receipt_date": c.applied_on,
        "accepted_date": c.approved_on,
        "inspection_type": c.inspection_type,
        "source": c.doc_id,
    }


def propose_product(old: dict | None, new: dict, fill_only: bool) -> dict:
    if old is None:
        return dict(new)  # 새 등록: 후보 값 그대로(빈 칸도 키는 남긴다)
    out = dict(old)
    for key, _ in PRODUCT_FIELDS:
        nv = new.get(key)
        if _empty(nv):
            continue
        if fill_only and not _empty(out.get(key)):
            continue
        out[key] = nv
    # 재질 코드는 재질과 짝이다. 재질만 바뀌고 코드가 그대로면 짝이 어긋나므로 같이 옮긴다
    if out.get("materials") == new.get("materials") and not _empty(new.get("material_codes")):
        out["material_codes"] = new["material_codes"]
    for key in ("model", "receipt_no"):
        out.setdefault(key, new.get(key, ""))
    out["source"] = out.get("source") or new.get("source", "")
    return out


def propose_record(old: dict | None, c: Candidate) -> dict:
    """실적 저장 형태(Record.model_dump())에 후보 값을 얹는다."""
    out: dict = dict(old or {"record_no": c.receipt_no})
    fill_only = c.kind == "검역이력"

    def put(key: str, value: Any, fill: bool) -> None:
        if _empty(value):
            return
        if fill and not _empty(out.get(key)):
            return
        out[key] = value

    put("factory_code", c.maker_code, fill_only)
    put("factory_name", c.maker_name, fill_only)
    put("factory_address", c.maker_address, fill_only)
    if c.kind == "시험성적서":
        put(
            "sample_parts",
            [{"material": s.material, "part": s.part, "color": s.color} for s in c.sample_parts],
            False,
        )
        put("materials", list(c.materials), False)
        put("approved_on", c.approved_on, False)
        put("applied_on", c.applied_on, False)
    elif c.kind == "수입신고서":
        merged = sorted(set(out.get("materials") or []) | set(c.materials))
        put("materials", merged, False)
        put("approved_on", c.approved_on, True)
        put("applied_on", c.applied_on, True)
    else:  # 검역이력: 빈 칸만
        put("materials", list(c.materials), True)
        put("approved_on", c.approved_on, True)
    return out


def key(item: DiffItem) -> str:
    """승인 목록에 쓰는 칸 이름: '{target}.{field}' (제품·실적 둘 다 재질 칸이 있어 구분한다)."""
    return f"{item.target}.{item.field}"


def diff(old: dict | None, proposed: dict, target: str) -> list[DiffItem]:
    """기존 등록이 없으면 Diff 없음(새로 등록). 있으면 바뀐 칸·새로 채운 칸만."""
    if old is None:
        return []
    fields = PRODUCT_FIELDS if target == "product" else RECORD_FIELDS
    out: list[DiffItem] = []
    for key, label in fields:
        a, b = show(old.get(key)), show(proposed.get(key))
        if not b or a == b:
            continue
        out.append(
            DiffItem(
                target=target,  # type: ignore[arg-type]
                field=key,
                label=label,
                old=a,
                new=b,
                change="filled" if not a else "changed",
            )
        )
    return out


def apply(old: dict | None, proposed: dict, target: str, accepted: set[str] | None) -> dict:
    """승인한 칸만 반영. accepted = {"product.materials", "record.approved_on", …}(key()),
    None이면 모든 Diff 칸. 기존 등록이 없으면 제안 값 그대로(새 등록)."""
    if old is None:
        return dict(proposed)
    out = dict(old)
    for item in diff(old, proposed, target):
        if accepted is None or key(item) in accepted:
            out[item.field] = proposed[item.field]
            if target == "product" and item.field == "materials" and "material_codes" in proposed:
                out["material_codes"] = proposed["material_codes"]
    return out
