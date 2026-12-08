"""S&P 500 구성종목 전체 시총 가중 vs 지수 (SPX 가격 / SPXT 총수익) 월별 비교.

구성 = 월말 T 편입 종목. ~2020-04 kb_global.dbo.idxcst_his_clarifi (ClariFI 복원본, research/clarifi_sp_baskets.py),
       2020-05~ kb_global.dbo.idx_member_bbg 월말 스냅샷 (research/bbg_sp500_members.py, 매핑 안 된 임시 라인은 시총 없음).
속성·가격 = xf_target (Compustat), 모두 T 시점 값:
  name     company.conm (현재 회사명만 있음)
  ticker   sec_idhist TIC 이력
  isin     sec_idhist ISIN 이력 + 2013 이전은 CUSIP 으로 계산 (db/factor_direct.backfill_isin_history)
  gics     co_hgic 이력 gsubind. GICS 는 1999 년 도입이라 1999-06-30 이전은 비움
  price    prccm (그 당시 현지 종가), adj_price = prccm / ajexm (이후 분할 반영)
  shares   sec_mshare.cshom. 1998 이전 등 없으면 co_ifndq.cshoq(백만주, 회사 단위) 최근 분기값을 분할 조정
  mcap     price x shares (전체 발행주식, 유동주식 아님 - S&P 는 2005 년부터 유동시총)
  ret_1m   T-1 -> T 총수익 (sec_mthtrt.trt1m)
  fwd_*    T -> T+1 가격/총수익. 다음 월말 값이 없으면 (월중 상장폐지·인수) 일별 마지막 거래가까지, 이후 0%
비교: 시총 가중 fwd 수익 vs SPX/SPXT 월말(월 마지막 거래일) 수익률. 지수 값 = bbg 엑셀 (경로 INDEX_XLSX).

사용:  python research/sp500_cap_vs_index.py [시작월말 끝월말]   (기본 1988-12-31 2026-10-31, 수익률은 다음 달)
출력:  TEMP/sp500_cap_vs_index/  sp500_members_{기간}.csv (종목 x 월), sp500_cap_vs_index_{기간}.xlsx (요약·월별·연도별)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import sqlalchemy as sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from db.factor_direct import _dates, _spg_engine, backfill_isin_history  # noqa: E402

INDEX_XLSX = ROOT / "data" / "sp_index" / "spx_spxt_levels.xlsx"  # bbg SPX/SPXT 일별 지수값 엑셀 사본 (git 무시)
OUT_DIR = ROOT / "TEMP" / "sp500_cap_vs_index"
GVKEYX = "000003"
CLARIFI_END = pd.Timestamp("2020-04-30")  # 이 월말까지 ClariFI, 다음 월말부터 bbg
LINES = (f"(SELECT gvkey, iid FROM kb_global.dbo.idxcst_his_clarifi WHERE gvkeyx = '{GVKEYX}' "
         f"UNION SELECT gvkey, iid FROM kb_global.dbo.idx_member_bbg WHERE gvkeyx = '{GVKEYX}' AND gvkey IS NOT NULL)")


def load_source(start, end):
    """원천 일괄 조회 (구성 종목 라인만)."""
    q = lambda s, **p: pd.read_sql_query(sql.text(s), conn, params=p)  # noqa: E731
    lo, hi = start - pd.offsets.MonthEnd(1), end + pd.offsets.MonthEnd(1)
    with _spg_engine("xf_target").connect() as conn:
        src = {
            "mem": q(f"SELECT gvkey, iid, [from], thru FROM kb_global.dbo.idxcst_his_clarifi WHERE gvkeyx = '{GVKEYX}'"),
            "bbg": q(f"SELECT asof, ISNULL(gvkey, bbg_ticker) gvkey, ISNULL(iid, '') iid FROM kb_global.dbo.idx_member_bbg "
                     f"WHERE gvkeyx = '{GVKEYX}' AND month_end = 1"),
            "mth": q(
                f"SELECT p.gvkey, p.iid, p.datadate, p.prccm, p.curcdm, m.ajexm, s.cshom, t.trt1m, t.trfm "
                f"FROM sec_mthprc p JOIN {LINES} l ON l.gvkey = p.gvkey AND l.iid = p.iid "
                "LEFT JOIN sec_mth m ON m.gvkey = p.gvkey AND m.iid = p.iid AND m.datadate = p.datadate "
                "LEFT JOIN sec_mshare s ON s.gvkey = p.gvkey AND s.iid = p.iid AND s.datadate = p.datadate "
                "LEFT JOIN sec_mthtrt t ON t.gvkey = p.gvkey AND t.iid = p.iid AND t.datadate = p.datadate "
                "WHERE p.datadate BETWEEN :lo AND :hi", lo=lo, hi=hi),
            "shq": q(
                "SELECT f.gvkey, f.datadate, f.cshoq FROM co_ifndq f "
                f"WHERE f.gvkey IN (SELECT gvkey FROM {LINES} l) AND f.datadate BETWEEN :lo AND :hi AND f.cshoq IS NOT NULL "
                "AND f.indfmt = 'INDL' AND f.datafmt = 'STD' AND f.consol = 'C' AND f.popsrc = 'D'",
                lo=lo - pd.DateOffset(months=12), hi=hi),
            "hist": q(f"SELECT h.gvkey, h.iid, h.item, h.itemvalue, h.efffrom, h.effthru FROM sec_idhist h JOIN {LINES} l "
                      "ON l.gvkey = h.gvkey AND l.iid = h.iid WHERE h.item IN ('TIC', 'ISIN', 'CUSIP')"),
            "gics": q(f"SELECT gvkey, indfrom, indthru, gsubind FROM co_hgic WHERE gvkey IN (SELECT gvkey FROM {LINES} l)"),
            "name": q(f"SELECT gvkey, conm FROM company WHERE gvkey IN (SELECT gvkey FROM {LINES} l)"),
        }
        src["daily"] = q(
            f"SELECT d.gvkey, d.iid, d.datadate, d.prccd, d.ajexdi FROM sec_dprc d JOIN {LINES} l "
            "ON l.gvkey = d.gvkey AND l.iid = d.iid WHERE d.datadate BETWEEN :lo AND :hi AND d.prccd IS NOT NULL",
            lo=lo, hi=hi)
        src["dtrt"] = q(f"SELECT t.gvkey, t.iid, t.datadate, t.thrudate, t.trfd FROM sec_dtrt t JOIN {LINES} l "
                        "ON l.gvkey = t.gvkey AND l.iid = t.iid WHERE t.datadate <= :hi AND (t.thrudate IS NULL OR t.thrudate >= :lo)",
                        lo=lo, hi=hi)
    for k, cols in {"mem": ["from", "thru"], "bbg": ["asof"], "mth": ["datadate"], "shq": ["datadate"], "hist": ["efffrom", "effthru"],
                    "gics": ["indfrom", "indthru"], "daily": ["datadate"], "dtrt": ["datadate", "thrudate"]}.items():
        src[k] = _dates(src[k], *cols)
    return src


def pit(left, hist, on, start, end, value):
    """left(날짜 열 date) 에 이력 hist[start, end] 구간의 value 를 붙인다 (end NaT = 열림, 여러 개면 최신 시작)."""
    m = left[on + ["date"]].drop_duplicates().merge(hist[on + [start, end, value]], on=on)
    m = m[(m[start] <= m["date"]) & (m[end].isna() | (m[end] >= m["date"]))]
    m = m.sort_values(start).drop_duplicates(on + ["date"], keep="last")
    return left.merge(m[on + ["date", value]], on=on + ["date"], how="left")


def trf_at(lines_dates, dtrt):
    """(gvkey, iid, date) 별 일별 총수익 누적계수 trfd (구간 [datadate, thrudate])."""
    d = dtrt.rename(columns={"datadate": "efffrom", "thrudate": "effthru"})
    return pit(lines_dates, d, ["gvkey", "iid"], "efffrom", "effthru", "trfd")["trfd"].to_numpy()


def build_panel(src, month_ends):
    mem, mth = src["mem"], src["mth"]
    frames = []
    for d in month_ends:
        if d <= CLARIFI_END:
            m = mem[(mem["from"] <= d) & (mem["thru"].isna() | (mem["thru"] >= d))]
        else:
            m = src["bbg"][src["bbg"]["asof"] == d]
            assert len(m), f"bbg 월말 스냅샷 없음 {d:%Y-%m-%d}"
        frames.append(m[["gvkey", "iid"]].assign(date=d))
    p = pd.concat(frames, ignore_index=True)
    cur = mth.rename(columns={"datadate": "date"})
    p = p.merge(cur, on=["gvkey", "iid", "date"], how="left")
    nxt = cur[["gvkey", "iid", "date", "prccm", "ajexm", "trt1m"]].rename(
        columns={"prccm": "prccm_n", "ajexm": "ajexm_n", "trt1m": "trt1m_n"})
    p["date_n"] = p["date"] + pd.offsets.MonthEnd(1)
    p = p.merge(nxt.rename(columns={"date": "date_n"}), on=["gvkey", "iid", "date_n"], how="left")

    # 속성
    h = src["hist"]
    for item, col in [("TIC", "ticker"), ("CUSIP", "cusip")]:
        p = pit(p, h[h["item"] == item].rename(columns={"itemvalue": col}), ["gvkey", "iid"], "efffrom", "effthru", col)
    isin = h[h["item"] == "ISIN"].rename(columns={"itemvalue": "isin"})[["gvkey", "iid", "isin", "efffrom", "effthru"]]
    cusip = h[h["item"] == "CUSIP"].rename(columns={"itemvalue": "cusip"})[["gvkey", "iid", "cusip", "efffrom", "effthru"]]
    isin = pd.concat([isin, backfill_isin_history(isin, cusip)], ignore_index=True)
    p = pit(p, isin, ["gvkey", "iid"], "efffrom", "effthru", "isin")
    p = pit(p, src["gics"], ["gvkey"], "indfrom", "indthru", "gsubind").rename(columns={"gsubind": "gics"})
    p = p.merge(src["name"].rename(columns={"conm": "name"}), on="gvkey", how="left")

    # 주식수: cshom, 없으면 최근 분기 cshoq(백만주) x ajex(분기말)/ajex(T)
    shq = src["shq"].sort_values("datadate")
    q = pd.merge_asof(p[["gvkey", "date"]].reset_index().sort_values("date"), shq.rename(columns={"datadate": "qdate"}),
                      left_on="date", right_on="qdate", by="gvkey", direction="backward",
                      tolerance=pd.Timedelta(days=200)).set_index("index").sort_index()
    p["qdate"], p["cshoq"] = q["qdate"], q["cshoq"]
    aj_q = p[["gvkey", "iid", "qdate"]].merge(cur[["gvkey", "iid", "date", "ajexm"]].rename(columns={"date": "qdate", "ajexm": "ajexm_q"}),
                                              on=["gvkey", "iid", "qdate"], how="left")["ajexm_q"].to_numpy()
    p["shares_src"] = np.where(p["cshom"].notna(), "cshom", np.where(p["cshoq"].notna(), "cshoq", None))
    p["shares"] = p["cshom"].astype(float).fillna(p["cshoq"] * 1e6 * aj_q / p["ajexm"])
    p["mcap"] = p["prccm"] * p["shares"]
    p["adj_price"] = p["prccm"] / p["ajexm"]
    p["ret_1m"] = p["trt1m"] / 100

    # 다음 달 수익률
    p["fwd_price"] = (p["prccm_n"] / p["ajexm_n"]) / p["adj_price"] - 1
    p["fwd_total"] = p["trt1m_n"] / 100
    p["fwd_src"] = np.where(p["prccm_n"].notna(), "month", None)
    miss = p["prccm_n"].isna()
    if miss.any():  # 월중 상장폐지: (T, T+1] 마지막 거래일까지
        dl = src["daily"]
        k = p.loc[miss, ["gvkey", "iid", "date", "date_n"]].reset_index().merge(dl, on=["gvkey", "iid"])
        k = k[(k["datadate"] > k["date"]) & (k["datadate"] <= k["date_n"])].sort_values("datadate").drop_duplicates("index", keep="last")
        k = k.set_index("index")
        last_adj = k["prccd"] / k["ajexdi"]
        base = p.loc[k.index]
        tr_last = trf_at(k[["gvkey", "iid"]].assign(date=k["datadate"]).reset_index(drop=True), src["dtrt"])
        tr_base = trf_at(base[["gvkey", "iid", "date"]].reset_index(drop=True), src["dtrt"])
        p.loc[k.index, "fwd_price"] = last_adj / base["adj_price"] - 1
        p.loc[k.index, "fwd_total"] = (1 + p.loc[k.index, "fwd_price"]) * np.where(np.isnan(tr_last / tr_base), 1, tr_last / tr_base) - 1
        p.loc[k.index, "fwd_src"] = "delist:" + k["datadate"].dt.strftime("%Y-%m-%d")
    return p


def index_returns(month_ends):
    x = pd.read_excel(INDEX_XLSX, header=None, skiprows=7)
    out = {}
    for name, (dc, vc) in {"SPX": (0, 1), "SPXT": (8, 9)}.items():
        s = x[[dc, vc]].dropna()
        s = pd.Series(s[vc].astype(float).to_numpy(), index=pd.to_datetime(s[dc])).sort_index()
        me = s.groupby(s.index.to_period("M")).last()
        me.index = me.index.to_timestamp("M")
        out[name] = me
    lv = pd.DataFrame(out).reindex(list(month_ends) + [month_ends[-1] + pd.offsets.MonthEnd(1)])
    return lv.pct_change().shift(-1).loc[month_ends]  # T -> T+1


def compare(p, month_ends):
    g = p[p["mcap"].notna()].copy()
    g["w"] = g["mcap"] / g.groupby("date")["mcap"].transform("sum")
    ok = g["fwd_total"].notna() & g["fwd_price"].notna()
    r = pd.DataFrame({
        "n": p.groupby("date").size(),
        "n_no_mcap": p[p["mcap"].isna()].groupby("date").size(),
        "n_delist": g[g["fwd_src"].astype(str).str.startswith("delist")].groupby("date").size(),
        "w_delist": g[g["fwd_src"].astype(str).str.startswith("delist")].groupby("date")["w"].sum(),
        "w_no_ret": g[~ok].groupby("date")["w"].sum(),
        "w_shares_cshoq": g[g["shares_src"] == "cshoq"].groupby("date")["w"].sum(),
    }).reindex(month_ends).fillna(0)
    gg = g[ok].copy()
    gg["w"] = gg["mcap"] / gg.groupby("date")["mcap"].transform("sum")  # 수익률 없는 종목은 제외 후 재정규화
    r["cap_price"] = (gg["w"] * gg["fwd_price"]).groupby(gg["date"]).sum()
    r["cap_total"] = (gg["w"] * gg["fwd_total"]).groupby(gg["date"]).sum()
    r = r.join(index_returns(month_ends))
    r["diff_price"] = r["cap_price"] - r["SPX"]
    r["diff_total"] = r["cap_total"] - r["SPXT"]
    r.index = r.index + pd.offsets.MonthEnd(1)  # 행 = 수익률이 난 달
    r.index.name = "ret_month"
    return r


def summary(r):
    """지수값이 있는 달만 (SPXT 는 엑셀에 1989-09-11 부터)."""
    rows = {}
    for k, a, b in [("price", "cap_price", "SPX"), ("total", "cap_total", "SPXT")]:
        x = r[[a, b]].dropna()
        d = x[a] - x[b]
        rows[k] = {
            "first_month": f"{x.index.min():%Y-%m}",
            "months": len(x),
            "cap_ann": (1 + x[a]).prod() ** (12 / len(x)) - 1,
            "index_ann": (1 + x[b]).prod() ** (12 / len(x)) - 1,
            "mean_diff_bp": d.mean() * 1e4,
            "te_ann": d.std() * np.sqrt(12),
            "corr": x[a].corr(x[b]),
            "abs_diff_gt_10bp": int((d.abs() > 0.001).sum()),
            "max_abs_diff_bp": d.abs().max() * 1e4,
        }
    return pd.DataFrame(rows)


def yearly(r):
    """연도별 누적 (지수값이 있는 달만)."""
    out = {}
    for a, b in [("cap_price", "SPX"), ("cap_total", "SPXT")]:
        x = r[[a, b]].dropna()
        y = x.groupby(x.index.year).apply(lambda v: (1 + v).prod() - 1)
        y["months_" + b], y["diff_" + b] = x.groupby(x.index.year).size(), y[a] - y[b]
        out[b] = y
    return pd.concat(out.values(), axis=1)


def main(start="1988-12-31", end="2026-10-31"):
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    month_ends = list(pd.date_range(start, end, freq="ME"))
    src = load_source(start, end)
    p = build_panel(src, month_ends)
    r = compare(p, month_ends)
    s = summary(r)
    yr = yearly(r)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tag = f"{start:%Y%m}_{end:%Y%m}"
    cols = ["date", "gvkey", "iid", "name", "ticker", "isin", "gics", "curcdm", "prccm", "ajexm", "adj_price",
            "shares", "shares_src", "mcap", "ret_1m", "fwd_price", "fwd_total", "fwd_src"]
    p[cols].sort_values(["date", "mcap"], ascending=[True, False]).to_csv(OUT_DIR / f"sp500_members_{tag}.csv", index=False)
    with pd.ExcelWriter(OUT_DIR / f"sp500_cap_vs_index_{tag}.xlsx") as xw:
        s.to_excel(xw, sheet_name="summary")
        r.to_excel(xw, sheet_name="monthly")
        yr.to_excel(xw, sheet_name="yearly")
    pd.set_option("display.width", 200)
    print(s.round(4).to_string())
    print(r[["n", "n_delist", "w_delist", "w_no_ret", "w_shares_cshoq"]].describe().loc[["mean", "max"]].round(4).to_string())
    print(yr.round(4).to_string())
    print("written", OUT_DIR)
    return p, r


if __name__ == "__main__":
    main(*sys.argv[1:3])
