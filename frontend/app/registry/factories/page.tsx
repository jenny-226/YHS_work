"use client";
// 탭 2는 한 화면이다(HS 요청 12/03). 옛 주소로 들어오면 /registry/#factory 로 보낸다. 담당: YHS
import { useEffect } from "react";

export default function RedirectFactories() {
  useEffect(() => {
    window.location.replace("/registry/#factory");
  }, []);
  return null;
}
