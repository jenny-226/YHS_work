"""겹치는 서류: 바로 덮지 않고 Diff(바뀐 값·새로 채운 값) → 승인한 칸만 반영 (HS 요청 12/01). 가상 자료만."""

import json

import pytest

from app.a2_registry.upload import diff as d
from app.a2_registry.upload.models import Candidate

DECL = {
    "kind": "수입신고서",
    "data": {
        "receipt_no": "202300000888",
        "receipt_date": "2023-05-01",
        "accepted_date": "2023-05-10",
        "inspection_type": "서류",
        "product_en": "FRYING PAN(PAN-24)",
        "product_ko": "프라이팬(PAN-24)",
        "materials": [{"code": "", "name": "금속제"}],
        "maker_code": "",
        "maker_name": "BETA CO.",
        "maker_address": "",
    },
}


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


def test_diff_marks_filled_and_changed_only():
    old = {
        "maker_code": "",
        "maker_name": "BETA CO.",
        "materials": ["금속제"],
        "product_ko": "프라이팬",
    }
    new = {
        "maker_code": "CN222",
        "maker_name": "BETA CO. LTD",
        "materials": [],
        "product_ko": "프라이팬",
    }
    items = d.diff(old, d.propose_product(old, new, fill_only=False), "product")
    got = {(i.field, i.change) for i in items}
    assert got == {
        ("maker_code", "filled"),
        ("maker_name", "changed"),
    }  # 빈 새 값(재질)은 지우지 않음
    # 시트 이관(fill_only)은 빈 칸만 채운다
    items = d.diff(old, d.propose_product(old, new, fill_only=True), "product")
    assert {(i.field, i.change) for i in items} == {("maker_code", "filled")}


def test_apply_only_accepted_fields():
    old = {"maker_code": "", "maker_name": "A"}
    prop = {"maker_code": "CN1", "maker_name": "B"}
    out = d.apply(old, prop, "product", {"product.maker_code"})
    assert out == {"maker_code": "CN1", "maker_name": "A"}
    assert d.apply(None, prop, "product", set()) == prop  # 기존 등록이 없으면 새로 등록


def test_record_history_fills_blanks_only():
    c = Candidate(
        cand_id="x",
        kind="검역이력",
        filename="f",
        receipt_no="1",
        maker_code="CN9",
        materials=["유리제"],
    )
    old = {"record_no": "1", "factory_code": "CN1", "materials": [], "approved_on": None}
    prop = d.propose_record(old, c)
    assert prop["factory_code"] == "CN1" and prop["materials"] == ["유리제"]


def test_upload_overlap_holds_until_approved(db):
    from app.a2_registry.products.service import get_product
    from app.a2_registry.upload.service import commit_upload, create_upload

    first = create_upload("B", [("PAN-24 수입신고서.json", json.dumps(DECL).encode())], set())
    assert first["candidates"][0]["diff"] == [] and first["candidates"][0]["existing"] == []
    commit_upload(first["upload_id"], [])
    assert "해외제조업소 코드" in first["candidates"][0]["missing"]

    changed = json.loads(json.dumps(DECL))
    changed["data"]["maker_code"] = "CN333333333"
    changed["data"]["maker_name"] = "BETA CO. LTD"
    up = create_upload("B", [("PAN-24 수입신고서 v2.json", json.dumps(changed).encode())], set())
    cand = up["candidates"][0]
    assert cand["existing"] == ["product"]
    assert {(x["field"], x["change"]) for x in cand["diff"]} == {
        ("maker_code", "filled"),
        ("maker_name", "changed"),
    }
    # 드라이브·시트 흐름(hold_diffs): 저장하지 않고 검수 대기
    held = commit_upload(up["upload_id"], [], hold_diffs=True)
    assert held["pending"] == 1 and held["products"] == 0
    assert get_product("B", "PAN-24", "202300000888")["maker_code"] == ""
    # 승인: 코드만 반영, 회사명은 그대로
    commit_upload(
        held["pending_upload_id"], [{"cand_id": cand["cand_id"], "accept": ["product.maker_code"]}]
    )
    p = get_product("B", "PAN-24", "202300000888")
    assert p["maker_code"] == "CN333333333" and p["maker_name"] == "BETA CO."
