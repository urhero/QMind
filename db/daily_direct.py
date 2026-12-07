from __future__ import annotations

"""일별 직접 적재: 세 지수 구성 라인과 전체 종목 S&P AFL 일별 팩터값을 kb_global 에 쌓는다 (2026-11-06, 전체 종목 2026-12-07).

원천 일별 표(ciqAfValueDailyNA / ciqAFValueDailyIntl)는 약 22영업일만 남기고 지운다 (2026-11-01 -> 11-06 에
NA 시작일이 09-30 -> 10-05 로 밀림). 지나간 날은 다시 받을 수 없어 매일 원천에 있는 날짜를 받아 쌓는다.
가격·거래량·총수익은 원천이 전 이력을 보관하므로 복사하지 않고 view(dbo.v_px_d) 로 읽는다.

흐름 (날짜 오름차순):
1. 원천 날짜 찾기: 최근 평일마다 (지역 universeId, 날짜) seek. 날짜 전체 집계는 표가 커서 수 분 걸린다.
2. 받을 날짜: 아직 없는 날짜 + 이미 받은 최근 REVISIT_DAYS 개 (원천 사후 수정 반영). 라인은 univ_line_d, 팩터는 지역별 afl_value_d 기준.
3. 지수별 라인 (univ_line_d): 그날 바스켓 -> select_lines (월간 direct-load 와 같은 규칙, 연속성 기준 = 직전 저장일)
   -> price_lines (같은 회사 같은 ISIN 에서 선택 라인 거래대금이 최다 라인의 5% 미만이면 가격은 최다 라인).
4. 팩터값 (afl_value_d): 전체 종목 x 전체 팩터(변형 포함), 값이 있는 행만. (지역, 날짜) 마다 원천과 바로 비교해
   새 행은 넣고, 바뀐 값은 고치고, 원천이 NULL 로 바꾼 행은 지운다 (덮거나 지우기 전 행은 afl_value_d_hist).
   원천 행이 저장 행의 90% 미만이면 그 (지역, 날짜) 는 건너뛴다 (원천이 지우는 중이거나 덜 들어옴).
기본은 쓰기 없이 건수만 보고하고, write=True 일 때만 쓴다. 실행 기록은 direct_load_d_log.
"""

import logging

import pandas as pd
import sqlalchemy as sql

import config
from db.factor_direct import (
    _active_on,
    _basket_engine,
    _dates,
    _read_table_history,
    _spg_engine,
    latest_basket,
    select_lines,
)

logger = logging.getLogger(__name__)

DAILY_UNIVERSES = {  # 이름: (MSCIDB 바스켓 코드, 라인 연속성 초깃값을 읽을 월간 표)
    "MXWO": ("990100", "clarifi_mxwo_afl"),
    "MXCN1A": ("133333", "clarifi_mxcn1a_afl"),
    "718708": ("718708", "clarifi_718708_afl"),
}
DAILY_SOURCES = (("ciqAFValueDailyIntl", (2111, 2112, 2114)), ("ciqAfValueDailyNA", (2109, 2110)))
PROBE_DAYS = 45  # 원천 날짜 탐색 창 (평일)
REVISIT_DAYS = 5
MIN_ROW_RATIO = 0.9
SWITCH_SHARE = 0.05
TRADED_DAYS = 30  # 거래대금 중앙값 창 (달력일)
BASKET_LOOKBACK_DAYS = 10


# ─────────────────────────────────────────────────────────────────────────────
# 순수 함수
# ─────────────────────────────────────────────────────────────────────────────
def weekdays_back(end: pd.Timestamp, n: int) -> list[pd.Timestamp]:
    """end 이하 평일 n 개 (오름차순)."""
    return list(pd.bdate_range(end=pd.Timestamp(end).normalize(), periods=n))


def dates_to_load(source_dates, stored: pd.Series, revisit: int) -> list[pd.Timestamp]:
    """원천에 있는 날짜 중 아직 없는 날짜 + 최근 revisit 개. 원천에서 사라진 날짜는 건드리지 않는다."""
    src = sorted(set(pd.to_datetime(pd.Index(source_dates))))
    recent = set(src[-revisit:]) if revisit else set()
    have = set(pd.to_datetime(stored.index))
    return [d for d in src if d not in have or d in recent]


def guard_ok(n_new: int, n_stored: int, ratio: float = MIN_ROW_RATIO) -> bool:
    """새로 만든 행이 저장된 행보다 크게 적으면 원천이 덜 들어왔거나 지우는 중이다."""
    return n_stored == 0 or n_new >= ratio * n_stored


def price_lines(lines: pd.DataFrame, isin_hist: pd.DataFrame, on_date: pd.Timestamp, traded: pd.Series) -> pd.Series:
    """선택 라인 -> 가격 라인 (gvkeyiid). lines = [gvkeyiid, isin(바스켓)], traded = 라인별 달러 거래대금 중앙값.

    후보는 같은 회사(gvkey)에 그날 같은 ISIN 이 붙은 라인뿐이다 (우선주 등 다른 증권은 제외).
    선택 라인 거래대금이 후보 최다의 SWITCH_SHARE 미만일 때만 바꾼다: 2026-11-01 MXWO 6라인(0.26%) 이
    독일·미국 장외 등 2차 상장이었다 (ACN 02W 등). 비슷한 이중 상장은 그대로 둔다 (날마다 바뀌지 않게).
    """
    cand = isin_hist.loc[_active_on(isin_hist, on_date), ["gvkey", "iid", "isin"]]
    cand = cand.assign(px=cand["gvkey"] + cand["iid"])[["gvkey", "isin", "px"]]
    m = lines[["gvkeyiid", "isin"]].assign(gvkey=lines["gvkeyiid"].str[:6]).merge(cand, on=["gvkey", "isin"], how="left")
    m["px"] = m["px"].fillna(m["gvkeyiid"])
    m["traded"] = m["px"].map(traded).fillna(0.0)
    best = m.sort_values("traded", ascending=False, kind="stable").drop_duplicates("gvkeyiid").set_index("gvkeyiid")
    own = best.index.to_series().map(traded).fillna(0.0)
    switch = (best["traded"] > 0) & (own < SWITCH_SHARE * best["traded"])
    out = best["px"].where(switch, best.index.to_series())
    return out.reindex(lines["gvkeyiid"]).rename("px_gvkeyiid")


# ─────────────────────────────────────────────────────────────────────────────
# DB
# ─────────────────────────────────────────────────────────────────────────────
def _source_dates(conn, candidates: list[pd.Timestamp]) -> dict[int, list[pd.Timestamp]]:
    """원천 지역(universeId)별 행이 있는 날짜. PK 가 (universeId, asOfDate, ...) 라 seek 한 번씩."""
    out = {}
    for source, universes in DAILY_SOURCES:
        q = sql.text(f"SELECT TOP 1 1 FROM xf_target.dbo.{source} WHERE universeId = :u AND asOfDate = :d")
        for u in universes:
            out[u] = [d for d in candidates if conn.execute(q, {"u": u, "d": d.date()}).first()]
    return out


def _read_basket_days(code: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """[start - 여유, end] 바스켓 전체 (날짜별 latest_basket 은 호출 쪽에서)."""
    engine = _basket_engine()
    with engine.connect() as conn:
        b = pd.read_sql_query(
            sql.text("EXEC dbo.spg_msci_wgt_Daily :start, :end, :code"),
            conn,
            params={"start": (start - pd.Timedelta(days=BASKET_LOOKBACK_DAYS)).strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d"), "code": code},
        )
    engine.dispose()
    return b


def _reference(conn) -> dict[str, pd.DataFrame]:
    """select_lines 재료 (실행마다 한 번)."""
    return {
        "isin_hist": _dates(pd.read_sql_query(sql.text("SELECT gvkey, iid, itemvalue isin, efffrom, effthru FROM xf_target.dbo.sec_idhist WHERE item = 'ISIN'"), conn), "efffrom", "effthru"),
        "primary": _dates(
            pd.read_sql_query(
                sql.text("SELECT gvkey, itemvalue iid, item, efffrom, effthru FROM xf_target.dbo.sec_idhist WHERE item IN ('PRIHISTROW', 'PRIHISTUSA', 'PRIHISTCAN') AND itemvalue IS NOT NULL"),
                conn,
            ),
            "efffrom",
            "effthru",
        ),
        "company": pd.read_sql_query(sql.text("SELECT gvkey, loc FROM xf_target.dbo.company"), conn),
        "security": pd.read_sql_query(sql.text("SELECT gvkey, iid, exchg, secstat FROM xf_target.dbo.security"), conn),
    }


def _traded_value(conn, gvkeys: list[str], end: pd.Timestamp) -> pd.Series:
    """라인별 최근 TRADED_DAYS 달러 거래대금 중앙값 (prccd x cshtrd x 환율), 여러 라인이 있는 회사만."""
    if not gvkeys:
        return pd.Series(dtype=float)
    conn.exec_driver_sql("DROP TABLE IF EXISTS #gv")
    conn.exec_driver_sql("CREATE TABLE #gv (gvkey varchar(6) COLLATE DATABASE_DEFAULT PRIMARY KEY)")
    conn.exec_driver_sql("INSERT INTO #gv VALUES (?)", [(g,) for g in gvkeys])
    df = pd.read_sql_query(
        sql.text(
            "SELECT v.gvkeyiid, v.px_close * v.volume * v.usd_per_local traded FROM #gv g "
            "JOIN dbo.v_px_d v ON v.gvkey = g.gvkey WHERE v.ddt > :a AND v.ddt <= :d"
        ),
        conn,
        params={"a": (end - pd.Timedelta(days=TRADED_DAYS)).date(), "d": end.date()},
    )
    return df.groupby("gvkeyiid")["traded"].median()


def _seen_lines(conn, universe: str, before: pd.Timestamp) -> pd.Series:
    """라인별 마지막 저장일 (before 이전). 없으면 빈 Series."""
    df = pd.read_sql_query(
        sql.text("SELECT gvkey + iid gvkeyiid, MAX(ddt) last_ddt FROM dbo.univ_line_d WHERE universe = :u AND ddt < :d GROUP BY gvkey, iid"),
        conn,
        params={"u": universe, "d": before.date()},
    )
    return pd.to_datetime(df.set_index("gvkeyiid")["last_ddt"])


def _log(conn, run_at, ddt, part, n_src, n_stored, n_ins, n_upd, status, note=None) -> None:
    """실행 기록. 쓰기 없는 실행(dry)은 남기지 않는다."""
    if status == "dry":
        return
    conn.execute(
        sql.text("INSERT INTO dbo.direct_load_d_log VALUES (:r, :d, :p, :s, :st, :i, :u, :status, :note)"),
        {"r": run_at, "d": ddt.date(), "p": part, "s": n_src, "st": n_stored, "i": n_ins, "u": n_upd, "status": status, "note": note},
    )


LINE_COLS = ["gvkey", "iid", "px_iid", "isin", "wgt"]


def same_lines(old: pd.DataFrame, new: pd.DataFrame) -> bool:
    """저장된 라인과 새 라인이 같은 구성인지 (순서 무관, 비중은 1e-12 반올림)."""
    def norm(df):
        out = df[LINE_COLS].sort_values(["gvkey", "iid"]).reset_index(drop=True)
        return out.assign(wgt=out["wgt"].astype(float).round(12), isin=out["isin"].fillna(""))
    return len(old) == len(new) and norm(old).equals(norm(new))


def _write_lines(conn, universe: str, ddt: pd.Timestamp, lines: pd.DataFrame, write: bool, run_at) -> dict:
    """(지수, 날짜) 라인을 통째로 바꾼다 (파생 행이라 교체). 새 라인이 저장분의 90% 미만이면 건너뛴다.
    같은 구성이면 쓰지 않고(updated_at = 처음 본 시각 유지), 다르면 덮기 전 구성을 univ_line_d_hist 에 남긴다 (PIT)."""
    p = {"u": universe, "d": ddt.date()}
    old = pd.read_sql_query(sql.text(f"SELECT {', '.join(LINE_COLS)} FROM dbo.univ_line_d WHERE universe = :u AND ddt = :d"), conn, params=p)
    new = pd.DataFrame(
        [(g[:6], g[6:], px[6:], isin, float(w)) for g, px, isin, w in lines[["gvkeyiid", "px_gvkeyiid", "isin", "wgt"]].itertuples(index=False, name=None)],
        columns=LINE_COLS,
    )
    ok = guard_ok(len(new), len(old))
    status = ("ok" if ok else "skip") if write else "dry"
    changed = not same_lines(old, new)
    n_ins = n_upd = 0
    if write and ok and changed:
        if len(old):
            conn.execute(
                sql.text(
                    "INSERT INTO dbo.univ_line_d_hist (universe, ddt, gvkey, iid, px_iid, isin, wgt, valid_from, replaced_at) "
                    "SELECT universe, ddt, gvkey, iid, px_iid, isin, wgt, updated_at, :r FROM dbo.univ_line_d WHERE universe = :u AND ddt = :d"
                ),
                {**p, "r": run_at},
            )
        conn.execute(sql.text("DELETE FROM dbo.univ_line_d WHERE universe = :u AND ddt = :d"), p)
        cursor = conn.connection.cursor()
        cursor.fast_executemany = True
        cursor.executemany(
            "INSERT INTO dbo.univ_line_d (universe, ddt, gvkey, iid, px_iid, isin, wgt, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(universe, ddt.date(), *r, run_at) for r in new.itertuples(index=False, name=None)],
        )
        cursor.close()
        n_ins, n_upd = len(new), len(old)
    switched = int((lines["px_gvkeyiid"] != lines["gvkeyiid"]).sum())
    _log(conn, run_at, ddt, f"lines:{universe}", len(new), len(old), n_ins, n_upd, status, f"px switched {switched}")
    return {"n": len(new), "stored": len(old), "status": status, "changed": changed}


# 원천 (지역, 날짜) 을 임시표 없이 바로 비교한다 (하루 2,000만 행 안팎).
KEYS = "t.factorId = m.factorId AND t.gvkey = m.gvkey AND t.iid = m.iid"


def _merge_values(conn, source: str, universe: int, ddt: pd.Timestamp, write: bool, run_at) -> dict:
    p = {"u": universe, "d": ddt.date(), "r": run_at}
    src = f"xf_target.dbo.{source} m"
    on_m, on_t = "m.universeId = :u AND m.asOfDate = :d", "t.universeId = :u AND t.asOfDate = :d"
    diff = f"FROM dbo.afl_value_d t JOIN {src} ON {KEYS} AND {on_m} WHERE {on_t} AND (m.factorValue IS NULL OR m.factorValue <> t.factorValue)"
    one = lambda q: conn.execute(sql.text(q), p).scalar()  # noqa: E731
    n_src = one(f"SELECT COUNT_BIG(*) FROM {src} WHERE {on_m} AND m.factorValue IS NOT NULL")
    n_stored = one(f"SELECT COUNT_BIG(*) FROM dbo.afl_value_d t WHERE {on_t}")
    ok = guard_ok(n_src, n_stored)
    status = ("ok" if ok else "skip") if write else "dry"
    n_ins = n_upd = 0
    if write and ok:
        n_null = 0
        if n_stored:
            n_upd = one(f"SELECT COUNT_BIG(*) {diff}")
            if n_upd:
                n_null = one(f"SELECT COUNT_BIG(*) {diff} AND m.factorValue IS NULL")
                conn.execute(sql.text(
                    "INSERT INTO dbo.afl_value_d_hist (asOfDate, universeId, factorId, gvkey, iid, factorValue, valid_from, replaced_at) "
                    f"SELECT t.asOfDate, t.universeId, t.factorId, t.gvkey, t.iid, t.factorValue, t.updated_at, :r {diff}"), p)
                conn.execute(sql.text(f"UPDATE t SET factorValue = m.factorValue, updated_at = :r {diff} AND m.factorValue IS NOT NULL"), p)
                conn.execute(sql.text(f"DELETE t {diff} AND m.factorValue IS NULL"), p)
        conn.execute(sql.text(
            "INSERT INTO dbo.afl_value_d (asOfDate, universeId, factorId, gvkey, iid, factorValue, updated_at) "
            f"SELECT :d, :u, m.factorId, m.gvkey, m.iid, m.factorValue, :r FROM {src} WHERE {on_m} AND m.factorValue IS NOT NULL "
            f"AND NOT EXISTS (SELECT 1 FROM dbo.afl_value_d t WHERE {on_t} AND {KEYS})"), p)
        n_ins = one(f"SELECT COUNT_BIG(*) FROM dbo.afl_value_d t WHERE {on_t}") - (n_stored - n_null)
    _log(conn, run_at, ddt, f"afl:{universe}", n_src, n_stored, n_ins, n_upd, status)
    return {"src": n_src, "stored": n_stored, "ins": n_ins, "upd": n_upd, "status": status}


def _load_values(conn, found: dict[int, list[pd.Timestamp]], write: bool, run_at) -> list[dict]:
    """지역(universeId)마다 원천에 있는 날짜 중 아직 없는 날짜 + 최근 REVISIT_DAYS 개를 afl_value_d 에 반영."""
    q = sql.text("SELECT TOP 1 1 FROM dbo.afl_value_d WHERE universeId = :u AND asOfDate = :d")
    out = []
    for source, universes in DAILY_SOURCES:
        for u in universes:
            stored = pd.Series(1, index=pd.DatetimeIndex([d for d in found[u] if conn.execute(q, {"u": u, "d": d.date()}).first()]), dtype=int)
            for d in dates_to_load(found[u], stored, REVISIT_DAYS):
                r = _merge_values(conn, source, u, d, write, run_at)
                conn.commit()
                out.append({"ddt": d, "part": f"afl:{u}", **r})
                logger.info("%s afl %d: src %d stored %d ins %d upd %d %s", d.date(), u, r["src"], r["stored"], r["ins"], r["upd"], r["status"])
    return out


def _build_lines(universe: str, ddt: pd.Timestamp, basket: pd.DataFrame, ref: dict, seen: pd.Series, traded: pd.Series) -> tuple[pd.DataFrame, list]:
    """그날 바스켓 -> 라인 [gvkeyiid, px_gvkeyiid, isin, wgt] + 못 붙인 ISIN."""
    b = latest_basket(basket, ddt)
    selected = select_lines(b["isin"], ddt, ref["isin_hist"], ref["primary"], ref["company"], ref["security"], seen)
    lines = b.merge(selected, on="isin").groupby("gvkeyiid", as_index=False).agg(isin=("isin", "first"), wgt=("wgt", "sum"))
    lines["px_gvkeyiid"] = price_lines(lines, ref["isin_hist"], ddt, traded).values
    unmapped = b.loc[~b["isin"].isin(selected["isin"]), "isin"].tolist()
    if b["ddt"].iloc[0] != ddt:
        logger.info("%s %s: basket from %s", universe, ddt.date(), b["ddt"].iloc[0].date())
    return lines, unmapped


def run_direct_load_daily(write: bool = False, end: str | None = None) -> dict:
    """원천에 남아 있는 날짜를 받아 쌓는다. 기본은 쓰기 없이 건수만."""
    end_ts = pd.Timestamp(end).normalize() if end else pd.Timestamp.today().normalize()
    run_at = pd.Timestamp.now().floor("s").to_pydatetime()
    engine = _spg_engine(config.DIRECT_LOAD["target_db"])
    summary = []
    with engine.connect() as conn:
        found = _source_dates(conn, weekdays_back(end_ts, PROBE_DAYS))
        all_src = sorted({d for ds in found.values() for d in ds})
        if not all_src:
            raise RuntimeError(f"no source dates in the last {PROBE_DAYS} weekdays up to {end_ts.date()}")
        line_dates = pd.read_sql_query(sql.text("SELECT DISTINCT ddt FROM dbo.univ_line_d WHERE ddt >= :a"), conn, params={"a": all_src[0].date()})
        todo = dates_to_load(all_src, pd.Series(1, index=pd.to_datetime(line_dates["ddt"]), dtype=int), REVISIT_DAYS)
        logger.info("source dates %s ~ %s (%d), lines to load %d: %s", all_src[0].date(), all_src[-1].date(), len(all_src), len(todo), [str(d.date()) for d in todo])
        if not todo:
            summary = _load_values(conn, found, write, run_at)
            engine.dispose()
            return {"todo": [], "summary": summary}
        ref = _reference(conn)
        baskets = {u: _read_basket_days(code, todo[0], todo[-1]) for u, (code, _) in DAILY_UNIVERSES.items()}
        # 거래대금은 바스켓 ISIN 에 라인이 둘 이상인 회사만 (전 세계 다중 상장 회사를 다 읽지 않게)
        active = ref["isin_hist"].loc[_active_on(ref["isin_hist"], todo[-1])]
        active = active[active["isin"].isin(set().union(*(set(b["isin"]) for b in baskets.values())))]
        multi = active.groupby(["gvkey", "isin"])["iid"].transform("size") > 1
        traded = _traded_value(conn, sorted(active.loc[multi, "gvkey"].unique()), todo[-1])
        seen = {}
        for u, (_, table) in DAILY_UNIVERSES.items():
            seen[u] = _seen_lines(conn, u, todo[0])
            if seen[u].empty:
                seen[u], _ = _read_table_history(table, todo[0])  # 첫 실행: 월간 표의 라인 이력으로 연속성 시작
        conn.commit()

        for d in todo:
            for u in DAILY_UNIVERSES:
                lines, unmapped = _build_lines(u, d, baskets[u], ref, seen[u], traded)
                r = _write_lines(conn, u, d, lines, write, run_at)
                conn.commit()
                seen[u] = pd.concat([seen[u].drop(lines["gvkeyiid"], errors="ignore"), pd.Series(d, index=lines["gvkeyiid"])])
                summary.append({"ddt": d, "part": f"lines:{u}", "n": r["n"], "stored": r["stored"], "status": r["status"], "changed": r["changed"], "unmapped": len(unmapped)})
        summary += _load_values(conn, found, write, run_at)
    engine.dispose()
    if not write:
        logger.info("dry run: nothing written (use --write)")
    return {"todo": todo, "summary": summary}
