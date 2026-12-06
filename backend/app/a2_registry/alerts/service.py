"""실적·해외제조업소 코드 만료 알림: 3개월 전·1개월 전 이메일, 대상·단계별 1번만. 담당: YHS [개선] A2-3·A2-5

해외제조업소 코드(A2-5, RULES 11-8-1)도 같은 메일·같은 발송 기록(alerts_sent)을 쓴다.
실적 만료일 = 검증된 판정일자 + 5년(records/service.py). 판정일자가 없으면(확인 필요·판정 전) 알림 대상이 아니다.
기록 키: 실적은 "<실적번호>:<만료일>", 업소코드는 "factory_code:<코드>:<만료일>" — 같은 대상·같은 단계·같은 만료일 1회.
  판정일자가 바뀌어 만료일이 바뀌면 키가 달라져 단계를 처음부터 다시 센다(HS 요청 12/01).
  만료일이 뒤로 밀리면(연장) 키가 달라져 단계를 처음부터 다시 센다.
  늦게 확인해 두 단계에 동시에 걸리면 가까운 단계(30일) 1번만(stage_for). 취소·확인 필요 코드는 보내지 않는다.
  확인 시점: 프로그램 시작 후 첫 조회 때 1번, [새로고침] 때(check_factories). 메일 계정이 없으면 보내지 않고
  화면에 '알림 대기'로 남긴다(보낸 것으로 기록하지 않음).

제안서와 다름: 미팅 11/24 합의(기존 도구는 6개월·3개월 전 시트 표시). 단계는 설정값 ALERT_DAYS_BEFORE(90,30).
만료 실적은 지우지 않는다. 메일 계정이 없으면 보내지 않고 이유를 돌려준다(DESIGN 6장).
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel
from pydantic import Field as PField

from app.a2_registry.approval import store as approval_store
from app.a2_registry.factory_codes import service as factory_codes
from app.a2_registry.records import service as records
from app.core.config import get_settings
from app.core.schema.record import Record
from app.core.storage import gmail
from app.core.storage import work_db_more as store

FACTORY_KEY = "factory_code:"


class AlertItem(BaseModel):
    kind: Literal["record", "factory_code"] = "record"
    record_no: str  # 실적번호. kind=factory_code면 업소코드
    factory: str
    materials: list[str]
    expires_on: str
    days_left: int
    stage: int  # 90 · 30
    models: list[str] = PField(default_factory=list)
    alternative: str = ""  # 대체 실적 번호(같은 공장·재질 포함·더 늦게 만료)
    expires_source: str = ""  # 업소코드 만료일 출처: 식약처 · 추정 · 담당자 입력
    applied_on: str = ""  # 실적 접수일자(rqstDt) — 표시만
    approved_on: str = ""  # 실적 판정일자(inscQuanDtrmDt) — 만료 기준
    date_source: str = ""  # 판정일 출처: UNIPASS · PDF · MANUAL
    sent: bool = False

    @property
    def sent_key(self) -> str:
        if self.kind == "record":
            return record_sent_key(self.record_no, self.expires_on)
        return factory_sent_key(self.record_no, self.expires_on)


def record_sent_key(record_no: str, expires_on: str) -> str:
    return f"{record_no}:{expires_on}"


def factory_sent_key(code: str, expires_on: str) -> str:
    return f"{FACTORY_KEY}{code}:{expires_on}"


def stage_for(days_left: int, stages: list[int]) -> int | None:
    """남은 날 → 알림 단계(가장 작은, 남은 날 이상인 단계). 이미 만료(음수)면 None. 순수 함수."""
    if days_left < 0:
        return None
    hit = [s for s in sorted(stages) if days_left <= s]
    return hit[0] if hit else None


def _alternative(rec: Record, pool: list[Record]) -> str:
    for other in pool:
        if other.record_no == rec.record_no or other.status == "만료":
            continue
        if other.factory_code != rec.factory_code:
            continue
        if not set(rec.materials) <= set(other.materials):
            continue
        if (other.expires_on or "") > (rec.expires_on or ""):
            return other.record_no
    return ""


def expiring(
    shipper_id: str | None, within_days: int | None = None, today: date | None = None
) -> list[AlertItem]:
    today = today or date.today()
    stages = get_settings().alert_days
    limit = within_days if within_days is not None else (max(stages) if stages else 90)
    # 구글 드라이브에서 가져온 실적만 알림 대상(더미 제외, HS 요청 11/30·12/01)
    pool = [
        r
        for r in records.list_records(shipper_id, today=today)
        if records.from_drive(r) and not records.record_is_dummy(r)
    ]
    out: list[AlertItem] = []
    for rec in pool:
        exp = records.to_date(rec.expires_on)
        if not exp:
            continue
        days = (exp - today).days
        if days < 0 or days > limit:
            continue
        stage = stage_for(days, stages) or limit
        info = approval_store.get(rec.record_no)
        out.append(
            AlertItem(
                record_no=rec.record_no,
                factory=f"{rec.factory_name} ({rec.factory_code})".strip(),
                materials=rec.materials,
                expires_on=rec.expires_on or "",
                days_left=days,
                stage=stage,
                models=rec.products,
                alternative=_alternative(rec, pool),
                applied_on=rec.applied_on or "",
                approved_on=rec.approved_on or "",
                date_source=info.date_source if info else "",
                sent=store.alert_sent(record_sent_key(rec.record_no, rec.expires_on or ""), stage),
            )
        )
    out.extend(_factory_items(limit, stages, today))
    return sorted(out, key=lambda a: a.days_left)


def _factory_items(limit: int, stages: list[int], today: date) -> list[AlertItem]:
    """해외제조업소 코드 만료 임박(A2-5). 취소·확인 필요(만료일 없음)·이미 만료 코드는 넣지 않는다."""
    out: list[AlertItem] = []
    for f in factory_codes.list_factories(within_days=limit, today=today):
        days = f.days_left or 0
        stage = stage_for(days, stages) or limit
        exp = f.expires_on or ""
        out.append(
            AlertItem(
                kind="factory_code",
                record_no=f.code,
                factory=f"{f.name} ({f.code})".strip(),
                materials=[],
                expires_on=exp,
                days_left=days,
                stage=stage,
                models=f.models,
                expires_source=f.expires_source
                + (" (추정)" if f.estimated and f.expires_source != "추정" else ""),
                sent=store.alert_sent(factory_sent_key(f.code, exp), stage),
            )
        )
    return out


def factory_due(today: date | None = None) -> list[AlertItem]:
    """지금 보내야 할 업소코드 알림(단계 안에 들었고 아직 안 보냄). 순수 계산 + 발송 기록 조회."""
    today = today or date.today()
    stages = get_settings().alert_days
    if not stages:
        return []
    return [
        a
        for a in _factory_items(max(stages), stages, today)
        if stage_for(a.days_left, stages) is not None and not a.sent
    ]


def notify_factories(today: date | None = None) -> dict:
    """업소코드 만료 알림 메일. 보낸 것만 기록. 메일 계정이 없으면 보내지 않고 대기 건수만."""
    due = factory_due(today)
    if not due:
        return {"sent": 0, "pending": 0, "reason": ""}
    ok, why = gmail.configured()
    if not ok:
        return {"sent": 0, "pending": len(due), "reason": f"메일 계정을 설정하세요 ({why})"}
    subject, body = mail_text(due, "해외제조업소 코드")
    sent, err = gmail.send(subject, body)
    if not sent:
        return {"sent": 0, "pending": len(due), "reason": err}
    to = ", ".join(gmail.recipients())
    for a in due:
        store.mark_alert_sent(a.sent_key, a.stage, to)
    return {"sent": len(due), "pending": 0, "reason": ""}


def check_factories(force: bool = False, today: date | None = None) -> dict:
    """확인 1번: 식약처 조회(하루 캐시, force면 다시) → 만료 알림. 프로그램 시작 후 첫 조회·[새로고침]에서 부른다."""
    return {"lookup": factory_codes.refresh_lookups(force), "notify": notify_factories(today)}


def summary(items: list[AlertItem]) -> dict[int, int]:
    out: dict[int, int] = {}
    for a in items:
        out[a.stage] = out.get(a.stage, 0) + 1
    return out


def mail_text(items: list[AlertItem], shipper_label: str) -> tuple[str, str]:
    """(제목, 본문) — DESIGN 6장 미리보기 형식."""
    counts = summary(items)
    parts = [f"{_stage_label(s)} 안 {n}건" for s, n in sorted(counts.items())]
    subject = f"[실적·업소코드 만료 예정] {' · '.join(parts)} ({shipper_label})"
    lines = []
    for a in items:
        if a.kind == "factory_code":
            lines.append(
                f"- [해외제조업소 코드] {a.factory} · 만료 {a.expires_on.replace('-', '.')}"
                f" (D-{a.days_left}, 만료일 출처: {a.expires_source or '-'}) → 갱신 등록 필요"
            )
            lines.append(f"  이 코드를 쓰는 모델: {', '.join(a.models) or '-'}")
            continue
        lines.append(
            f"- {a.record_no} · {a.factory} · {', '.join(a.materials)} · 만료 "
            f"{_dot(a.expires_on)} (D-{a.days_left})"
        )
        lines.append(
            f"  접수일자 {_dot(a.applied_on) or '-'} · 판정일자 {_dot(a.approved_on) or '-'}"
            f" (판정일 출처: {DATE_SOURCE_LABEL.get(a.date_source, a.date_source or '-')})"
        )
        alt = (
            f"대체 실적 {a.alternative}" if a.alternative else "대체 실적 없음, 정밀검사 준비 필요"
        )
        lines.append(f"  인정 모델: {', '.join(a.models) or '-'} → {alt}")
    return subject, "\n".join(lines)


DATE_SOURCE_LABEL = {
    "UNIPASS": "유니패스",
    "PDF": "성적서 PDF",
    "DECL": "수입신고서 수리일자",
    "IMPFOOD": "수입식품정보마루",
    "MANUAL": "담당자 입력",
}


def _dot(d: str) -> str:
    return (d or "").replace("-", ".")


def _stage_label(days: int) -> str:
    return f"{days // 30}개월" if days % 30 == 0 else f"{days}일"


def send(shipper_id: str | None, shipper_label: str, today: date | None = None) -> dict:
    """아직 안 보낸 단계만 모아 1통. 보낸 뒤 alerts_sent에 기록."""
    ok, why = gmail.configured()
    pending = [a for a in expiring(shipper_id, today=today) if not a.sent]
    if not pending:
        return {"sent": 0, "skipped": 0, "reason": "보낼 알림이 없습니다(이미 보낸 단계는 건너뜀)."}
    if not ok:
        return {"sent": 0, "skipped": len(pending), "reason": f"메일 계정을 설정하세요 ({why})"}
    subject, body = mail_text(pending, shipper_label)
    sent, err = gmail.send(subject, body)
    if not sent:
        return {"sent": 0, "skipped": len(pending), "reason": err}
    to = ", ".join(gmail.recipients())
    for a in pending:
        store.mark_alert_sent(a.sent_key, a.stage, to)
    return {"sent": len(pending), "skipped": 0, "reason": ""}
