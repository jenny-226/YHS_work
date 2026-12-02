"use client";
// 탭 2. 서류 등록·만료 알림 › 해외제조업소 코드 (DESIGN 6-2, A2-5). 배치만 한다. 담당: YHS
// 위: 만료 구간 3개(1개월 이하 · 3개월 전 · 유효)로 조회 / 아래: 업소코드 표(등록(갱신)일 수정) — HS 요청 12/02
import { useEffect, useState } from "react";

import { DriveSync } from "@/components/registry/DriveSync";
import { ExpiryBoard } from "@/components/registry/ExpiryBoard";
import { FactoryCodeTable } from "@/components/registry/FactoryCodeTable";
import { Card, PageHeader } from "@/components/ui/Card";
import { ShipperSelect } from "@/components/ui/ShipperSelect";
import { ErrorLine } from "@/components/ui/StateBox";
import { shippers as getShippers } from "@/lib/api/core";
import { useShipper } from "@/lib/hooks/useShipper";
import { REGISTRY } from "@/lib/text/registry";

export default function FactoriesPage() {
  const { shippers, shipperId, setShipperId, shipperName, error } = useShipper();
  const [reloadKey, setReloadKey] = useState(0);
  const [shipperIds, setShipperIds] = useState<string[]>([]);
  const changed = () => setReloadKey((k) => k + 1);
  // 해외제조업소 코드는 화주 구분이 없어 모든 화주의 드라이브 등록 서류를 가져온다
  useEffect(() => {
    getShippers()
      .then((list) => setShipperIds(list.map((s) => s.shipper_id)))
      .catch(() => setShipperIds([]));
  }, []);
  return (
    <div>
      <PageHeader
        title={REGISTRY.factories.title}
        sub={REGISTRY.factoriesSub}
        actions={<ShipperSelect shippers={shippers} value={shipperId} onChange={setShipperId} />}
      />
      {error !== null && <ErrorLine error={error} />}
      {shipperId && (
        <Card title={REGISTRY.board.factoryBoardTitle}>
          <ExpiryBoard shipperId={shipperId} shipperName={shipperName} reloadKey={reloadKey} kinds={["factory"]} />
        </Card>
      )}
      <Card>
        <DriveSync shipperIds={shipperIds} onDone={changed} />
        <FactoryCodeTable reloadKey={reloadKey} onChanged={changed} />
      </Card>
    </div>
  );
}
