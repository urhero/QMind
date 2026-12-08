# -*- coding: utf-8 -*-
"""718708 유니버스 전략 테스트 + 파라미터 재검증 러너 (2026-11-02).

rebal_variant_runner 의 OOS 루프를 그대로 쓴다 (엔진 함수 호출, 기준 변형은 엔진 산출물과 일치).
운용 mp 와 같은 규칙 매달 학습(R=1)이 판정 기준이고, R=6 은 공식 백테스트 방식 참고용.

사용: BENCHMARK=718708 python research/universe_718708_sweep.py <plan> [key=val ...]
  validate : 러너 R=6 기준 변형 vs 엔진 main.py backtest 산출물
  r1 / r6  : 규칙 매달 / 6개월 학습 기준 변형 (MXCN1A 도 같은 플랜으로 돌려 비교)
  freq     : 규칙 주기 3 / 12개월 기준 변형
  phase6   : 규칙 6개월 학습의 나머지 5개 위상 (위상 0 = r6)
  t2       : R=1 에서 Tier 2/3 파라미터 1개씩 변경
  t1       : [R=6] key=val 을 config 에 덮어쓴 기준 변형 (라벨링·IS 창 축, Tier 1 재계산이라 R=6 으로 먼저 선별)
             fix=timing 은 유니버스 교체 달 수익 보정 (fix_universe_timing)
  verify   : R=1 채택 후보 조합과 그 주변 (후보 확정 후 CANDIDATES 채움)
  report   : OUT 의 sls_* 전부를 평가 표로 (evaluate.csv)
출력: output/{BM}/experiments/universe_718708_20261102/
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "research")]

import numpy as np
import pandas as pd

import config
import rebal_variant_runner as rvr
from service.pipeline import factor_analysis

GROSS = 0.25                     # 운용 MXCN1A 와 같은 gross 로 환산
EVAL_FROM = {"2018-05": "2018-05-01", "2019-12": "2019-12-01", "2023": "2023-01-01"}

rvr.OUT = rvr.OUTPUT_DIR / "experiments" / "universe_718708_20261102"
rvr.REF = rvr.OUTPUT_DIR         # 엔진 산출물 = 표준 위치 기준일 폴더 (validate 의 ref)
rvr.GROSS_NORM = GROSS
V = rvr.Variant


def t2_variants() -> list:
    """현 스택(MXCN1A)에서 1개씩 변경. 스타일 캡은 규제 상한 25% 를 넘기지 않는다."""
    out = [V("base")]
    out += [V(f"shrink{s:g}", {"erc_shrinkage": s}) for s in (0.0, 0.2, 0.35, 0.7, 0.85, 1.0)]
    out += [V(f"scale{s:g}", {"ts_mom_scale": s}) for s in (0.2, 0.35, 0.7, 1.0)]
    out += [V(f"tsm{w}", {"ts_mom_window": w}) for w in (1, 2, 4, 6)]
    out += [V(f"hyst{h:g}", hyst=h) for h in (0.0, 0.25, 0.75, 1.0)]
    out += [V(f"nodedup_top{n}", {"use_cluster_dedup": False, "top_factor_count": n}) for n in (30, 40, 50, 60, 70)]
    out += [V(f"clusters{n}", {"n_clusters": n}) for n in (12, 24, 30)]
    out += [V(f"keep{k}", {"per_cluster_keep": k}) for k in (2, 4, 5)]
    out += [V(f"topn{n}", {"cluster_method": "topn", "top_factor_count": n}) for n in (40, 50, 60)]
    out += [V(f"stylecap{c:g}", {"style_cap": c}) for c in (0.15, 0.20)]
    out += [V(f"seccap{c:g}", {"sector_short_cap": c}) for c in (0.10, 0.15, 0.20)]
    out += [V("step0.5", {"deploy_step": 0.5})]
    out += [V("erw", {"optimization_mode": "equal_risk_weight"}), V("ew", {"optimization_mode": "equal_weight"})]
    return out


# verify 플랜 (이름, pp_over, hyst): t2 에서 양 반쪽이 함께 개선된 섹터 숏캡 0.2 조합 + 클러스터 18 주변 고원 확인
CANDIDATES: list = [
    ("c_sec20_s20", {"sector_short_cap": 0.20, "erc_shrinkage": 0.2}, None),
    ("c_sec20_tsm4", {"sector_short_cap": 0.20, "ts_mom_window": 4}, None),
    ("c_sec20_s20_tsm4", {"sector_short_cap": 0.20, "erc_shrinkage": 0.2, "ts_mom_window": 4}, None),
    *[(f"clusters{n}", {"n_clusters": n}, None) for n in (15, 16, 17, 19, 20, 21)],
]


def verify_variants() -> list:
    return [V("base")] + [V(n, pp, hyst=h) for n, pp, h in CANDIDATES]


rvr.PLANS.update({
    "validate": [dict(name="r6", R=6, max_months=14, ref="2026-09-30", variants=lambda: [V("base")])],
    "fastcheck": [dict(name="fastcheck", R=1, max_months=30, variants=lambda: [V("base")])],
    "r1": [dict(name="r1", R=1, variants=lambda: [V("base")])],
    "live": [dict(name="liveA", R=1, variants=lambda: [V("base")])],
    "r6": [dict(name="r6", R=6, variants=lambda: [V("base")])],
    "freq": [dict(name=f"r{r}", R=r, variants=lambda: [V("base")]) for r in (3, 12)],
    "phase6": [dict(name=f"r6p{p}", R=6, phase=p, variants=lambda: [V("base")]) for p in range(1, 6)],
    # 위상을 프로세스별로 나눠 병렬 실행할 때
    **{f"p{p}": [dict(name=f"r6p{p}", R=6, phase=p, variants=lambda: [V("base")])] for p in range(1, 6)},
    "t2": [dict(name="r1", R=1, variants=t2_variants)],
    "verify": [dict(name="r1", R=1, variants=verify_variants)],
})


def fix_universe_timing() -> None:
    """유니버스 교체 달 수익 처리를 실제 보유에 맞춘다 (research 전용, service 무변경).

    파이프라인은 (gvkeyiid, ddt) 행이 있어야 월 t 수익이 들어가는데 구성은 월말 N 기준이라,
    t 말에 빠지는 종목은 t-1 말 북에 있어도 월 t 수익이 빠지고(상대수익 -2.3%), 재편입 종목은
    오래된 lag 로 편입 직전 달 수익이 들어간다(+2.5%).
    - 빠지는 달: 부모 유니버스 MXCN1A 의 같은 달 행으로 복원 (없는 종목은 그대로 누락)
    - 재편입 달: M_RETURN 을 비워 제외. 다음 달 lag 는 그 전 행 값이라 재편입 직후 1개월은 신호가 낡는다
    """
    orig = rvr.ModelPortfolioPipeline._load_data
    parent = rvr.DATA_DIR / "MXCN1A"

    def patched(self, *args, **kwargs):
        raw, mret, start, end = orig(self, *args, **kwargs)
        mem = mret.assign(x=True).pivot(index="ddt", columns="gvkeyiid", values="x").notna().sort_index()
        prev = mem.shift(1, fill_value=False)
        dropped = (prev & ~mem).stack().loc[lambda s: s].index.to_frame(index=False)
        ever = mem.cumsum().shift(1).fillna(0) > 0
        reenter = (mem & ~prev & ever).stack().loc[lambda s: s].index

        key = pd.MultiIndex.from_frame(mret[["ddt", "gvkeyiid"]])
        mret = mret.copy()
        mret.loc[key.isin(reenter), "M_RETURN"] = np.nan

        pm = pd.read_parquet(parent / "mreturn.parquet")
        pm["gvkeyiid"] = pm["gvkeyiid"].astype(str)
        add_m = pm.merge(dropped, on=["ddt", "gvkeyiid"])
        frames = []
        for y, g in add_m.groupby(add_m["ddt"].dt.year):
            f = pd.read_parquet(parent / f"factor_{y}.parquet", columns=list(raw.columns),
                                filters=[("gvkeyiid", "in", g["gvkeyiid"].unique().tolist())])
            for c in f.select_dtypes(include="category").columns:
                f[c] = f[c].astype("object")
            frames.append(f.merge(g[["ddt", "gvkeyiid"]], on=["ddt", "gvkeyiid"]))
        add_f = pd.concat(frames, ignore_index=True)
        print(f"[fix] exit rows restored {len(add_m)} / {len(dropped)} (factor rows {len(add_f):,}), "
              f"reentry months removed {int(key.isin(reenter).sum())}", flush=True)
        raw = pd.concat([raw, add_f], ignore_index=True).sort_values(
            ["factorAbbreviation", "ddt"], kind="stable", ignore_index=True)
        return raw, pd.concat([mret, add_m], ignore_index=True), start, end

    rvr.ModelPortfolioPipeline._load_data = patched


KEEP_VALS: dict | None = None
LIVE: dict = {}


def lighten(data: dict) -> dict:
    """expanding IS 규칙 학습을 전체 5분위 통계를 잘라 쓰는 경로로 바꿔 메모리·시간을 줄인다.

    분위는 날짜·섹터 횡단면에서 정해지고 lag 는 과거 행만 보므로, IS 로 다시 계산한 프레임은
    전체 통계(fstats) 의 ddt <= IS 끝 부분과 같다. 그래서 merged 를 버리고 팩터 하나씩 라벨링한다.
    _run_rule_learning 과 같은 결과인지는 fastcheck 플랜과 verify 의 base 로 확인한다 (차이 0).
    ponytail: 커버리지 필터·롤링 IS 는 IS 에 따라 프레임이 달라지므로 기존 경로를 쓴다.
    """
    merged = data.pop("merged")
    ok = merged[merged["val"].notna() & merged["M_RETURN"].notna()][["gvkeyiid", "factorAbbreviation", "ddt", "val", "sec"]]
    if KEEP_VALS is not None:   # live 플랜: 기준일 값 순위 계산용
        KEEP_VALS.update({a: g.drop(columns="factorAbbreviation") for a, g in ok.groupby("factorAbbreviation")})
    lag = ok.groupby(["gvkeyiid", "factorAbbreviation"])["val"].shift(1)
    dated = ok.loc[lag.notna(), ["factorAbbreviation", "ddt"]].drop_duplicates()
    lag_dates = {a: np.sort(g.to_numpy()) for a, g in dated.groupby("factorAbbreviation")["ddt"]}
    del merged, ok, lag, dated

    cols = ["gvkeyiid", "ddt", "sec", "M_RETURN", "quantile"]
    data["fstats"] = [(s[0], None, None, None if s[3] is None else s[3][cols]) for s in data["fstats"]]
    meta, abbrs = data["meta"], data["abbrs"]
    factor_analysis.track = lambda it, **_: it   # 팩터마다 진행 막대를 그리지 않는다

    def learn_rules(is_end_date, pipeline) -> dict:
        is_end = np.datetime64(pd.Timestamp(is_end_date))
        spread = pipeline.pipeline_params["spread_threshold_pct"]
        out = {"kept_abbrs": [], "kept_styles": [], "dropped_sectors": {}, "label_rules": {}}
        for abbr, name, style, st in zip(abbrs, meta.factorName, meta.styleName, data["fstats"]):
            dates = lag_dates.get(abbr)
            if st[3] is None or dates is None or np.searchsorted(dates, is_end, side="right") <= 2:
                continue
            fdf = st[3][st[3]["ddt"] <= is_end]
            if fdf.empty:   # 전 종목이 최소 종목 수 미달 -> 원 경로의 insufficient quintile coverage
                continue
            sector_ret = (fdf.groupby(["ddt", "sec", "quantile"], observed=False)["M_RETURN"]
                          .mean().unstack(fill_value=0).groupby("sec").mean().T)
            kept, _, _, _, dropped, labeled = factor_analysis.filter_and_label_factors(
                [abbr], [name], [style], [(sector_ret, None, None, fdf)], spread_threshold_pct=spread)
            if kept:
                out["kept_abbrs"].append(abbr)
                out["kept_styles"].append(style)
                if dropped[0]:
                    out["dropped_sectors"][abbr] = dropped[0]
                out["label_rules"][abbr] = labeled[0].groupby("quantile", observed=False)["label"].first().to_dict()
        return out

    data["learn_rules"] = learn_rules
    return data


def live_books(data: dict, val_frames: dict | None) -> dict:
    """같은 선정·가중 경로에서 월 t 보유 북을 세 방식으로 함께 기록한다.

    A 백테스트 : 행 t 라벨 = val(t-1) 순위, 유니버스 N(t) (월말 t 구성이라 한 달 앞선다)
    B 현 운용  : 행 t-1 라벨 = val(t-2) 순위, 유니버스 N(t-1) (mp 는 기준일 행의 라벨을 쓴다)
    C 수정 운용: val(t-1) 순위, 유니버스 N(t-1) (mp 가 기준일 값으로 순위를 매기면 이렇게 된다)
    B·C 는 월말 t-1 구성 그대로 들고 가므로 월 t 수익은 그달 빠진 종목도 포함한다 (없으면 0).
    """
    m = pd.read_parquet(rvr.UNIVERSE_DATA_DIR / "mreturn.parquet")
    if rvr.PARAM["benchmark"] == "718708":
        m = pd.concat([m, pd.read_parquet(rvr.DATA_DIR / "MXCN1A" / "mreturn.parquet")])
    m["gvkeyiid"] = m["gvkeyiid"].astype(str)
    ret = m.drop_duplicates(["gvkeyiid", "ddt"]).pivot(index="ddt", columns="gvkeyiid", values="M_RETURN")
    dates = [pd.Timestamp(d) for d in data["all_dates"]]
    prev = dict(zip(dates[1:], dates[:-1]))
    order = dict(zip(data["abbrs"], data["orders"]))
    min_sec = rvr.make_pp()["min_sector_stocks"]
    bins, labels = [0.0, 20.0, 40.0, 60.0, 80.0, 105.0], ["Q1", "Q2", "Q3", "Q4", "Q5"]
    orig_weights = rvr.stock_weights_at
    state = {"bundle": None, "B": [], "C": []}

    def capture(learn_fn):
        def wrapped(*args, **kwargs):
            state["bundle"] = learn_fn(*args, **kwargs)
            return state["bundle"]
        return wrapped

    if "learn_rules" in data:
        data["learn_rules"] = capture(data["learn_rules"])
    else:   # 롤링 IS(MXWO)는 저메모리 경로 없이 엔진 함수를 그대로 쓴다
        merged = data["merged"]
        ok = merged[merged["val"].notna() & merged["M_RETURN"].notna()][["gvkeyiid", "factorAbbreviation", "ddt", "val", "sec"]]
        val_frames = {a: g.drop(columns="factorAbbreviation") for a, g in ok.groupby("factorAbbreviation")}
        rvr.wfe._run_rule_learning = capture(rvr.wfe._run_rule_learning)

    def frames_c(w, T) -> dict:
        """calculate_factor_stats_batch 의 분위 규칙을 기준일 값에 그대로 적용한 라벨 프레임."""
        out = {}
        for f in w:
            rules = state["bundle"]["label_rules"].get(f)
            x = val_frames[f]
            x = x[x["ddt"] == T]
            if rules is None or x.empty:
                continue
            v = x["val"] * (1 if bool(order.get(f, 1)) else -1)
            grp = v.groupby(x["sec"])
            rank, cnt = grp.rank(method="average", ascending=True), grp.transform("count")
            pct = ((rank - 1) / (cnt - 1) * 100).where(cnt > 1).where(cnt > min_sec)
            q = pd.cut(pct, bins=bins, labels=labels, include_lowest=True, right=True)
            lab = q.map(rules).astype(float)
            keep = lab.notna() & ~x["sec"].isin(state["bundle"]["dropped_sectors"].get(f, []))
            out[f] = x[keep].assign(label=lab[keep], M_RETURN=np.nan)
        return out

    def weights_at(frames, w, t, start, sector_short_cap=None):
        ts = pd.Timestamp(t)
        T = prev[ts]
        wb, _ = orig_weights(frames, w, T, start, sector_short_cap=sector_short_cap)
        wc, _ = orig_weights(frames_c(w, T), w, T, start, sector_short_cap=sector_short_cap)
        r = ret.loc[ts] if ts in ret.index else pd.Series(dtype=float)
        state["B"].append((ts, wb, r.reindex(wb.index)))
        state["C"].append((ts, wc, r.reindex(wc.index)))
        return orig_weights(frames, w, t, start, sector_short_cap=sector_short_cap)

    rvr.stock_weights_at = weights_at
    return state


def fastcheck() -> None:
    """저메모리 경로의 앞 n 개월이 기존 경로로 돌린 r1__base 와 같은지 확인한다."""
    for kind in ("sls", "wf"):
        mine = pd.read_csv(rvr.OUT / f"{kind}_fastcheck__base.csv")
        ref = pd.read_csv(rvr.OUT / f"{kind}_r1__base.csv").head(len(mine))
        cols = [c for c in ref.columns if c in mine.columns and pd.api.types.is_numeric_dtype(ref[c])]
        diff = max(float((mine[c] - ref[c]).abs().max()) for c in cols)
        print(f"fastcheck {kind}: rows {len(mine)} dates_equal {(mine.iloc[:, 0] == ref.iloc[:, 0]).all()} max|diff| {diff:.3e}")


def _sr(x: pd.Series) -> float:
    return float(x.mean() / x.std() * np.sqrt(12)) if len(x) > 2 and x.std() > 0 else np.nan


def _metrics(r: pd.Series) -> dict:
    cum = (1 + r).cumprod()
    h = len(r) // 2
    row = {"months": len(r), "ann_bp": r.mean() * 12e4, "sharpe": _sr(r), "sr_1st": _sr(r.iloc[:h]),
           "sr_2nd": _sr(r.iloc[h:]), "mdd_bp": float((cum / cum.cummax() - 1).min()) * 1e4}
    for label, start in EVAL_FROM.items():
        row[f"sr_{label}"] = _sr(r[r.index >= start])
    return row


def report() -> pd.DataFrame:
    """sls_* 를 gross 환산 순수익 지표로 정리. 대응차 t 는 같은 접두어(r1 등)의 base 대비."""
    rets, turn = {}, {}
    for f in sorted(rvr.OUT.glob("sls_*.csv")):
        s = pd.read_csv(f, index_col=0, parse_dates=True)
        rets[f.stem[4:]] = s["net_return"] / s["target_gross"] * GROSS
        turn[f.stem[4:]] = s["turnover_oneway"].mean() * 12
    rows = []
    for name, r in rets.items():
        row = {"case": name, **_metrics(r), "turnover_yr": turn[name]}
        prefix = name.split("__")[0]
        base_key = prefix.split("_")[0][2:] + "__base" if prefix.startswith("t1r") else prefix + "__base"
        base = rets.get(base_key)
        if base is not None and name != base_key:
            d = (r - base).dropna()
            row["t_vs_base"] = float(d.mean() / d.std() * np.sqrt(len(d))) if d.std() > 0 else np.nan
        rows.append(row)
    out = pd.DataFrame(rows).round(3)
    out.to_csv(rvr.OUT / "evaluate.csv", index=False)
    return out


def main():
    plan = sys.argv[1]
    overrides = dict(a.split("=", 1) for a in sys.argv[2:])
    R = int(overrides.pop("R", 1))
    if overrides.get("fix") == "timing":
        fix_universe_timing()
    for k, v in ((k, v) for k, v in overrides.items() if k != "fix"):
        cur = config.PIPELINE_PARAMS.get(k)
        config.PIPELINE_PARAMS[k] = None if v == "None" else type(cur)(v) if cur is not None else int(v)
    if plan == "report":
        pd.set_option("display.width", 220, "display.max_rows", 500, "display.max_columns", 30)
        print(report().to_string(index=False))
        return
    if plan == "t1":
        tag = "_".join(f"{k}{v}" for k, v in overrides.items())
        rvr.PLANS["t1"] = [dict(name=f"t1r{R}_{tag}", R=R, variants=lambda: [V("base")])]
    # rebal_variant_runner 는 import 시점 config 로 창·히스테리시스를 고정하므로 덮어쓰기를 다시 반영
    rvr.SEL_WINDOW = config.PIPELINE_PARAMS.get("is_window_months")
    rvr.HYST = float(config.PIPELINE_PARAMS.get("selection_hysteresis", 0.0))
    if not rvr.SEL_WINDOW and not config.PIPELINE_PARAMS.get("min_coverage_pct"):
        orig_load = rvr.load_data
        rvr.load_data = lambda: lighten(orig_load())
    if plan == "live":
        global KEEP_VALS
        KEEP_VALS = {}
        light_load = rvr.load_data

        def load_live():
            data = light_load()
            LIVE.update(live_books(data, KEEP_VALS))
            return data
        rvr.load_data = load_live
    sys.argv = [sys.argv[0], plan]
    rvr.main()
    if plan == "fastcheck":
        fastcheck()
    if plan == "live":
        tg_path = rvr.UNIVERSE_DATA_DIR / "mp_target_gross.csv"
        tg_def = rvr.make_pp().get("mp_target_gross")
        for k in ("B", "C"):
            s = rvr.build_stock_series(LIVE[k], float(config.PIPELINE_PARAMS["transaction_cost_bps"]),
                                       lambda d: rvr.resolve_target_gross(d, tg_path, tg_def))
            s.to_csv(rvr.OUT / f"sls_live{k}__base.csv")
            print(rvr.summarize(f"live{k}", s), flush=True)


if __name__ == "__main__":
    main()
