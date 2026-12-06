"use client";
// 탭 2는 한 화면이다(HS 요청 12/03). 옛 주소로 들어오면 /registry/#record 로 보낸다. 담당: YHS
import { useEffect } from "react";

export default function RedirectRecords() {
  useEffect(() => {
    window.location.replace("/registry/#record");
  }, []);
  return null;
}
