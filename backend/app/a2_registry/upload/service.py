"""수입신고서·시험성적서 → 등록 후보 → 저장. 담당: YHS [개선] A2-1 (기존 declarations.py, test_report.py)

- 판독 JSON(기존 도구 형식, kind=수입신고서|시험성적서)은 그대로 읽는다. AI에 넘기지 않는다.
- PDF는 글자를 뽑아 core/llm.py로 판독. AI가 꺼져 있으면 후보에 "AI 판독 꺼짐 - 값 직접 입력"을 남긴다.
- 수입신고서 재질: 코드와 이름이 다른 재질을 가리키면 이름 기준 + "코드 판독 확인 필요"(RULES 11-1).
- 등록(commit):
  수입신고서 → 제품(products). 검사종류가 '정밀'이면 실적(records)도: 실적번호 = 접수번호, 승인일 = 신고수리일.
  시험성적서 → 실적의 검체(재질·부위·색상)·승인일.
  실적 재질 = 그 실적으로 승인된 재질만(RULES 11-8).
- 중복 등록 막기: 등록한 서류의 내용 해시(sha256)를 DATA_DIR/registry/registered.json에 남긴다.
  수동 올리기와 드라이브 동기화(drive_sync)가 같은 내용이면 두 번째는 등록하지 않고 "이미 등록됨"으로 센다.
- 겹치는 서류(HS 요청 12/01): 같은 제품(화주·모델·접수번호)·같은 실적번호가 이미 있으면 바로 덮어쓰지 않는다.
  후보에 Diff(바뀐 값·새로 채운 값, upload/diff.py)를 붙이고, 담당자가 승인한 칸(edits[].accept)만 반영한다.
  드라이브 동기화·시트 이관(hold_diffs=True)은 Diff가 있는 후보를 등록하지 않고 검수 대기(pending upload)로 돌린다.
"""

import hashlib
import json
import re
import uuid
from pathlib import Path

from app.a2_registry.approval import store as approval_store
from app.a2_registry.products.service import (
    color_required,
    get_product,
    latest_for_model,
    save_product,
)
from app.a2_registry.products.service import missing_fields as product_missing
from app.a2_registry.records import service as records
from app.a2_registry.upload import diff as d
from app.a2_registry.upload.models import Candidate, ImportDecl, TestReport
from app.a3_judge.history_lookup.model_key import model_from_name, product_base
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.llm import call_structured
from app.core.schema.fields import Evidence
from app.core.schema.record import Record
from app.core.storage import work_db_more as store

PROMPT_DECL = "a2_registry/read_import_decl"
PROMPT_REPORT = "a2_registry/read_test_report"
MAX_CHARS = 20000
W_AI_OFF = "AI 판독 꺼짐 - 값을 직접 입력하세요"
W_READ_FAIL = "서류 판독 실패 - 파일 확인 필요"
W_ALREADY = "이미 등록된 서류(같은 내용) - 다시 등록하지 않음"


def _no_nulls(v: object) -> object:
    if isinstance(v, dict):
        return {k: ("" if x is None else _no_nulls(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [_no_nulls(x) for x in v]
    return v


def content_hash(data: bytes) -> str:
    """내용 해시. JSON은 공백·키 순서·null 표기와 상관없이 같은 내용이면 같은 값(드라이브·수동 올리기 비교용)."""
    try:
        body = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return hashlib.sha256(data).hexdigest()
    canon = json.dumps(_no_nulls(body), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _registered_path() -> Path:
    return get_settings().data_path / "registry" / "registered.json"


def registered_hashes() -> dict[str, str]:
    """등록한 서류 내용 해시 → 접수번호."""
    p = _registered_path()
    try:
        return dict(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else {}
    except (ValueError, OSError):
        return {}


def _remember(hashes: dict[str, str]) -> None:
    if not hashes:
        return
    p = _registered_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({**registered_hashes(), **hashes}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


def _kind_by_name(filename: str) -> str | None:
    n = re.sub(r"\s", "", filename)
    if "시험성적서" in n or "검사성적서" in n or "testreport" in n.lower():
        return "시험성적서"
    if "수입신고서" in n or "importdeclaration" in n.lower():
        return "수입신고서"
    return None


def _pdf_text(path: Path) -> str:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def read_file(
    path: Path, filename: str
) -> tuple[str, ImportDecl | TestReport | None, str, list[str]]:
    """(종류, 판독 값, parser, 경고)"""
    warnings: list[str] = []
    kind = _kind_by_name(filename)
    if path.suffix.lower() == ".json":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            return kind or "수입신고서", None, "none", [W_READ_FAIL]
        kind = raw.get("kind") or kind or ("시험성적서" if "samples" in raw else "수입신고서")
        data = raw.get("data", raw) if isinstance(raw, dict) else {}
        if kind == "시험성적서":
            return kind, TestReport.model_validate(data), "json", warnings
        return "수입신고서", ImportDecl.model_validate(data), "json", warnings
    if path.suffix.lower() != ".pdf":
        return kind or "수입신고서", None, "none", [f"지원하지 않는 파일 형식: {path.suffix}"]
    try:
        text = _pdf_text(path)
    except Exception:
        return kind or "수입신고서", None, "none", [W_READ_FAIL]
    if not kind:
        kind = "시험성적서" if ("시험성적서" in text or "검사성적서" in text) else "수입신고서"
    schema = TestReport if kind == "시험성적서" else ImportDecl
    prompt = PROMPT_REPORT if kind == "시험성적서" else PROMPT_DECL
    got = call_structured(prompt, 1, {"text": text[:MAX_CHARS]}, schema)  # type: ignore[type-var]
    if got is None:
        return kind, None, "none", [W_AI_OFF if text.strip() else W_READ_FAIL]
    return kind, got, "llm", warnings


def _norm_mat(
    materials: list, known: set[str], code_map: dict[str, str] | None = None
) -> tuple[list[str], list[str], list[str]]:
    """(이름 목록, 코드 목록, 경고). 이름은 가나다 순.
    code_map(법령자료 재질 코드표, 이름 → 코드)이 있으면 빈 코드를 채우고, 코드가 다른 재질을 가리키면
    이름 기준 + "코드 판독 확인 필요"(RULES 11-1)."""
    names, codes, warns = [], [], []
    code_map = code_map or {}
    by_code = {v: k for k, v in code_map.items()}
    known = set(known) | set(code_map)
    for m in materials:
        name = (m.name if hasattr(m, "name") else str(m)).strip()
        code = (m.code if hasattr(m, "code") else "").strip()
        if not name:
            continue
        if known and name not in known:
            warns.append(f"재질 코드명 확인 필요: {name}")
        if name in code_map:
            if code and code != code_map[name] and by_code.get(code, name) != name:
                warns.append(f"코드 판독 확인 필요: {name} ({code} → {code_map[name]})")
                code = code_map[name]
            code = code or code_map[name]
        if name not in names:
            names.append(name)
            codes.append(code)
    order = sorted(range(len(names)), key=lambda i: names[i])
    return [names[i] for i in order], [codes[i] for i in order], warns


def normalize_materials(
    materials: list, known: set[str], code_map: dict[str, str] | None = None
) -> tuple[list[str], list[str], list[str]]:
    """재질 이름 정리(가나다 순, 코드 채우기·확인). 시트 이관(sheet_import)도 같은 규칙을 쓴다."""
    return _norm_mat(materials, known, code_map)


def missing_fields(c: Candidate, need_color: bool) -> list[str]:
    """후보의 빈 필수 칸(보완 필요). 제품 저장 형태로 바꿔 products 규칙으로 센다."""
    return product_missing(d.product_data(c), need_color)


def _date(value: str | None) -> str:
    d = records.to_date(value)
    return d.isoformat() if d else ""


def make_candidate(
    shipper_id: str,
    kind: str,
    data: ImportDecl | TestReport | None,
    filename: str,
    doc_id: str,
    parser: str,
    warnings: list[str],
    known_materials: set[str],
    code_map: dict[str, str] | None = None,
) -> Candidate:
    c = Candidate(
        cand_id=uuid.uuid4().hex[:10],
        kind=kind,  # type: ignore[arg-type]
        filename=filename,
        doc_id=doc_id,
        parser=parser,  # type: ignore[arg-type]
        warnings=list(warnings),
    )
    if data is None:
        c.status = {"receipt_no": "need_check", "materials": "need_check"}
        return c
    if isinstance(data, ImportDecl):
        c.receipt_no = data.receipt_no
        c.product_en = data.product_en or ""
        c.product_ko = data.product_ko or ""
        c.model = model_from_name(c.product_en) or model_from_name(c.product_ko)
        c.materials, c.material_codes, w = _norm_mat(data.materials, known_materials, code_map)
        c.warnings += w
        c.maker_code = (data.maker_code or "").upper()
        c.maker_name = data.maker_name or ""
        c.maker_address = data.maker_address or ""
        it = data.inspection_type or ""
        c.inspection_type = "정밀" if "정밀" in it else ("서류" if "서류" in it else it)
        c.applied_on = _date(data.receipt_date)
        c.approved_on = _date(data.accepted_date)
        prev = latest_for_model(shipper_id, c.model)
        if prev and prev.get("receipt_no") != c.receipt_no:
            for key, label in (("materials", "재질"), ("maker_code", "제조업소")):
                old = prev.get(key)
                new = getattr(c, key)
                if old and old != new:
                    c.status[key] = "different"
                    c.previous[key] = ", ".join(old) if isinstance(old, list) else str(old)
                    c.warnings.append(f"이전 신고({prev.get('receipt_no')})와 {label}이(가) 다름")
    else:
        c.receipt_no = data.receipt_no
        c.sample_parts = data.samples
        mats = [s.material for s in data.samples if s.material]
        c.materials, c.material_codes, w = _norm_mat(mats, known_materials, code_map)
        c.warnings += w
        c.approved_on = _date(data.approval_date)
        c.applied_on = _date(data.applied_date)
        c.maker_code = (data.maker_code or "").upper()
        c.maker_name = data.maker_name or ""
        c.inspection_type = "정밀"
        if data.models:
            c.model = data.models[0].upper()
    for key in ("receipt_no", "materials", "maker_code"):
        if not getattr(c, key):
            c.status.setdefault(key, "need_check")
        else:
            c.status.setdefault(key, "ok")
    if any(w.startswith("재질 코드명 확인 필요") for w in c.warnings):
        c.status["materials"] = "need_check"
    if not re.fullmatch(r"\d{12}", c.receipt_no or ""):
        c.status["receipt_no"] = "need_check"
    return c


def save_original(shipper_id: str, data: bytes, filename: str) -> tuple[str, Path]:
    doc_id = uuid.uuid4().hex[:12]
    folder = get_settings().data_path / "registry" / shipper_id
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[\\/:*?\"<>|]", "_", filename)
    path = folder / f"{doc_id}_{safe}"
    path.write_bytes(data)
    return doc_id, path


def annotate(shipper_id: str, c: Candidate, need_color: bool | None = None) -> Candidate:
    """겹치는 기존 등록(existing)·Diff·빈 필수 칸(missing)을 붙인다. DB는 읽기만."""
    c.existing, c.diff = [], []
    if c.kind in ("수입신고서", "검역이력") and (c.model or c.receipt_no):
        old = get_product(shipper_id, c.model, c.receipt_no)
        if old is not None:
            c.existing.append("product")
            prop = d.propose_product(old, d.product_data(c), fill_only=c.kind == "검역이력")
            c.diff += d.diff(old, prop, "product")
    if c.receipt_no and (c.kind != "수입신고서" or c.inspection_type == "정밀"):
        got = store.get_record(c.receipt_no)
        if got:
            c.existing.append("record")
            old_rec = got[0].model_dump(mode="json")
            c.diff += d.diff(old_rec, d.propose_record(old_rec, c), "record")
    if c.kind != "시험성적서":
        nc = color_required(shipper_id) if need_color is None else need_color
        c.missing = missing_fields(c, nc)
    return c


def create_upload(
    shipper_id: str,
    files: list[tuple[str, bytes]],
    known: set[str],
    code_map: dict[str, str] | None = None,
    models: dict[str, str] | None = None,
    origin: str = "manual",
) -> dict:
    """models: 파일 이름 → 모델(드라이브 모델 폴더 이름). 판독 값에 모델이 없을 때만 쓴다."""
    cands: list[Candidate] = []
    done = registered_hashes()
    need_color = color_required(shipper_id)
    for filename, data in files:
        sha = content_hash(data)
        doc_id, path = save_original(shipper_id, data, filename)
        kind, parsed, parser, warns = read_file(path, filename)
        c = make_candidate(
            shipper_id, kind, parsed, filename, doc_id, parser, warns, known, code_map
        )
        if not c.model and models and models.get(filename):
            c.model = models[filename].upper()
        c.sha256 = sha
        c.origin = "drive" if origin == records.DRIVE_ORIGIN else "manual"
        if sha in done and c.origin != "drive":
            c.warnings.append(W_ALREADY)
        cands.append(annotate(shipper_id, c, need_color))
    return save_candidates(shipper_id, cands)


def save_candidates(shipper_id: str, cands: list[Candidate]) -> dict:
    """후보 묶음을 등록 대기(uploads 표, 로컬 SQLite)로 저장."""
    upload_id = uuid.uuid4().hex[:12]
    body = {
        "upload_id": upload_id,
        "shipper_id": shipper_id,
        "candidates": [c.model_dump() for c in cands],
    }
    store.save_upload(upload_id, shipper_id, body)
    return body


def get_upload(upload_id: str) -> dict:
    """등록 대기 묶음 다시 보기(검수 창). Diff는 지금 DB 기준으로 다시 계산한다."""
    body = store.get_upload(upload_id)
    if not body:
        raise AppError("not_found", "등록 후보가 없습니다. 다시 올려 주세요.", 404)
    sid = body["shipper_id"]
    need_color = color_required(sid)
    body["candidates"] = [
        annotate(sid, Candidate.model_validate(c), need_color).model_dump()
        for c in body["candidates"]
    ]
    return body


# 후보 칸 → 반영 대상 칸(담당자가 후보 칸을 직접 고치면 그 칸은 승인한 것으로 본다)
EDIT_TARGETS: dict[str, tuple[str, ...]] = {
    "product_ko": ("product.product_ko",),
    "product_en": ("product.product_en",),
    "materials": ("product.materials", "record.materials"),
    "material_codes": ("product.material_codes",),
    "colors": ("product.colors",),
    "maker_code": ("product.maker_code", "record.factory_code"),
    "maker_name": ("product.maker_name", "record.factory_name"),
    "maker_address": ("product.maker_address", "record.factory_address"),
    "applied_on": ("product.receipt_date", "record.applied_on"),
    "approved_on": ("product.accepted_date", "record.approved_on"),
    "inspection_type": ("product.inspection_type",),
    "sample_parts": ("record.sample_parts",),
}
EVIDENCE_SOURCE = {"수입신고서": "IMPORT_DECL", "시험성적서": "TEST_REPORT", "검역이력": "HISTORY"}
MEMO_FROM_SHEET = "검역이력 시트에서 옮김 - 시험성적서로 실적 재질 확인 필요"


def _accepted(edit: dict) -> set[str] | None:
    """승인한 칸. edits[].accept가 있으면 그것 + 담당자가 고친 칸, 없으면 None(모든 Diff 칸)."""
    if "accept" not in edit:
        return None
    out = set(edit.get("accept") or [])
    for k in edit:
        out |= set(EDIT_TARGETS.get(k, ()))
    return out


def _save_record(shipper_id: str, c: Candidate, accepted: set[str] | None) -> Record:
    got = store.get_record(c.receipt_no)
    old = got[0].model_dump(mode="json") if got else None
    data = d.apply(old, d.propose_record(old, c), "record", accepted)
    rec = Record.model_validate(data)
    if c.model and c.model not in rec.products:
        rec.products.append(c.model)
    base = product_base(c.product_ko)
    if base and base not in rec.product_names:
        rec.product_names.append(base)
    ev = Evidence(
        source=EVIDENCE_SOURCE[c.kind],  # type: ignore[arg-type]
        ref=c.doc_id or c.receipt_no,
        note=(f"{records.DRIVE_NOTE} " if c.origin == "drive" else "") + f"{c.kind} {c.filename}",
    )
    if all(e.ref != ev.ref for e in rec.evidence):
        rec.evidence.append(ev)
    if c.kind == "시험성적서" and c.applied_on:
        # 성적서 접수일은 유니패스 접수일자(rqstDt)와 대조만 한다(다르면 경고). 만료 계산에 쓰지 않는다
        info = approval_store.get(rec.record_no) or approval_store.ApprovalInfo(
            receipt_no=rec.record_no
        )
        info.report_applied_on = c.applied_on
        approval_store.put(info)
    if not approval_store.verified_date(rec.record_no):
        # 서류의 승인일(신고수리일 등)은 판정일자로 쓰지 않는다. 판정일자는 유니패스 API004·성적서 PDF·담당자 입력만
        rec.memo = "판정일자 확인 필요(유니패스 검사검역내역 조회)"
    elif old is None and c.kind == "검역이력":
        rec.memo = MEMO_FROM_SHEET
    return records.save(rec, shipper_id)


def commit_upload(upload_id: str, edits: list[dict], hold_diffs: bool = False) -> dict:
    """담당자가 확인·수정한 후보를 저장. edits = 고친 후보(cand_id 기준, 빠지면 원래 값).

    겹치는 후보: edits[].accept(["product.materials", "record.approved_on", …])에 든 칸만 반영한다.
    hold_diffs=True(드라이브 동기화·시트 이관)면 Diff가 있고 승인 목록이 없는 후보는 저장하지 않고
    새 등록 대기 묶음(pending_upload_id)으로 돌려 검수 창에서 승인받는다.
    """
    body = store.get_upload(upload_id)
    if not body:
        raise AppError("not_found", "등록 후보가 없습니다. 다시 올려 주세요.", 404)
    shipper_id = body["shipper_id"]
    by_id = {e.get("cand_id"): e for e in edits}
    saved_products, saved_records, skipped, already = 0, [], [], 0
    pending: list[Candidate] = []
    done = registered_hashes()
    new_hashes: dict[str, str] = {}
    for raw in body["candidates"]:
        edit = by_id.get(raw["cand_id"], {})
        fields = {k: v for k, v in edit.items() if k not in ("accept", "skip")}
        c = Candidate.model_validate({**raw, **fields})
        if edit.get("skip"):
            continue
        # 같은 내용이 이미 등록됨(드라이브 동기화·이전 올리기). 담당자가 칸을 고쳤으면 고친 값으로 등록한다
        changed = any(k != "cand_id" for k in fields) or "accept" in edit
        # 드라이브 자료는 늘 등록한다(같은 서류를 화면으로 먼저 올렸어도 드라이브 자료로 표시되게)
        dup = c.sha256 and (c.sha256 in done or c.sha256 in new_hashes)
        if dup and not changed and c.origin != "drive":
            already += 1
            continue
        if not c.receipt_no and c.kind != "검역이력":
            skipped.append(f"{c.filename}: 접수번호 없음")
            continue
        if not c.model and c.kind == "검역이력":
            skipped.append(f"{c.filename}: 모델 없음")
            continue
        if hold_diffs and raw.get("diff") and "accept" not in edit:
            pending.append(c)
            continue
        accepted = _accepted(edit)
        if c.kind in ("수입신고서", "검역이력"):
            old = get_product(shipper_id, c.model, c.receipt_no)
            prop = d.propose_product(old, d.product_data(c), fill_only=c.kind == "검역이력")
            data = d.apply(old, prop, "product", accepted)
            # 구글 드라이브 자료 표시: 드라이브에서 왔거나, 이미 드라이브 자료인 제품이면 유지(탭 2는 이것만 보인다)
            data["origin"] = (
                records.DRIVE_ORIGIN
                if c.origin == "drive" or (old and records.product_from_drive(old))
                else data.get("origin") or "manual"
            )
            save_product(shipper_id, data)
            saved_products += 1
            no_record = (c.kind == "수입신고서" and c.inspection_type != "정밀") or not c.receipt_no
            if no_record:
                if c.sha256:
                    new_hashes[c.sha256] = c.receipt_no
                continue
        rec = _save_record(shipper_id, c, accepted)
        saved_records.append(rec.record_no)
        if c.sha256:
            new_hashes[c.sha256] = c.receipt_no
    _remember(new_hashes)
    out = {
        "shipper_id": shipper_id,
        "products": saved_products,
        "records": saved_records,
        "skipped": skipped,
        "already": already,
        "pending": len(pending),
        "pending_upload_id": "",
        "pending_files": [c.filename for c in pending],
    }
    if pending:
        out["pending_upload_id"] = save_candidates(shipper_id, pending)["upload_id"]
    return out
