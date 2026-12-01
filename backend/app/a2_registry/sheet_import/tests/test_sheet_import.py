"""기존 검역이력 시트 이관: 빈 필수 칸 '보완 필요', 겹치면 검수 대기 (HS 요청 12/01). Supabase는 가짜 조회로 대신."""

import pytest

from app.a2_registry.sheet_import import service
from app.core.schema.history import (
    C_MAKER,
    C_MATERIAL,
    C_NAME_EN,
    C_NAME_KO,
    C_RECORD,
    COLOR_COLUMN,
)


def _row(no: int, **cells: str) -> dict:
    return {"workbook": "검역이력.xlsx", "sheet": "B기업", "row_no": no, "cells": cells}


ROWS = [
    _row(
        2,
        **{
            C_NAME_KO: "프라이팬(PAN-24)",
            C_NAME_EN: "FRYING PAN(PAN-24)",
            C_MAKER: "BETA CO. (CN444444444)",
            C_MATERIAL: "금속제, 불소수지",
            COLOR_COLUMN: "흑색",
            C_RECORD: "202400000501 (2024.03.02)",
        },
    ),
    _row(
        3, **{C_NAME_KO: "냄비(POT-14)", C_NAME_EN: "POT(POT-14)", C_MAKER: "BETA CO."}
    ),  # 코드·재질·실적·색상 없음
    _row(4, **{C_NAME_KO: "프라이팬 부분품(PAN-24)", C_MATERIAL: "금속제"}),  # 부분품 행: 건너뜀
    _row(5, **{C_NAME_KO: "", C_NAME_EN: ""}),  # 빈 행 = 신고건 경계
]


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.core.storage import local_db

    local_db.migrate()
    yield
    get_settings.cache_clear()


def fake_select(rows: list[dict]):
    calls: list[tuple[str, dict]] = []

    def select(table, params, user_token=None, limit=1000):
        calls.append((table, params))
        if params.get("offset", "0") != "0":
            return []
        if table == "samc_files":
            return [{"path": "검역이력.xlsx"}]
        return rows

    select.calls = calls  # type: ignore[attr-defined]
    return select


def test_rows_to_candidates_marks_need_fix():
    cands, skipped = service.rows_to_candidates("B", ROWS, set(), {}, need_color=True)
    assert skipped == {"부분품 행": 1}
    by = {c.model: c for c in cands}
    pan = by["PAN-24"]
    assert pan.maker_code == "CN444444444" and pan.receipt_no == "202400000501"
    assert pan.approved_on == "2024-03-02" and pan.colors == ["흑색"] and pan.missing == []
    pot = by["POT-14"]
    assert pot.missing == ["재질", "해외제조업소 코드", "실적접수번호", "색상"]
    assert any(w.startswith("보완 필요") for w in pot.warnings)
    assert pot.materials == [] and pot.maker_code == ""  # 지어내지 않는다


def test_import_registers_and_holds_overlap(db):
    from app.a2_registry.products.service import get_product, update_product
    from app.a2_registry.records.service import get_record

    sel = fake_select(ROWS)
    out = service.import_sheet("B", "token", set(), {}, select=sel)
    assert out["ok"] and out["products"] == 2 and out["records"] == 1 and out["need_fix"] == 1
    assert get_record("202400000501").factory_code == "CN444444444"
    # 읽기만: Supabase에는 조회(select)만 부른다
    assert {t for t, _ in sel.calls} == {"samc_files", "samc_sheet_rows"}

    # 같은 내용 다시 가져오기 → 이미 등록됨
    again = service.import_sheet("B", "token", set(), {}, select=fake_select(ROWS))
    assert again["already"] == 2 and again["products"] == 0

    # 담당자가 표에서 빈 칸을 고침 → 보완 필요가 줄어든다
    p = update_product(
        "B", "POT-14", "", {"maker_code": "cn555555555", "materials": "스테인리스, 유리제"}
    )
    assert p["maker_code"] == "CN555555555" and p["materials"] == ["스테인리스", "유리제"]
    assert get_product("B", "POT-14", "")["edited"] == ["maker_code", "materials"]

    # 시트가 바뀌어 빈 칸(색상)을 새로 채울 수 있으면 → 검수 대기(바로 덮지 않음)
    rows = [dict(r, cells=dict(r["cells"])) for r in ROWS]
    rows[1]["cells"][COLOR_COLUMN] = "적색"
    third = service.import_sheet("B", "token", set(), {}, select=fake_select(rows))
    assert third["pending"] == 1 and third["products"] == 0
    assert get_product("B", "POT-14", "").get("colors") == []


def test_import_without_login_changes_nothing(monkeypatch):
    monkeypatch.setattr(service, "_token", lambda tok: None)
    out = service.import_sheet("B", None, set(), {}, select=fake_select(ROWS))
    assert not out["ok"] and "로그인" in out["reason"]


def test_bad_date_rejected(db):
    from app.a2_registry.products.service import save_product, update_product
    from app.core.errors import AppError

    save_product("A", {"model": "RC-1", "receipt_no": "1", "materials": []})
    with pytest.raises(AppError):
        update_product("A", "RC-1", "1", {"accepted_date": "어제"})
    with pytest.raises(AppError):
        update_product("A", "RC-1", "1", {"model": "X"})
