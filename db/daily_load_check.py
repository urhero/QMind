"""일별 적재(작업 스케줄러 QMind Daily Load, 12:10) 점검. Claude 앱 예약 작업 daily-load-check(12:40)이 돌려 문제면 메일을 보낸다.

출력: 문제 없으면 'OK ...' 한 줄, 있으면 'PROBLEM' + 항목 줄 (종료코드 1).
점검: 오늘 실행 기록·종료코드(로그 파일), 마지막 실행의 skip·수정(PIT), afl_value_d 지역별 최신 날짜 지연.
사용: python -X utf8 -m db.daily_load_check
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

LOG = Path(__file__).resolve().parents[1] / "data" / "daily_load" / "daily_load.log"
MAX_LAG_WEEKDAYS = 4  # 북미 D 는 D+2 01시, 해외 D 는 D+1 에 들어온다. 주말·휴일 여유 포함


def log_problems(text: str, today: pd.Timestamp) -> list[str]:
    """로그 파일의 마지막 실행 블록 (===== 날짜 시각 ... exit N) 점검."""
    runs = text.split("===== ")[1:]
    if not runs:
        return ["로그에 실행 기록 없음"]
    last = runs[-1]
    if not last.startswith(today.strftime("%Y-%m-%d")):
        return [f"오늘 실행 기록 없음 (마지막 실행 {last[:16].strip()}) - 로그오프 또는 작업 중단 확인"]
    exits = [ln.split()[1] for ln in last.splitlines() if ln.startswith("exit ")]
    if not exits:
        return ["오늘 실행이 끝나지 않음 (exit 줄 없음)"]
    return [] if exits[-1] == "0" else [f"오늘 실행 비정상 종료 (exit {exits[-1]})"]


def lag_problems(latest: dict, today: pd.Timestamp) -> list[str]:
    """원천별 저장된 최신 asOfDate 가 MAX_LAG_WEEKDAYS 평일보다 오래됐으면 문제."""
    out = []
    for src, d in latest.items():
        lag = int(np.busday_count(pd.Timestamp(d).date(), today.date())) if d is not None else None
        if lag is None or lag > MAX_LAG_WEEKDAYS:
            out.append(f"{src} 최신 날짜 {d} (평일 {lag}일 지연, 기준 {MAX_LAG_WEEKDAYS}일)")
    return out


def main() -> int:
    today = pd.Timestamp.today().normalize()
    problems = log_problems(LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else "", today)

    from db.daily_read import _engine  # DB 는 실행할 때만

    engine = _engine()
    with engine.connect() as conn:
        last = pd.read_sql_query(
            "SELECT run_at, ddt, part, status, n_upd FROM dbo.direct_load_d_log WHERE run_at = (SELECT MAX(run_at) FROM dbo.direct_load_d_log)", conn
        )
        latest = {
            region: conn.exec_driver_sql(f"SELECT MAX(asOfDate) FROM dbo.afl_value_d WHERE universeId IN ({u})").scalar()
            for region, u in [("북미(2109,2110)", "2109, 2110"), ("해외(2111,2112)", "2111, 2112")]
        }
    engine.dispose()

    run_at = last["run_at"].max() if len(last) else None
    skips = last[last["status"] == "skip"]
    problems += [f"skip: {r.ddt} {r.part} (원천 행이 저장 행의 90% 미만)" for r in skips.itertuples()]
    upd = last[last["n_upd"] > 0]
    problems += [f"원천 값 수정 {r.n_upd}행: {r.ddt} {r.part} - 옛 값은 *_hist 표에 보존" for r in upd.itertuples()]
    problems += lag_problems(latest, today)

    summary = f"마지막 DB 기록 {run_at}, 최신 날짜 " + ", ".join(f"{k} {v}" for k, v in latest.items())
    if problems:
        print("PROBLEM")
        print("\n".join(f"- {p}" for p in problems))
        print(summary)
        return 1
    print(f"OK {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
