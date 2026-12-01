"""드라이브 모델 폴더 → 수입신고서·시험성적서 등록 (드라이브는 가짜 목록으로 대신)."""

import json

import pytest

from app.a2_registry.drive_sync import service

DIR = "application/vnd.google-apps.folder"
TREE = {
    "root": [{"id": "sA", "name": "A기업", "mimeType": DIR}],
    "sA": [{"id": "docs", "name": "현품사진 및 한글표시 사항", "mimeType": DIR}],
    "docs": [{"id": "m1", "name": "RC-100", "mimeType": DIR}],
    "m1": [
        {"id": "f1", "name": "수입신고서.json", "mimeType": "application/json"},
        {"id": "f2", "name": "라벨.json", "mimeType": "application/json"},
        {"id": "f3", "name": "현품.jpg", "mimeType": "image/jpeg"},
        {"id": "p1", "name": "정밀실적 202300000777", "mimeType": DIR},
    ],
    "p1": [
        {"id": "f4", "name": "시험성적서.json", "mimeType": "application/json"},
        {"id": "f5", "name": "시험성적서.pdf", "mimeType": "application/pdf"},
    ],
}
DECL = {
    "kind": "수입신고서",
    "data": {
        "receipt_no": "202300000777",
        "receipt_date": "2023-04-10",
        "accepted_date": "2023-04-25",
        "inspection_type": "정밀",
        "product_en": "ELECTRIC RICE COOKER",
        "product_ko": "전기밥솥",
        "materials": [{"code": "", "name": "폴리프로필렌"}],
        "maker_code": "CN111111111",
        "maker_name": "ALPHA CO.",
        "maker_address": "NO. 1 ROAD",
    },
}
REPORT = {
    "kind": "시험성적서",
    "data": {
        "receipt_no": "202300000777",
        "approval_date": "2023-04-25",
        "samples": [{"material": "폴리프로필렌", "part": "뚜껑", "color": None, "remark": ""}],
        "models": [],
    },
}
FILES = {"f1": DECL, "f4": REPORT}


def test_collect_finds_decl_report_and_precise_folder():
    got = service.collect("root", "A", lambda fid: TREE.get(fid, []))
    assert got["ok"] and got["models"] == 1
    assert [(f["id"], f["model"]) for f in got["files"]] == [("f1", "RC-100"), ("f4", "RC-100")]
    assert got["other"] == {"image": 1, "pdf": 1}


def test_collect_reports_missing_shipper():
    got = service.collect("root", "B", lambda fid: TREE.get(fid, []))
    assert not got["ok"] and "B기업" in got["reason"]


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DRIVE_INBOX_FOLDER_ID", "root")
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.core.storage import local_db

    local_db.migrate()
    yield
    get_settings.cache_clear()


def test_sync_registers_once(db, monkeypatch):
    from app.a2_registry.law_codes import service as law_codes
    from app.a2_registry.products.service import products_for
    from app.a2_registry.records.service import get_record
    from app.core.storage import drive, google_auth

    monkeypatch.setattr(drive, "status", lambda: {"ok": True, "reason": ""})
    monkeypatch.setattr(google_auth, "headers", lambda: {"Authorization": "x"})
    monkeypatch.setattr(service, "list_with_version", lambda fid, h: TREE.get(fid, []))
    monkeypatch.setattr(drive, "download", lambda fid, h: json.dumps(FILES[fid]).encode())
    monkeypatch.setattr(law_codes, "material_code_map", lambda: {"폴리프로필렌": "D1000003000000"})

    res = service.sync_shipper("A", set())
    assert res["ok"] and res["new"] == 2 and res["products"] == 1
    assert res["records"] == ["202300000777", "202300000777"]
    prod = products_for("A")[0]
    assert prod["model"] == "RC-100" and prod["material_codes"] == ["D1000003000000"]
    assert prod["origin"] == "drive"
    rec = get_record("202300000777")
    assert rec.factory_code == "CN111111111" and rec.sample_parts[0].part == "뚜껑"
    from app.a2_registry.records.service import from_drive

    assert from_drive(rec)

    again = service.sync_shipper("A", set())
    assert again["ok"] and again["new"] == 0 and again["products"] == 0


def test_sync_without_drive_changes_nothing(db, monkeypatch):
    from app.core.storage import drive

    monkeypatch.setattr(drive, "status", lambda: {"ok": False, "reason": "token.json 없음"})
    res = service.sync_shipper("A", set())
    assert not res["ok"] and "드라이브 미연결" in res["reason"]


def test_folder_name_from_shipper_settings(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        service, "get_rules", lambda sid: SimpleNamespace(drive_folder_name="가명폴더")
    )
    assert service.shipper_folder_names("A") == ["가명폴더", "A기업", "A"]
    monkeypatch.setattr(service, "get_rules", lambda sid: SimpleNamespace())
    assert service.shipper_folder_names("A") == ["A기업", "A"]


def test_changed_file_is_read_again_and_manual_duplicate_skipped(db, monkeypatch):
    import copy

    from app.a2_registry.law_codes import service as law_codes
    from app.a2_registry.upload.service import W_ALREADY, commit_upload, create_upload
    from app.core.storage import drive, google_auth

    tree = copy.deepcopy(TREE)
    files = copy.deepcopy(FILES)
    monkeypatch.setattr(drive, "status", lambda: {"ok": True, "reason": ""})
    monkeypatch.setattr(google_auth, "headers", lambda: {"Authorization": "x"})
    monkeypatch.setattr(service, "list_with_version", lambda fid, h: tree.get(fid, []))
    monkeypatch.setattr(drive, "download", lambda fid, h: json.dumps(files[fid]).encode())
    monkeypatch.setattr(law_codes, "material_code_map", lambda: {})

    assert service.sync_shipper("A", set())["new"] == 2

    # 같은 내용을 화면에서 다시 올리면 "이미 등록됨"으로 걸러진다
    up = create_upload("A", [("수입신고서.json", json.dumps(DECL).encode())], set())
    assert W_ALREADY in up["candidates"][0]["warnings"]
    out = commit_upload(up["upload_id"], [])
    assert out["already"] == 1 and out["products"] == 0

    # 드라이브에서 파일이 바뀌면(버전 다름) 다시 읽는다 — 기존 등록과 겹치고 값이 다르면 바로 덮지 않고 검수 대기
    tree["m1"][0] = {**tree["m1"][0], "md5Checksum": "new"}
    files["f1"]["data"]["maker_address"] = "NO. 2 ROAD"
    again = service.sync_shipper("A", set())
    assert again["new"] == 1 and again["products"] == 0 and again["pending"] == 1
    from app.a2_registry.products.service import get_product
    from app.a2_registry.upload.service import get_upload

    assert get_product("A", "RC-100", DECL["data"]["receipt_no"])["maker_address"] != "NO. 2 ROAD"
    pend = get_upload(again["pending_upload_id"])["candidates"][0]
    assert [(x["field"], x["change"]) for x in pend["diff"] if x["target"] == "product"] == [
        ("maker_address", "changed")
    ]
    # 승인 전에는 '가져옴'으로 적지 않아 다음 동기화 때 다시 검수 대기로 올라온다
    assert service.sync_shipper("A", set())["pending"] == 1
    # 승인한 칸만 반영
    commit_upload(
        again["pending_upload_id"],
        [{"cand_id": pend["cand_id"], "accept": ["product.maker_address"]}],
    )
    assert get_product("A", "RC-100", DECL["data"]["receipt_no"])["maker_address"] == "NO. 2 ROAD"


def test_collect_missing_folders_creates_nothing():
    """화주 폴더·모델 서류 폴더가 없으면 이유만 돌려준다. collect는 목록 함수만 받아 쓰기를 할 수 없다."""
    calls: list[str] = []

    def list_fn(fid: str) -> list[dict]:
        calls.append(fid)
        return {"root": [{"id": "s", "name": "A기업", "mimeType": DIR}], "s": []}.get(fid, [])

    out = service.collect("root", "A", list_fn)
    assert not out["ok"] and "폴더 없음" in out["reason"] and out["files"] == []
    out = service.collect("empty-root", "A", list_fn)
    assert not out["ok"] and "화주 폴더 없음" in out["reason"]


def test_only_drive_records_listed_and_dummy_not_inserted(db, monkeypatch):
    import copy

    from fastapi.testclient import TestClient

    from app.a2_registry.law_codes import service as law_codes
    from app.a2_registry.upload.service import commit_upload, create_upload
    from app.core.storage import drive, google_auth
    from app.main import app

    monkeypatch.setenv("AUTH_ENABLED", "false")
    from app.core.config import get_settings

    get_settings.cache_clear()
    # 화면으로만 올린 실적(드라이브 아님)
    manual = copy.deepcopy(DECL)
    manual["data"]["receipt_no"] = "202300000888"
    up = create_upload("A", [("수입신고서.json", json.dumps(manual).encode())], set())
    commit_upload(up["upload_id"], [])
    # 드라이브: 진짜 1건 + 더미 1건
    dummy = copy.deepcopy(DECL)
    dummy["data"].update(receipt_no="202300000999", maker_name="VIRTUAL APPLIANCE CO.")
    tree = copy.deepcopy(TREE)
    tree["m1"].append({"id": "f9", "name": "수입신고서 2.json", "mimeType": "application/json"})
    files = {**FILES, "f9": dummy}
    monkeypatch.setattr(drive, "status", lambda: {"ok": True, "reason": ""})
    monkeypatch.setattr(google_auth, "headers", lambda: {"Authorization": "x"})
    monkeypatch.setattr(service, "list_with_version", lambda fid, h: tree.get(fid, []))
    monkeypatch.setattr(drive, "download", lambda fid, h: json.dumps(files[fid]).encode())
    monkeypatch.setattr(law_codes, "material_code_map", lambda: {})
    res = service.sync_shipper("A", set())
    assert res["dummy"] == 1

    client = TestClient(app)
    recs = client.get("/api/registry/records", params={"shipper_id": "A", "status": ""}).json()
    assert [r["record_no"] for r in recs] == ["202300000777"]
    prods = client.get("/api/registry/products", params={"shipper_id": "A"}).json()
    assert [p["receipt_no"] for p in prods] == ["202300000777"]
