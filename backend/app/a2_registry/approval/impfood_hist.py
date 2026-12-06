"""수입식품정보마루(impfood.mfds.go.kr) 수입식품 상세 화면에서 실적접수번호 1개의 신고필증발급일자 읽기.
담당: YHS [신규] A2-2·A2-3 (YHS 실습 코드 lookup_hist.py 12/03 이식)

- 상세 화면 CFCCC01F03?rcno=<실적접수번호>의 th/td 표에서 '신고필증발급일자'(없으면 '수입일자')를 읽는다.
- 12/03 확인: B사 정밀검사 실적 3건에서 이 날짜가 유니패스 검사검역내역 판정일자(inscQuanDtrmDt)와 모두 같았다.
  → 유니패스·성적서 PDF·수입신고서 수리일자가 없을 때 판정일자 출처(IMPFOOD)로 쓴다(service._apply_docs).
- 화면은 정밀검사·서류검사를 나누어 보여 주지 않는다. 서류검사 신고번호를 넣어도 날짜가 나오므로
  '이 번호가 정밀검사 실적인지'는 이 파일이 판단하지 않는다(실적 목록에 있는 번호만 조회한다).
- 화면 HTML을 읽는 방식이라 식약처가 화면을 바꾸면 깨질 수 있다. 표를 못 읽으면 None(없음)으로 두고
  짐작하지 않는다(→ 확인 필요).
- 결과(날짜·라벨만)는 하루 동안 로컬 캐시(api_cache)에 둔다. 제품명·업소명은 저장·로그하지 않는다.
  요청 사이를 띄운다(REQUEST_GAP_SEC). 키는 필요 없다.
"""

import re
import time
from html.parser import HTMLParser

import httpx

from app.a2_registry.approval import rules
from app.core.storage import work_db_more as store

DETAIL_URL = "https://impfood.mfds.go.kr/CFCCC01F03"
REFERER_URL = "https://impfood.mfds.go.kr/CFCCC01F01/getList"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# ── 화면 표의 칸 이름(라벨). 이 파일 맨 위 한 곳에서만 정한다 ──
LABEL_ISSUED = "신고필증발급일자"
LABEL_IMPORTED = "수입일자"  # 발급일자가 없을 때만
DATE_LABELS = (LABEL_ISSUED, LABEL_IMPORTED)

CACHE_KEY = "impfood_hist:"
CACHE_HOURS = 24
TIMEOUT_SEC = 15
REQUEST_GAP_SEC = 0.5  # 식약처 화면에 연달아 요청하지 않게
_last_request = 0.0
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


class ImpfoodError(Exception):
    """통신 실패(못 찾음과 다름). 글에는 오류 종류 이름만 둔다."""


class _DetailParser(HTMLParser):
    """상세 화면의 <th>라벨</th><td>값</td> 쌍을 dict로(같은 라벨은 처음 값만)."""

    def __init__(self) -> None:
        super().__init__()
        self._in_th = False
        self._in_td = False
        self._buf: list[str] = []
        self._last_th = ""
        self.fields: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._last_th = ""
        elif tag == "th" and dict(attrs).get("scope") != "col":
            self._in_th, self._buf = True, []
        elif tag == "td" and self._last_th:
            self._in_td, self._buf = True, []

    def handle_endtag(self, tag: str) -> None:
        if tag == "th" and self._in_th:
            self._in_th = False
            self._last_th = " ".join("".join(self._buf).split())
        elif tag == "td" and self._in_td:
            self._in_td = False
            val = " ".join("".join(self._buf).split())
            if self._last_th and self._last_th not in self.fields and val:
                self.fields[self._last_th] = val
            self._last_th = ""

    def handle_data(self, data: str) -> None:
        if self._in_th or self._in_td:
            self._buf.append(data)


def parse_html(html: str) -> dict[str, str] | None:
    """상세 화면 HTML → {"issued_on": ISO 날짜, "label": 읽은 칸 이름}. 날짜 칸이 없으면 None. 순수 함수."""
    p = _DetailParser()
    p.feed(html)
    p.close()
    for label in DATE_LABELS:
        iso = rules.to_iso(p.fields.get(label, ""))
        if iso and _ISO.fullmatch(iso):
            return {"issued_on": iso, "label": label}
    return None


def fetch_html(record_no: str) -> str:
    """상세 화면 HTML 받기. 통신 실패면 ImpfoodError(종류 이름만)."""
    global _last_request
    wait = REQUEST_GAP_SEC - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": REFERER_URL,
        "User-Agent": USER_AGENT,
    }
    try:
        r = httpx.get(
            DETAIL_URL, params={"rcno": record_no.strip()}, headers=headers, timeout=TIMEOUT_SEC
        )
        r.raise_for_status()
        return r.text
    except httpx.HTTPError as e:
        raise ImpfoodError(f"수입식품정보마루 조회 실패({type(e).__name__})") from None
    finally:
        _last_request = time.monotonic()


def lookup(record_no: str, force: bool = False) -> dict[str, str] | None:
    """실적접수번호 → {"issued_on", "label"} (없으면 None). 하루 캐시. force면 다시 읽는다.
    접수번호 형식(숫자 12자리)이 아니면 부르지 않고 None."""
    no = record_no.strip()
    if not rules.valid_receipt(no):
        return None
    ck = CACHE_KEY + no
    if not force:
        hit = store.cache_get(ck, CACHE_HOURS)
        if isinstance(hit, dict):
            return hit.get("item")
    item = parse_html(fetch_html(no))
    store.cache_put(ck, {"item": item})
    return item
