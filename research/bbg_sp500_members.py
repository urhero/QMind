"""bbg SPX 구성종목 스냅샷 -> kb_global.dbo.idx_member_bbg (2020-04 이후, ClariFI 복원본 다음 구간).

조회: SPX Index / INDX_MWEIGHT / END_DATE_OVERRIDE=YYYYMMDD (= 엑셀 BDS). 비중 열은 권한이 없어 0 이라 종목만 쓴다.
날짜: 월말 + HINT_DATES (웹에서 모은 변경일·정기 리밸런싱일, 검증 안 된 후보) + 오늘.
      이웃한 두 조회일의 구성이 다르면 사이를 이분 탐색해 바뀐 날을 하루 단위로 찾는다 (후보 목록이 빠뜨린 변경 보완).
식별자: '<티커> Equity' 의 ID_ISIN/ID_CUSIP/NAME -> xf_target.sec_idhist 로 gvkey+iid (ISIN 우선, 그 날 유효 > 미국 라인).
저장: 월말 스냅샷 + 구성이 바뀐 날의 스냅샷 (month_end 열로 구분). 조회 결과는 data/sp_index/bbg_members/ 에 캐시.
검증: 2020-04-30 bbg 505종목 = ClariFI 복원본 505종목 (2026-12-08 확인).

사용:  python research/bbg_sp500_members.py [--write]   (테이블 정의 db/sql/idx_member_bbg.sql)
"""
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from db.factor_direct import _dates, _spg_engine  # noqa: E402

CACHE = ROOT / "data" / "sp_index" / "bbg_members"
TABLE = "idx_member_bbg"
GVKEYX, BBG_INDEX = "000003", "SPX Index"
START, END = dt.date(2020, 4, 30), dt.date(2026, 12, 8)
# 효력일(개장 전) 후보. 출처: 사용자 제공 웹 정리 (S&P DJI 보도자료·위키 등 교차 주장, 미검증) - 결과에서 대조한다
HINT_DATES = """
2020-05-12 2020-05-22 2020-06-22 2020-09-21 2020-10-07 2020-10-09 2020-10-12 2020-12-21
2021-01-07 2021-01-21 2021-02-12 2021-03-22 2021-04-20 2021-05-14 2021-06-04 2021-06-21 2021-07-21 2021-08-30
2021-09-20 2021-12-14 2021-12-20
2022-01-20 2022-02-02 2022-02-03 2022-02-15 2022-03-02 2022-03-21 2022-04-04 2022-04-11 2022-06-08 2022-06-21
2022-09-19 2022-10-03 2022-10-12 2022-11-01 2022-12-15 2022-12-19
2023-01-04 2023-01-05 2023-03-15 2023-03-20 2023-05-04 2023-06-20 2023-08-25 2023-09-18 2023-10-02 2023-10-03
2023-10-18 2023-12-18
2024-03-18 2024-04-02 2024-04-03 2024-05-08 2024-06-24 2024-09-23 2024-09-30 2024-10-01 2024-11-26 2024-12-23
2025-03-24 2025-05-19 2025-06-23 2025-07-09 2025-07-18 2025-07-23 2025-08-28 2025-09-22 2025-10-30 2025-10-31
2025-11-03 2025-11-04 2025-11-28 2025-12-11 2025-12-22
2026-02-09 2026-03-23 2026-04-09 2026-05-07 2026-06-01 2026-06-02 2026-06-22 2026-06-29 2026-06-30 2026-08-05
2026-08-18 2026-09-21 2026-10-01 2026-10-06 2026-11-04 2026-12-02 2026-12-04
"""


class Bbg:
    """bbg DAPI 세션 하나로 여러 요청."""

    def __init__(self):
        import blpapi
        self.b = blpapi
        self.s = blpapi.Session()
        assert self.s.start() and self.s.openService("//blp/refdata"), "bbg 세션 실패"
        self.svc = self.s.getService("//blp/refdata")

    def ref(self, secs, fields, overrides=()):
        r = self.svc.createRequest("ReferenceDataRequest")
        for x in secs:
            r.append("securities", x)
        for f in fields:
            r.append("fields", f)
        for k, v in overrides:
            o = r.getElement("overrides").appendElement()
            o.setElement("fieldId", k)
            o.setElement("value", v)
        self.s.sendRequest(r)
        out = []
        while True:
            ev = self.s.nextEvent(30000)
            for m in ev:
                if m.hasElement("securityData"):
                    out += list(m.getElement("securityData").values())
            if ev.eventType() == self.b.Event.RESPONSE:
                return out

    def members(self, d):
        f = CACHE / f"{d:%Y%m%d}.csv"
        if f.exists():
            return frozenset(pd.read_csv(f)["bbg"])
        out = self.ref([BBG_INDEX], ["INDX_MWEIGHT"], [("END_DATE_OVERRIDE", f"{d:%Y%m%d}")])
        t = sorted(r.getElementAsString(0) for sd in out for r in sd.getElement("fieldData").getElement("INDX_MWEIGHT").values())
        assert 490 <= len(t) <= 510, (d, len(t))
        CACHE.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"bbg": t}).to_csv(f, index=False)
        return frozenset(t)

    def ids(self, tickers):
        rows = []
        for i in range(0, len(tickers), 400):
            for sd in self.ref([t + " Equity" for t in tickers[i:i + 400]], ["ID_ISIN", "ID_CUSIP", "NAME"]):
                fd = sd.getElement("fieldData")
                g = lambda f: fd.getElementAsString(f) if fd.hasElement(f) else None  # noqa: E731
                rows.append((sd.getElementAsString("security")[:-7], g("ID_ISIN"), g("ID_CUSIP"), g("NAME")))
        return pd.DataFrame(rows, columns=["bbg", "isin", "cusip", "name"])


def snapshots(bbg):
    """조회일 -> 구성. 이웃 조회일 사이에 구성이 바뀌면 이분 탐색으로 바뀐 날까지 좁힌다."""
    month_ends = [d.date() for d in pd.date_range(START, END, freq="ME")]
    hints = [dt.date.fromisoformat(x) for x in HINT_DATES.split()]
    days = sorted({*month_ends, *[h for h in hints if START <= h <= END], END})
    snap = {d: bbg.members(d) for d in days}

    def split(a, b):
        gap = [d.date() for d in pd.bdate_range(a + dt.timedelta(days=1), b - dt.timedelta(days=1))]
        if not gap or snap[a] == snap[b]:
            return
        m = gap[len(gap) // 2]
        snap[m] = bbg.members(m)
        split(a, m)
        split(m, b)

    for a, b in zip(days, days[1:]):
        split(a, b)
    return snap, set(month_ends), hints


def map_ids(ids, snap):
    """(조회일, bbg 티커) -> gvkey, iid. 날짜별로 미국 라인 > 그날 유효 > ISIN 순.
    미국 라인 우선: bbg ISIN 은 현재 값이라 GE 역분할(2021-08)처럼 ISIN 이 바뀐 직전엔 해외 라인만 유효할 수 있다.
    날짜별: Corteva·Equity Residential 처럼 Compustat gvkey 가 중간에 바뀐 종목은 시점마다 라인이 다르다."""
    with _spg_engine("xf_target").connect() as c:
        h = _dates(pd.read_sql("SELECT gvkey, iid, item, itemvalue code, efffrom, effthru FROM sec_idhist "
                               "WHERE item IN ('CUSIP', 'ISIN')", c), "efffrom", "effthru")
    c = pd.concat([ids.merge(h[h["item"] == "ISIN"], left_on="isin", right_on="code").assign(pri=2),
                   ids.merge(h[h["item"] == "CUSIP"], left_on="cusip", right_on="code").assign(pri=1)])
    c["us"] = c["iid"].str.isdigit()
    sd = pd.DataFrame([(d, t) for d, ts in snap.items() for t in ts], columns=["asof", "bbg"])
    x = sd.merge(c, on="bbg")
    ts = pd.to_datetime(x["asof"])
    x["valid"] = (x["efffrom"] <= ts) & (x["effthru"].isna() | (x["effthru"] >= ts))
    x = x.sort_values(["us", "valid", "pri"]).drop_duplicates(["asof", "bbg"], keep="last")
    return sd.merge(x[["asof", "bbg", "gvkey", "iid"]], on=["asof", "bbg"], how="left")


def security_keys(m):
    """같은 bbg 티커 또는 같은 라인으로 이어진 것을 한 종목으로 (거래소 이전 티커 변경, gvkey 변경 흡수) -> 티커 별 대표 키.
    단 같은 날 함께 편입된 티커끼리는 묶지 않는다 (2026-10 Corteva 분사 VYLR 가 옛 Corteva 라인을 물려받은 경우)."""
    parent, dates = {}, m.groupby("bbg")["asof"].agg(set).to_dict()

    def find(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    span = {}  # 대표 키 -> 편입일 집합
    for t, g, i in m[["bbg", "gvkey", "iid"]].drop_duplicates().itertuples(index=False):
        a = find(t)
        span.setdefault(a, set(dates[t]))
        if not isinstance(g, str):
            continue
        b = find("L" + g + i)
        span.setdefault(b, set())
        if a != b and not (span[a] & span[b]):
            parent[b] = a
            span[a] |= span.pop(b)
    return pd.Series({t: find(t) for t in m["bbg"].unique()})


DDL = (ROOT / "db" / "sql" / "idx_member_bbg.sql").read_text(encoding="utf-8")


def main(write):
    bbg = Bbg()
    snap, month_ends, hints = snapshots(bbg)
    days = sorted(snap)
    ids = bbg.ids(sorted(set().union(*snap.values())))
    m = map_ids(ids, snap)
    # 변경은 종목(gvkey+iid) 기준. 거래소 이전·티커 변경(APA UN -> APA UW)은 bbg 티커만 바뀌므로 제외.
    # 매핑 안 되는 임시 라인(분할 when-issued, placeholder)은 티커를 그대로 키로 쓴다
    key = security_keys(m)
    ks = {d: frozenset(key[list(snap[d])]) for d in days}
    changes = [(b, sorted(ks[b] - ks[a]), sorted(ks[a] - ks[b])) for a, b in zip(days, days[1:]) if ks[a] != ks[b]]
    ticker_only = [b for a, b in zip(days, days[1:]) if snap[a] != snap[b] and ks[a] == ks[b]]
    keep = sorted(month_ends | {b for b, _, _ in changes})
    rows = pd.concat([pd.DataFrame({"asof": d, "bbg": sorted(snap[d])}) for d in keep])
    rows = rows.merge(m, on=["asof", "bbg"], how="left").merge(ids[["bbg", "isin"]], on="bbg", how="left")
    rows["month_end"] = rows["asof"].isin(month_ends).astype(int)
    print(f"queried {len(snap)} dates, kept {len(keep)} (month-ends {len(month_ends)}, change days {len(changes)}, "
          f"ticker-only days {len(ticker_only)}), rows {len(rows)}, unmapped rows {rows['gvkey'].isna().sum()}")
    print(rows[rows["gvkey"].isna()].groupby("bbg")["asof"].agg(["min", "max", "count"]).join(ids.set_index("bbg")["name"]).to_string())

    # 후보 날짜 대조 (효력일 = bbg 에서 구성이 처음 바뀐 날)
    found = {b for b, _, _ in changes}
    hint_in = {h for h in hints if START < h <= END}
    name = ids.set_index("bbg")["name"]
    k2t = pd.Series(key.index, index=key.values)
    k2t = k2t[~k2t.index.duplicated(keep="last")]
    print("\n== change days (by security) ==")
    for b, add, drop in changes:
        tag = "hint" if b in hint_in else "NOT IN HINTS"
        print(f"{b} [{tag}] +{len(add)} -{len(drop)}  +{', '.join(k2t[add])}  -{', '.join(k2t[drop])}")
    print("\n== hint dates with no bbg change ==")
    print(" ".join(str(h) for h in sorted(hint_in - found)) or "none")
    # 편입 종목은 그날, 편출 종목은 전날 기준 라인·티커
    prev = dict(zip(days[1:], days))
    line = m.assign(line=m["gvkey"] + m["iid"], key=m["bbg"].map(key))
    rec = []
    for b, add, drop in changes:
        for op, d, ks_ in (("+", b, add), ("-", prev[b], drop)):
            x = line[(line["asof"] == d) & line["key"].isin(ks_)]
            rec += [(b, op, r.bbg, r.line, name.get(r.bbg)) for r in x.itertuples()]
    chg = pd.DataFrame(rec, columns=["date", "op", "bbg", "gvkeyiid", "name"])
    out = ROOT / "TEMP" / "sp500_cap_vs_index"
    out.mkdir(parents=True, exist_ok=True)
    chg.to_csv(out / "bbg_sp500_changes_2020_2026.csv", index=False)

    if write:
        eng = _spg_engine("kb_global")
        with eng.begin() as c:
            c.exec_driver_sql(DDL)
            c.exec_driver_sql(f"DELETE FROM dbo.{TABLE}")
        rows.assign(gvkeyx=GVKEYX).rename(columns={"bbg": "bbg_ticker"})[
            ["gvkeyx", "asof", "bbg_ticker", "gvkey", "iid", "isin", "month_end"]
        ].to_sql(TABLE, eng, schema="dbo", if_exists="append", index=False, chunksize=1000)
        with eng.connect() as c:
            print("written", c.exec_driver_sql(f"SELECT COUNT(*) FROM dbo.{TABLE}").scalar())
    return rows, changes


if __name__ == "__main__":
    main("--write" in sys.argv)
