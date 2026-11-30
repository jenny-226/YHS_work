"use client";
// 탭 2. 서류 등록·만료 알림 › 해외제조업소 코드 (DESIGN 6-2, A2-5). 배치만 한다. 담당: YHS
import { useEffect, useState } from "react";

import { DriveSync } from "@/components/registry/DriveSync";
import { FactoryCodeTable } from "@/components/registry/FactoryCodeTable";
import { Card, PageHeader } from "@/components/ui/Card";
import { shippers as getShippers } from "@/lib/api/core";
import { REGISTRY } from "@/lib/text/registry";

export default function FactoriesPage() {
  const [reloadKey, setReloadKey] = useState(0);
  const [shipperIds, setShipperIds] = useState<string[]>([]);
  // 해외제조업소 코드는 화주 구분이 없어 모든 화주의 드라이브 등록 서류를 가져온다
  useEffect(() => {
    getShippers()
      .then((list) => setShipperIds(list.map((s) => s.shipper_id)))
      .catch(() => setShipperIds([]));
  }, []);
  return (
    <div>
      <PageHeader title={REGISTRY.factories.title} sub={REGISTRY.factoriesSub} />
      <Card>
        <DriveSync shipperIds={shipperIds} onDone={() => setReloadKey((k) => k + 1)} />
        <FactoryCodeTable reloadKey={reloadKey} onChanged={() => setReloadKey((k) => k + 1)} />
      </Card>
    </div>
  );
}
