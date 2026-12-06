"""통지번호 찾기 2번: 유니패스 화물통관진행정보(API001)에서 찾기. 담당: YHS [신규] A2-2 (HS 요청 12/02)

순서(service._notice): 1 검역이력 승인번호 → **2 화물진행정보(이 파일)** → 3 맞혀 보기.
- 입력: 이 실적으로 신고한 검역이력 행(프로그램 행 + 구글 시트 화주 탭)의 화물관리번호·B/L 번호.
- 화물관리번호가 있으면 그것으로 1번 조회, 없으면 B/L 번호(H B/L → M B/L, 접수 연도·전년)로 조회한다.
- 응답 전체 글자에서 통지번호 형식(rules.NOTICE_RE)이면서 이 접수번호와 연도·뒤 8자리가 같은 번호를 찾는다.
  어느 칸에 통지번호가 오는지 정해 두지 않는다(칸 이름 확인 전 — 실제 응답으로 확인 필요).
- 찾은 번호는 검사검역내역(API004)에 1번 물어 결과가 있을 때만 정답으로 본다(형식만 같은 다른 번호 거르기).
- UNIPASS_MODE=live이고 화물진행정보 키(UNIPASS_CARGO_API_KEY)가 있을 때만 돈다. 아니면 건너뛰고 3번으로 간다.
- 한 실적에 MAX_CALLS번까지만 부른다. 통신 실패는 NetError 그대로(service가 이번 실행을 멈춤).
"""

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable

from app.a2_registry.approval import rules
from app.a2_registry.approval import unipass_api as api
from app.core.config import get_settings

MAX_CALLS = 12  # 한 실적에 화물진행정보를 부르는 최대 횟수
MAX_FOLLOW = 3  # B/L로 여러 화물이 나오면 화물관리번호로 다시 볼 최대 개수
_SPLIT = re.compile(r"[\s\-_/]")


def ready() -> bool:
    s = get_settings()
    return s.unipass_mode == "live" and bool(s.unipass_cargo_api_key)


def _clean(values: Iterable[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        v = re.sub(r"[^0-9A-Za-z]", "", v or "").upper()
        if v and v not in out:
            out.append(v)
    return out


def notices_in(root: ET.Element, receipt_no: str) -> list[str]:
    """응답의 모든 글자에서 이 접수번호의 통지번호 후보(형식·연도·뒤 8자리 일치). 순수 함수."""
    out: list[str] = []
    for el in root.iter():
        text = (el.text or "").upper()
        for chunk in (text, _SPLIT.sub("", text)):
            for cand in rules.NOTICE_RE.findall(chunk):
                if rules.notice_matches(cand, receipt_no) and cand not in out:
                    out.append(cand)
    return out


def _cargo_nos(root: ET.Element) -> list[str]:
    return _clean(el.text or "" for el in root.iter("cargMtNo"))


def find(receipt_no: str, cargo_nos: Iterable[str], bl_nos: Iterable[str]) -> str:
    """화물관리번호·B/L → 통지번호(없으면 ''). 인증 오류면 api.AuthError, 통신 실패면 api.NetError."""
    calls = 0
    seen: set[str] = set()

    def look(params: dict) -> ET.Element | None:
        nonlocal calls
        if calls >= MAX_CALLS:
            return None
        calls += 1
        return api.query_cargo(params)

    def answer(root: ET.Element | None) -> str:
        if root is None:
            return ""
        for cand in notices_in(root, receipt_no):
            if cand not in seen:
                seen.add(cand)
                if api.exists(cand):  # 검사검역내역에 결과가 있어야 정답
                    return cand
        return ""

    cargo = _clean(cargo_nos)
    for no in cargo:
        got = answer(look({"cargMtNo": no}))
        if got:
            return got
    year = int(receipt_no[:4]) if rules.valid_receipt(receipt_no) else 0
    for bl in _clean(bl_nos):
        for y in (year, year - 1) if year else ():
            for field in ("hblNo", "mblNo"):
                root = look({field: bl, "blYy": str(y)})
                got = answer(root)
                if got:
                    return got
                if root is None:
                    continue
                more = [c for c in _cargo_nos(root) if c not in cargo][:MAX_FOLLOW]
                for c in more:  # 여러 화물 → 화물관리번호로 다시
                    cargo.append(c)
                    got = answer(look({"cargMtNo": c}))
                    if got:
                        return got
    return ""
