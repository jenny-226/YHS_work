"use client";
// 탭 2. 서류 등록·만료 알림 › 만료 알림 = 해외제조업소 · 정밀검사 업데이트 (DESIGN 6-3, HS 요청 12/01).
// 드라이브 공유본 자동 가져오기 → 마감 구간 보드 → 알림 메일. 배치만 한다. 담당: YHS
import { useState } from "react";

import { DriveSync } from "@/components/registry/DriveSync";
import { ExpiryAlerts } from "@/components/registry/ExpiryAlerts";
import { ExpiryBoard } from "@/components/registry/ExpiryBoard";
import { RecordUpload } from "@/components/registry/RecordUpload";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader } from "@/components/ui/Card";
import { ShipperSelect } from "@/components/ui/ShipperSelect";
import { EmptyState, ErrorLine } from "@/components/ui/StateBox";
import { useShipper } from "@/lib/hooks/useShipper";
import { T } from "@/lib/text/common";
import { REGISTRY } from "@/lib/text/registry";

export default function AlertsPage() {
  const { shippers, shipperId, setShipperId, shipperName, error } = useShipper();
  const [reloadKey, setReloadKey] = useState(0);
  const [upload, setUpload] = useState(false);
  const changed = () => setReloadKey((k) => k + 1);

  return (
    <div>
      <PageHeader
        title={REGISTRY.board.title}
        sub={REGISTRY.board.sub}
        actions={
          <>
            <ShipperSelect shippers={shippers} value={shipperId} onChange={setShipperId} />
            <Button variant="primary" disabled={!shipperId} onClick={() => setUpload(true)}>
              {REGISTRY.board.upload}
            </Button>
          </>
        }
      />
      {error !== null && <ErrorLine error={error} />}
      {!shipperId ? (
        <Card>
          <EmptyState text={T.pickShipper} />
        </Card>
      ) : (
        <>
          <Card>
            <DriveSync shipperIds={[shipperId]} onDone={changed} />
            <ExpiryBoard shipperId={shipperId} shipperName={shipperName} reloadKey={reloadKey} />
          </Card>
          <Card>
            <ExpiryAlerts shipperId={shipperId} reloadKey={reloadKey} />
          </Card>
        </>
      )}
      {upload && (
        <RecordUpload shipperId={shipperId} shipperName={shipperName} onClose={() => setUpload(false)} onDone={changed} />
      )}
    </div>
  );
}
