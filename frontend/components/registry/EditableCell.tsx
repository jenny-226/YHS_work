"use client";
// 표 셀 직접 수정 (HS 요청 12/01): 칸을 누르면 입력 → Enter 저장 · Esc 취소. 비어 있는 필수 칸은 '보완 필요'. 담당: YHS
// 저장은 부모가 준 onSave(백엔드 PATCH)로만 한다. 이 부품은 그리기와 입력만.
import { type ReactNode, useState } from "react";

import { colors, font, space } from "@/components/ui/tokens";
import { errorText } from "@/components/ui/StateBox";
import { REGISTRY } from "@/lib/text/registry";

const E = REGISTRY.cell;

export function EditableCell({
  value,
  display,
  required = false,
  placeholder,
  width = 140,
  onSave,
}: {
  value: string; // 입력 칸에 넣을 글자(목록은 쉼표로 이은 것)
  display?: ReactNode; // 평소 보이는 모양(없으면 value)
  required?: boolean; // 비어 있으면 '보완 필요'
  placeholder?: string;
  width?: number;
  onSave: (text: string) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(value);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const start = () => {
    setText(value);
    setErr("");
    setEditing(true);
  };
  const save = async () => {
    if (text.trim() === value.trim()) {
      setEditing(false);
      return;
    }
    setBusy(true);
    try {
      await onSave(text.trim());
      setEditing(false);
      setErr("");
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  if (editing) {
    return (
      <span style={{ display: "inline-flex", flexDirection: "column", gap: 2 }}>
        <input
          autoFocus
          value={text}
          disabled={busy}
          placeholder={placeholder}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void save();
            if (e.key === "Escape") setEditing(false);
          }}
          onBlur={() => void save()}
          style={{ width, padding: 2, fontSize: font.sm, border: `1px solid ${colors.primary}`, borderRadius: 4 }}
        />
        {err && <span style={{ color: colors.mismatch, fontSize: font.sm }}>{err}</span>}
      </span>
    );
  }

  const blank = !value.trim();
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", gap: 2 }}>
      <button
        type="button"
        onClick={start}
        title={E.hint}
        style={{
          all: "unset",
          cursor: "text",
          padding: `1px ${space.xs}px`,
          borderRadius: 4,
          border: `1px dashed ${blank && required ? colors.needInputText : "transparent"}`,
          background: blank && required ? colors.needInput : "transparent",
          color: blank ? (required ? colors.needInputText : colors.muted) : undefined,
          fontSize: blank ? font.sm : undefined,
          minWidth: 40,
        }}
      >
        {blank ? (required ? `⚠ ${E.needFix}` : E.empty) : (display ?? value)}
      </button>
      {err && <span style={{ color: colors.mismatch, fontSize: font.sm }}>{err}</span>}
    </span>
  );
}
