"""기존 검역이력 시트(과거 행) → 제품·실적 등록 후보. 담당: YHS [신규] (HS 요청 12/01)

- 원본: Supabase 고객사 자료(samc_files category=sheet·doc_kind=history_sheet 파일의 화주 탭 행, samc_sheet_rows).
  **읽기만 한다**(쓰기는 PM 스크립트만, AGENTS 5-2). 로그인 토큰이 있어야 읽힌다.
- 화주 탭 이름 = 드라이브 화주 폴더 이름과 같은 가명(기업 설정 drive_folder_name → '{화주ID}기업').
- 한 후보 = 같은 모델 + 같은 실적접수번호의 가장 최근 행(행 번호가 큰 것). 같은 묶음의 색상은 합친다.
  모델 = 한글·영문 제품명 괄호 안 코드(model_from_name). 모델이 없는 행·부분품 행은 건너뛰고 개수만 센다
  (부분품은 본품 실적을 쓰므로 따로 등록하지 않는다, RULES 11-5 spare_rule).
- 빈 필수 칸(재질·해외제조업소 코드·실적접수번호, 색상 규칙 화주는 색상)은 지어내지 않고 비워 둔 채
  '보완 필요'로 표시한다. 담당자가 표에서 칸을 눌러 채운다.
- 등록은 upload의 후보 흐름 그대로: 새 제품·실적은 바로 등록, 기존 등록과 겹치고 값이 다른 것은 검수 대기.
  시트 값은 빈 칸만 채운다(서류가 더 정확하다, upload/diff.py).
- 화면·로그에는 개수만 낸다. 행 내용·화주 실명은 내보내지 않는다.

공개 함수: fetch_rows, rows_to_candidates, import_sheet
"""

import json
import re
import uuid
from collections.abc import Callable

import httpx

from app.a2_registry.drive_sync.service import shipper_folder_names
from app.a2_registry.records.service import parse_record_cell
from app.a2_registry.upload import service as upload
from app.a2_registry.upload.models import Candidate
from app.a3_judge.history_lookup.model_key import is_part_name, model_from_name, split_maker
from app.core.errors import AppError
from app.core.schema.history import (
    C_MAKER,
    C_MATERIAL,
    C_NAME_EN,
    C_NAME_KO,
    C_RECORD,
    COLOR_COLUMN,
)
from app.core.storage import public_db

SelectFn = Callable[..., list[dict]]
SPLIT = re.compile(r"[,/\n]+")


def _select_all(select: SelectFn, table: str, params: dict[str, str], token: str) -> list[dict]:
    out: list[dict] = []
    offset = 0
    while True:
        rows = select(table, {**params, "offset": str(offset)}, user_token=token, limit=1000)
        out += rows
        if len(rows) < 1000:
            return out
        offset += 1000


def fetch_rows(shipper_id: str, token: str, select: SelectFn = public_db.select) -> list[dict]:
    """화주 탭의 검역이력 행 [{workbook, sheet, row_no, cells}] (읽기만)."""
    tabs = shipper_folder_names(shipper_id)
    files = _select_all(
        select,
        "samc_files",
        {"select": "path", "category": "eq.sheet", "doc_kind": "eq.history_sheet"},
        token,
    )
    rows: list[dict] = []
    for f in files:
        rows += _select_all(
            select,
            "samc_sheet_rows",
            {
                "select": "workbook,sheet,row_no,cells",
                "workbook": f"eq.{f['path']}",
                "sheet": f"in.({','.join(tabs)})",
                "order": "row_no",
            },
            token,
        )
    return rows


def _text(cells: dict, key: str) -> str:
    v = cells.get(key)
    return "" if v is None else str(v).strip()


def _split(v: str) -> list[str]:
    return [x.strip() for x in SPLIT.split(v or "") if x.strip()]


def rows_to_candidates(
    shipper_id: str,
    rows: list[dict],
    known: set[str],
    code_map: dict[str, str] | None,
    need_color: bool,
) -> tuple[list[Candidate], dict[str, int]]:
    """(후보, 건너뛴 행 수 {이유: 개수}). DB를 읽지 않는 순수 함수(재질 코드표는 인자로)."""
    skipped: dict[str, int] = {}
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        cells = r.get("cells") or {}
        name_ko, name_en = _text(cells, C_NAME_KO), _text(cells, C_NAME_EN)
        if not (name_ko or name_en):
            continue  # 빈 행 = 신고건 경계
        if is_part_name(name_ko):
            skipped["부분품 행"] = skipped.get("부분품 행", 0) + 1
            continue
        model = (model_from_name(name_ko) or model_from_name(name_en)).upper()
        if not model:
            skipped["모델 없음"] = skipped.get("모델 없음", 0) + 1
            continue
        record_no, _ = parse_record_cell(_text(cells, C_RECORD))
        groups.setdefault((model, record_no), []).append(r)

    out: list[Candidate] = []
    for (model, record_no), rs in groups.items():
        rs = sorted(rs, key=lambda x: int(x.get("row_no") or 0))
        latest = rs[-1]
        cells = latest.get("cells") or {}

        def pick(key: str, rs: list[dict] = rs) -> str:
            """가장 최근 행부터 비어 있지 않은 값."""
            for x in reversed(rs):
                v = _text(x.get("cells") or {}, key)
                if v:
                    return v
            return ""

        maker_name, maker_code = split_maker(pick(C_MAKER))
        materials, codes, warns = upload.normalize_materials(
            _split(pick(C_MATERIAL)), known, code_map
        )
        colors: list[str] = []
        for x in rs:
            for col in _split(_text(x.get("cells") or {}, COLOR_COLUMN)):
                if col not in colors:
                    colors.append(col)
        _, approved = parse_record_cell(pick(C_RECORD))
        c = Candidate(
            cand_id=uuid.uuid4().hex[:10],
            kind="검역이력",
            filename=f"검역이력 {latest.get('sheet', '')} {latest.get('row_no', '')}행",
            doc_id=f"sheet:{latest.get('sheet', '')}:{latest.get('row_no', '')}",
            parser="sheet",
            receipt_no=record_no,
            model=model,
            product_ko=_text(cells, C_NAME_KO) or pick(C_NAME_KO),
            product_en=_text(cells, C_NAME_EN) or pick(C_NAME_EN),
            materials=materials,
            material_codes=codes,
            maker_code=maker_code.upper(),
            maker_name=maker_name,
            colors=colors,
            approved_on=approved.isoformat() if approved else "",
            warnings=warns,
        )
        c.missing = upload.missing_fields(c, need_color)
        if c.missing:
            c.warnings.append(f"보완 필요: {', '.join(c.missing)}")
        for key, label in (
            ("materials", "재질"),
            ("maker_code", "해외제조업소 코드"),
            ("receipt_no", "실적접수번호"),
        ):
            c.status[key] = "need_check" if label in c.missing else "ok"
        # 같은 내용을 다시 가져오면 '이미 등록됨'으로 센다
        c.sha256 = upload.content_hash(
            json.dumps(
                {"m": model, "r": record_no, "c": [x.get("cells") for x in rs]},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        )
        out.append(c)
    return out, skipped


def _token(session_token: str | None) -> str | None:
    if session_token:
        return session_token
    from app.core.mask_names import _login  # 프로그램 계정 로그인(a0_reader sources와 같은 방법)

    try:
        return _login()
    except httpx.HTTPError:
        return None


def import_sheet(
    shipper_id: str,
    session_token: str | None,
    known: set[str],
    code_map: dict[str, str] | None,
    select: SelectFn = public_db.select,
) -> dict:
    """시트 행 → 후보 → 새 것은 등록, 겹치고 다른 것은 검수 대기. 연결이 안 되면 ok=False + 이유(아무것도 안 바꿈)."""
    res: dict = {
        "ok": False,
        "reason": "",
        "rows": 0,
        "candidates": 0,
        "products": 0,
        "records": 0,
        "already": 0,
        "need_fix": 0,
        "skipped": {},
        "pending": 0,
        "pending_upload_id": "",
    }
    token = _token(session_token)
    if not token:
        res["reason"] = "DB 로그인 실패 - 프로그램 계정으로 로그인했는지 확인"
        return res
    try:
        rows = fetch_rows(shipper_id, token, select)
    except (AppError, httpx.HTTPError) as e:
        res["reason"] = f"검역이력 시트를 읽지 못함: {getattr(e, 'message', type(e).__name__)}"
        return res
    res["rows"] = len(rows)
    if not rows:
        res["reason"] = (
            f"검역이력 시트에 화주 탭({' 또는 '.join(shipper_folder_names(shipper_id))}) 행이 없음"
        )
        return res
    need_color = upload.color_required(shipper_id)
    cands, skipped = rows_to_candidates(shipper_id, rows, known, code_map, need_color)
    cands = [upload.annotate(shipper_id, c, need_color) for c in cands]
    res.update(
        ok=True,
        candidates=len(cands),
        skipped=skipped,
        need_fix=sum(1 for c in cands if c.missing),
    )
    if not cands:
        return res
    up = upload.save_candidates(shipper_id, cands)
    out = upload.commit_upload(up["upload_id"], [], hold_diffs=True)
    res.update(
        products=out["products"],
        records=len(out["records"]),
        already=out["already"],
        pending=out["pending"],
        pending_upload_id=out["pending_upload_id"],
    )
    return res
