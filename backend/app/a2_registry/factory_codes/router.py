"""해외제조업소 코드 등록 만료 API (A2-5). a2_registry 영역 라우터에 포함된다. 담당: YHS

GET   /registry/factories?within_days=   목록(식약처는 하루 캐시만 본다). 프로그램 시작 후 첫 조회 때 뒤에서 확인 1번
PATCH /registry/factories/{code}         담당자 입력(등록일·만료일)
POST  /registry/factories/refresh        [새로고침]: 식약처 다시 조회 → 만료 알림
"""

import threading

from fastapi import APIRouter

from app.a2_registry.alerts import service as alerts
from app.a2_registry.factory_codes import service
from app.a2_registry.factory_codes.models import FactoryCode, FactoryPatch
from app.core.config import get_settings

router = APIRouter()
_started = threading.Event()


def _startup_check() -> None:
    try:
        alerts.check_factories()
    except Exception:  # noqa: BLE001 - 시작 확인이 실패해도 화면은 계속(오류는 새로고침 때 보인다)
        pass


def start_check_once() -> None:
    """프로그램 시작 후 1번만 뒤에서 확인한다(main.py 시작 단계에 넣는 것은 KHS 변경 요청)."""
    if not _started.is_set() and get_settings().mfds_overseas_maker_api_key:
        _started.set()
        threading.Thread(target=_startup_check, daemon=True).start()


@router.get("/factories")
def list_factories(within_days: int | None = None) -> list[FactoryCode]:
    start_check_once()
    return service.list_factories(within_days)


@router.post("/factories/refresh")
def refresh() -> dict:
    out = alerts.check_factories(force=True)
    out["items"] = [f.model_dump() for f in service.list_factories()]
    return out


@router.patch("/factories/{code}")
def patch_factory(code: str, body: FactoryPatch) -> FactoryCode:
    return service.update_manual(code, body.model_dump(include=body.model_fields_set))
