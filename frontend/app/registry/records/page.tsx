"use client";
// 탭 2. 서류 등록·만료 알림 › 정밀검사 실적 (HS 요청 12/02: 만료 알림 메뉴를 대신함). 배치만 한다. 담당: YHS
// 만료 구간 3개(1개월 이하 · 3개월 전 · 유효)로 실적 조회 → 만료 3개월·1개월 전 알림 메일(실적·업소코드 공용).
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

export default function RecordsPage() {
  const { shippers, shipperId, setShipperId, shipperName, error } = useShipper();
  const [reloadKey, setReloadKey] = useState(0);
  const [upload, setUpload] = useState(false);
  const changed = () => setReloadKey((k) => k + 1);

  return (
    <div>
      <PageHeader
        title={REGISTRY.board.recordsPageTitle}
        sub={REGISTRY.board.recordsPageSub}
        actions={
          <>
            <ShipperSelect shippers={shippers} value={shipperId} onChange={setShipperId} />
            <Button variant="primary" disabled={!shipperId} onClick={() => setUpload(true)}>
              {REGISTRY.upload}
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
          <Card title={REGISTRY.board.recordBoardTitle}>
            <DriveSync shipperIds={[shipperId]} onDone={changed} />
            <ExpiryBoard shipperId={shipperId} shipperName={shipperName} reloadKey={reloadKey} kinds={["record"]} />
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
