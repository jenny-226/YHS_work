"""수입식품정보마루 상세 화면 읽기(impfood_hist) — 네트워크 없이. 담당: YHS"""

import pytest

from app.a2_registry.approval import impfood_hist

DETAIL = """<html><body><table class="board_view"><tbody>
<tr><th scope="row">구분</th><td>기구또는용기.포장</td></tr>
<tr><th scope="row">제품명(한글)</th><td>가상 냄비</td></tr>
<tr><th scope="row">해외업소</th><td>VIRTUAL MAKER CO.</td></tr>
<tr><th scope="row">신고필증발급일자</th><td> 2022-07-28 </td></tr>
<tr><th scope="row">가공일자(축산물)</th><td>-</td></tr>
</tbody></table></body></html>"""


def test_parse_reads_issued_date_only():
    assert impfood_hist.parse_html(DETAIL) == {
        "issued_on": "2022-07-28",
        "label": "신고필증발급일자",
    }


def test_parse_falls_back_to_import_date():
    html = DETAIL.replace("신고필증발급일자", "수입일자").replace("2022-07-28", "2022.07.29")
    assert impfood_hist.parse_html(html) == {"issued_on": "2022-07-29", "label": "수입일자"}


def test_parse_without_date_is_none():
    assert impfood_hist.parse_html("<html><body>조회 결과가 없습니다</body></html>") is None
    assert impfood_hist.parse_html(DETAIL.replace(" 2022-07-28 ", "-")) is None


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


def test_lookup_caches_one_day_and_skips_bad_number(db, monkeypatch):
    calls: list[str] = []

    def fake(no):
        calls.append(no)
        return DETAIL

    monkeypatch.setattr(impfood_hist, "fetch_html", fake)
    assert impfood_hist.lookup("202200470586")["issued_on"] == "2022-07-28"
    assert impfood_hist.lookup("202200470586")["issued_on"] == "2022-07-28"
    assert calls == ["202200470586"]  # 두 번째는 캐시
    assert impfood_hist.lookup("2026000455909") is None  # 13자리: 부르지 않음
    assert calls == ["202200470586"]
    impfood_hist.lookup("202200470586", force=True)
    assert len(calls) == 2


def test_lookup_caches_not_found_too(db, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(impfood_hist, "fetch_html", lambda no: calls.append(no) or "<html></html>")
    assert impfood_hist.lookup("202100746752") is None
    assert impfood_hist.lookup("202100746752") is None
    assert len(calls) == 1


def test_fetch_error_names_only_error_type(monkeypatch):
    def boom(*a, **k):
        raise impfood_hist.httpx.ConnectError("secret detail")

    monkeypatch.setattr(impfood_hist.httpx, "get", boom)
    monkeypatch.setattr(impfood_hist, "REQUEST_GAP_SEC", 0)
    with pytest.raises(impfood_hist.ImpfoodError) as e:
        impfood_hist.fetch_html("202200470586")
    assert str(e.value) == "수입식품정보마루 조회 실패(ConnectError)"
