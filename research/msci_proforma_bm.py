"""MSCI 정기변경 후 BM (pro forma) 조회 + 검증.

옛 Axioma VBA(Get_BM_PORT) 와 같은 방식: SECURITY_REPORT 의 *_next_day 컬럼을 pro_forma_* 로 바꿔 구성·비중을 만든다.
pro_forma_* 는 정기변경 발표 ~ 반영 전까지만 채워지고 평소엔 NULL (2026-11: 11/12~11/27).

검증 (MSCI 는 pro forma 기준 지수 종목수·시총을 공표하지 않으므로 아래 셋으로 대신한다):
  [1] 규칙 재현: 같은 산식에 next_day 컬럼을 넣은 결과 = msci_idx_wgt basis 'N' (검증 통과분) 종목수·비중
  [2] 종목수: 기대 = N 구성 - RIF 편출 + RIF 편입 vs pro forma 구성 (DAILY_FILE_RIF, 반영일 = 기준일 뒤 첫 QIR ex_date,
      그날의 모든 이벤트 - 정기변경에 맞춘 IPO 편입은 QIR 이 아니라 IPO 로 온다. 2026-11 ANTHROPIC A).
      분할 임시 라인 '(DETACHED)' 은 pro forma 에서 미리 빠져 '빠짐' 으로 나올 수 있다 (2026-11 SKF B, 12/02 삭제 예정)
  [3] 값: pro forma 구성 종목의 FIF·주식수·IIF = RIF new_* (어긋나면 대개 기준일 뒤에 나온 CORRECTION -> 다음 날 재실행)
  RIF 는 최근분만 남는 표라 과거 날짜로 돌리면 [2][3] 은 건너뛴다.

사용:  python research/msci_proforma_bm.py [YYYYMMDD]   (기본 = pro forma 가 채워진 최신일)
출력:  research/output/msci_proforma/msci_proforma_{지수}_{기준일}.csv  (status keep/add/drop, 현재·변경후 비중)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyodbc
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
ENV = dotenv_values(ROOT / ".env")
SERVER, DB = ENV.get("SERVER_NAME_MSCIDB", ""), "MSCIDB"
OUT = ROOT / "research" / "output" / "msci_proforma"

# 기준별 컬럼: N = 다음날(검증용), PF = 정기변경 후
COLS = {
    "N": dict(sh="eod_number_of_shares_next_day", fif="foreign_inc_factor_next_day",
              iif="std_IIF_next_day", flag="family_std_flag_next_day"),
    "PF": dict(sh="pro_forma_eod_number_of_shares", fif="pro_forma_FIF",
               iif="pro_forma_std_IIF", flag="pro_forma_family_std_flag"),
}
# 지수 범위 (db/sql/msci_idx_wgt.sql 규칙과 같음). 718708 은 Stock Connect(CNH) 라인만, std_IIF 미적용
INDEX = {
    "990100": dict(cond="s.ISO_country_symbol_next_day IN (SELECT ISO_country_symbol FROM COUNTRIES_WEIGHT "
                        "WHERE msci_index_code='990100' AND calc_date=@d)", iif=True),
    "718708": dict(cond="s.ISO_country_symbol_next_day='CN' AND s.price_ISO_ccy_symbol_next_day='CNH'", iif=False),
}
# ponytail: World 국가목록은 기준일 현재 목록 - 정기변경에 국가 편입/제외가 있으면 틀린다 (RIF new_country 로 보완하면 됨)

SQL = """
DECLARE @d varchar(8) = ?;
WITH fx AS (SELECT ISO_currency_symbol, MIN(spot_fx_eod00d) fx FROM DAILY_TRACKER_XRATES WHERE calc_date=@d GROUP BY ISO_currency_symbol),
s AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY msci_security_code ORDER BY umarket) rn FROM SECURITY_REPORT WHERE calc_date=@d)
SELECT s.msci_security_code code, s.security_name name, s.isin,
       REPLACE(REPLACE(REPLACE(REPLACE(s.bb_ticker,' CG ',' CH '),' CS ',' CH '),' C1 ',' CH '),' C2 ',' CH ') bb_ticker,
       s.ISO_country_symbol_next_day cty, s.{fif} fif, s.{sh} nos, s.{iif} iif,
       s.price, s.price_ISO_currency_symbol ccy, fx.fx,
       s.price * s.{sh} / CASE WHEN s.price_ISO_currency_symbol='USD' THEN 1.0 ELSE fx.fx END * s.{fif} * {iif_term} cap
FROM s LEFT JOIN fx ON fx.ISO_currency_symbol = s.price_ISO_currency_symbol
WHERE s.rn=1 AND s.{flag}='1' AND {cond}"""


def connect():
    drv = ENV.get("ODBC_NAME") or "ODBC Driver 17 for SQL Server"
    return pyodbc.connect(f"DRIVER={{{drv}}};SERVER={SERVER};DATABASE={DB};UID={ENV['USER_NAME']};PWD={ENV['USER_PWD']}",
                          autocommit=True, timeout=300)


def q(c, sql, *p):
    cur = c.cursor()
    cur.execute(sql, *p)
    while cur.description is None:   # DECLARE 문 결과 건너뛰기
        cur.nextset()
    return pd.DataFrame([tuple(r) for r in cur.fetchall()], columns=[d[0] for d in cur.description])


def build(c, d, idx, basis):
    k, r = COLS[basis], INDEX[idx]
    df = q(c, SQL.format(**k, cond=r["cond"], iif_term=f"ISNULL(s.{k['iif']},1)" if r["iif"] else "1.0"), d)
    if df.cap.isna().any():
        raise SystemExit(f"{idx} {basis}: 시총 계산 불가 {df.cap.isna().sum()}종목 (환율 결측?)")
    df["wgt"] = df.cap / df.cap.sum()
    return df


def check_rif(c, d, n, pf):
    """[2] 종목수, [3] 값 대조. 반환: 문제 건수 (RIF 없으면 None)"""
    ex = q(c, "SELECT MIN(ex_date) ex FROM DAILY_FILE_RIF WHERE event_type='QIR' AND ex_date > ?", d).ex[0]
    if ex is None:
        print("  [2][3] RIF 에 기준일 이후 QIR 이벤트 없음 -> 건너뜀")
        return None
    rif = q(c, """SELECT REPLACE(msci_sec_code,'.','') code, MAX(status) status, MAX(current_std_flag) cf, MAX(new_std_flag) nf,
                         MAX(new_fif) fif, MAX(new_eod_nos) nos, MAX(new_std_IIF) iif
                  FROM DAILY_FILE_RIF WHERE ex_date=? GROUP BY REPLACE(msci_sec_code,'.','')""", ex)
    rif = rif.set_index("code")
    drops = set(rif.index[rif.nf == 0]) & set(n.code)
    adds = set(rif.index[rif.nf == 1]) - set(n.code)
    # 편입 후보는 지수 범위(국가·라인)를 모르므로 pro forma 쪽에 나타난 것만 인정, 범위 밖 편입은 셀 수 없다
    adds_in = adds & set(pf.code)
    expect = (set(n.code) - drops) | adds_in
    miss, extra = expect - set(pf.code), set(pf.code) - expect
    names = dict(zip(pd.concat([n, pf]).code, pd.concat([n, pf]).name))
    print(f"  [2] 종목수: N {len(n)} - RIF 편출 {len(drops)} + RIF 편입 {len(adds_in)} = {len(expect)}  vs pro forma {len(pf)}"
          f"  (빠짐 {len(miss)}, RIF 근거 없는 편입 {len(extra)})  [ex_date {ex}]")
    for code in sorted(miss | extra):
        print(f"      {'빠짐' if code in miss else '근거없음'} {code} {names.get(code, '')}")
    m = pf.set_index("code").join(rif[["status", "fif", "nos", "iif"]], rsuffix="_rif", how="inner")
    bad = pd.Series(False, index=m.index)
    for col in ["fif", "nos"] + (["iif"] if "iif_rif" in m and m.iif.notna().any() else []):
        bad |= ~np.isclose(m[col].astype(float), m[f"{col}_rif"].astype(float), rtol=1e-9, equal_nan=True)
    print(f"  [3] 값 대조: RIF 이벤트 있는 구성종목 {len(m)} 중 불일치 {bad.sum()}")
    if bad.any():
        print(m.loc[bad, ["name", "status", "fif", "fif_rif", "nos", "nos_rif"]].to_string())
        print("      -> CORRECTION 이면 기준일 뒤 정정분. 다음 영업일 데이터로 다시 돌릴 것")
    return len(miss) + len(extra) + int(bad.sum())


def main(d=None):
    c = connect()
    if d is None:
        d = q(c, "SELECT MAX(calc_date) d FROM SECURITY_REPORT WHERE pro_forma_family_std_flag IS NOT NULL").d[0]
    print(f"기준일 {d} (pro forma = 이 날 공표된 정기변경 후 구성)")
    OUT.mkdir(parents=True, exist_ok=True)
    for idx in INDEX:
        n, pf = build(c, d, idx, "N"), build(c, d, idx, "PF")
        print(f"[{idx}] 현재(N) {len(n)}종목 -> 변경 후 {len(pf)}종목")
        if pf.empty:
            print("  pro forma 없음 (정기변경 기간 아님)")
            continue
        ref = q(c, "SELECT msci_security_code code, wgt FROM msci_idx_wgt WHERE msci_index_code=? AND freq='D' AND basis='N' AND calc_date=?", idx, d)
        r = n.merge(ref, on="code", how="outer", suffixes=("", "_db"))
        dw = (r.wgt.fillna(0) - r.wgt_db.fillna(0)).abs().max()
        ok1 = len(ref) == len(n) and dw < 1e-9
        print(f"  [1] 규칙 재현: msci_idx_wgt N {len(ref)}종목, 최대 비중차 {dw:.1e} -> {'통과' if ok1 else '실패'}")
        check_rif(c, d, n, pf)

        m = n[["code", "name", "bb_ticker", "wgt"]].merge(pf[["code", "name", "bb_ticker", "isin", "wgt"]], on="code",
                                                          how="outer", suffixes=("_now", "_pf"))
        m["status"] = np.where(m.wgt_now.isna(), "add", np.where(m.wgt_pf.isna(), "drop", "keep"))
        m["name"] = m.name_pf.fillna(m.name_now)
        m["bb_ticker"] = m.bb_ticker_pf.fillna(m.bb_ticker_now)
        m[["wgt_now", "wgt_pf"]] = m[["wgt_now", "wgt_pf"]].fillna(0)
        m["dw"] = m.wgt_pf - m.wgt_now
        m = m[["status", "bb_ticker", "name", "code", "isin", "wgt_now", "wgt_pf", "dw"]].sort_values("dw", key=abs, ascending=False)
        path = OUT / f"msci_proforma_{idx}_{d}.csv"
        m.to_csv(path, index=False, encoding="utf-8-sig")
        k = m.status.value_counts()
        print(f"  편입 {k.get('add', 0)} ({m.wgt_pf[m.status == 'add'].sum():.3%}), 편출 {k.get('drop', 0)} "
              f"({m.wgt_now[m.status == 'drop'].sum():.3%}), 편도 회전 {m.dw.abs().sum() / 2:.3%} -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
