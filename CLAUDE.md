# CLAUDE.MD - QMind

## Project Overview

팩터 기반 포트폴리오 구성 파이프라인 (구 이름 BOK — 원래 MXCN1A 전용으로 만들었다가 MXWO 로 확장, 2026-09-09 QMind 로 개명). 200+ 금융 팩터를 SQL Server에서 가져와 5분위 분석, 팩터 랭킹(t-stat), ERC 가중 + TS 모멘텀 틸트, style_cap 재분배를 거쳐 종목별 MP 비중을 산출한다 (백테스트 라벨 "CEW/Constrained EW" 는 1/N 시절의 관례). 공분산 기반 종목단 최적화는 포함하지 않는다 (커밋 `8dfb64e`에서 제거).

## 외부 맥락 (코드에 없는 것)

- **bbg 연동:** 최종 output CSV는 bbg Optimizer에 직접 입력하여 실행


## 컨벤션

- **코드:** 영문 (변수명, 함수명)
- **문서/주석:** 한글 (투자/금융 도메인)
- **Git (2026-09-09):** 유니버스별 개발 브랜치에서 작업 → `main` 머지. `main_mxwo`(MXWO, 워크트리 `C:\Users\IKM\QMind_mxwo`) / `main_mxcn1a`(MXCN1A, 워크트리 `C:\Users\IKM\QMind_mxcn1a`) / `main_718708`(718708 = MSCI China A, 워크트리 `C:\Users\IKM\QMind_718708`, 2026-12-08) / `main`(통합본, 기본 MXWO, `C:\Users\IKM\QMind`). `main` 은 파라미터(BENCHMARK)만 바꾸면 세 유니버스 모두 실행돼야 하고, 머지가 끝난 시점에는 네 브랜치가 같은 커밋이다. 워크트리마다 자기 `.env`(BENCHMARK 고정)를 둔다 — `load_dotenv` 가 상위 폴더 `.env` 를 주워 오므로 워크트리를 리포 안(`.claude/worktrees/`)에 만들지 말 것
- **HTML 생성:** HTML/리포트/페이지를 만들 때는 `supanova-design-engine` 스킬을 사용한다 (프리미엄 standalone HTML — Tailwind CDN + Pretendard + Iconify Solar, 다크 기본, 이모지/금지폰트 배제). 프로젝트 브랜드 컬러가 필요하면 `docs/design/DESIGN-binance.md`의 토큰을 supanova에 입력으로 넣는다 (supanova = 생성 엔진, DESIGN-binance = 선택적 브랜드 팔레트).

## 환경 설정

- `config.py`가 `.env`에서 `python-dotenv`로 로드 (DB 비밀번호 등)
- **유니버스 전환:** `.env`의 `BENCHMARK`(MXCN1A/MXWO/718708, 없으면 `config.py` 상수 = MXWO). 이 값이 `PIPELINE_PARAMS`(공통+유니버스별), `output/{BENCHMARK}/`, `data/{BENCHMARK}/` 를 전부 결정. 일회성 덮어쓰기는 `BENCHMARK=MXWO python main.py ...` (환경변수가 `.env` 보다 우선). **로컬 `.env` 는 사용자 관리 — Claude 가 수정하지 않는다**
- **인터프리터:** pipenv 가 PATH 에 없다. 항상 `C:\Users\IKM\.virtualenvs\bok-ZkEKkwfv\Scripts\python.exe`
  (venv 이름은 QMind 개명 후에도 `bok-*` 유지). 설치는 `pipenv install`
- **테스트:** `python -m pytest tests/test_unit/ -v` (CI 와 동일 범위)
  - 단일 파일/함수: `python -m pytest tests/test_unit/test_select_factors.py -v -k hysteresis`
  - 통합(실데이터·느림, CI 미실행이므로 로컬에서만): `python -m pytest tests/test_integration/ -v`,
    실데이터 제외는 `-m "not real_data"`
  - 마커: `unit` / `integration` / `slow` / `real_data` (`pytest.ini`)
- **CI:** `.github/workflows/test.yml` — push/PR 마다 `tests/test_unit/` 만.
  Pipfile `[packages]` 를 직접 파싱해 설치한다 (Windows lock 은 ubuntu 에서 사용 불가)
- **CLI 전체:** `download` / `direct-load` / `direct-load-daily` / `mp` / `backtest` / `viz`
  (`python main.py viz [YYYY-MM-DD] [--open]` = 기존 산출물 -> HTML 대시보드, read-only)

## 코드 변경 검증 프로세스 (CRITICAL)

코드 수정 시 **반드시** 다음을 수행. 공통 코드(`service/`, `config.py` 구조)를 건드렸으면 **`BENCHMARK=MXCN1A` / `MXWO` / `718708` 세 유니버스** 모두 검증한다 (산출물은 `output/{BENCHMARK}/`):

### A. 테스트 검증
1. **변경 전** 베이스라인: `python main.py mp test tests/fixtures/test_data.csv`
2. **코드 변경 적용**
3. **변경 후** 결과 생성 및 diff 비교 (같은 명령어)
4. **pytest 통과**: `python -m pytest tests/test_unit/ -v`
5. **테스트 추가/수정** (변경된 함수에 해당)

### B. 실제 데이터 검증
1. **변경 전** 베이스라인: `python main.py mp 2015-06-30 2026-08-31`
   - 날짜 인자는 production parquet 에서 무시되고 항상 전체 기간을 돎 (기준일 = 데이터 마지막 월) — 임의 값이어도 무방. 비교 대상은 `output/{BENCHMARK}/<데이터 마지막 월>/` 과 `mp_weight_history/*_<그 날짜>.csv` 를 scratchpad 에 복사해 둔 것
2. **변경 후** 결과 생성 및 diff 비교 (같은 명령어)
- **주의:** 월중 `mp` 재실행은 **배포된 북을 덮어쓴다**. B 를 돌리기 전에 기준일 폴더
  `output/{BENCHMARK}/<기준일>/` 과 `mp_weight_history/*_<기준일>.csv` 를 scratchpad 에 백업하고,
  검증이 끝나면 복구할 것 (변경 전 재현 확인 후)

### C. 마무리
- **문서 업데이트** (`README.md`, `research.md`, 해당 시 이 파일도)
- **실험(A/B) 문서는 `docs/experiments/_TEMPLATE.md` 기반으로 작성** — 채택 전 검증 체크리스트(mp_level 실측, RC 분포, byte-diff) 필수 경유
- 비교 대상: `output/{BENCHMARK}/test/`(mp test) 및 `output/{BENCHMARK}/<date>/`(실데이터) 의 `weights_factor_*`, `weights_style_*`, `weights_mp_*`, `weights_pivot_*`, `meta_data_*`, `walk_forward_results_*`
- A, B **모두** 변경 전후 일치해야 함 (의도된 변경 제외)

## 아키텍처 (여러 파일을 읽어야 보이는 것)

`config.BENCHMARK` -> `UNIVERSES`/`PARAM`(DB) + `_COMMON_PARAMS` 에 `_UNIVERSE_PARAMS[BENCHMARK]`
를 덮어쓴 `PIPELINE_PARAMS` -> `service/paths.py` 의 `OUTPUT_DIR`/`UNIVERSE_DATA_DIR`.
산출물 파일명의 기준일 접미사는 `paths.dated()`/`dated_dir()`, 최신 조회는 `paths.latest()`.

**mp 경로** (`service/pipeline/model_portfolio.py:run()`, 주석 번호 = README 번호):

| 단계 | 모듈 / 함수 |
|------|-------------|
| [1] 로딩 | `service/download/parquet_io.py:load_factor_parquet()` (연도별 parquet 병합) |
| [2] 5분위 | `factor_analysis.calculate_factor_stats_batch()` + 같은 파일 `slice_recent_months()` (롤링 IS 창) |
| [3] 섹터 필터·라벨 | `factor_analysis.filter_and_label_factors()` / `label_book_at_date()` / `label_window_frames()` |
| [4] 선정 | `pipeline/universe.py:evaluate_universe()` -> `factor/selection.py:select_factors()` (t-stat 수축, 히스테리시스, 클러스터 dedup) |
| [6] 가중 | `pipeline/optimization.py:optimize_constrained_weights()` (ERC + TS 틸트 -> style_cap water-filling), 파라미터는 `weight_kwargs_from()` |
| [7] 종목 비중 | `pipeline/weight_construction.py` (섹터 숏캡 water-filling, `multiplier_for_target`, pivot export) + `transaction_tax.py` |

**backtest 경로** (`service/backtest/walk_forward_engine.py`) 는 2계층 리밸런스다 —
Tier 1(`factor_rebal_months`, 기본 6)은 [2]~[3] 규칙 학습 + 전기간 팩터 수익률 사전 계산,
Tier 2(`weight_rebal_months`)는 [4]~[6] 선정 + 가중. 주변 모듈: `result_stitcher.py`(성과 접합),
`overfit_diagnostics.py`, `stock_level.py`. mp 와의 parity 는 `select_factors`/`weight_kwargs_from` 공유로 유지.

**DB 계층** (`db/`): `factor_query.py`(월말 download) / `factor_direct.py`(direct-load) /
`daily_direct.py`+`daily_read.py`(일별, 읽기는 `daily_read` 만).

**리포트:** 별첨 북 = `service/report/report_generator.py`, 대시보드 = `report/dashboard*.py`
(색은 `style_colors.py` 단일 출처).

**`research/`:** 파이프라인 밖 애드혹·운영 스크립트 (`mtd_pnl.py`/`mtd_onepager.py` = bbg DAPI 월중 손익,
`mp_level_cost_backtest.py` = MP-level 비용 백테스트, `*_runner.py` = 실험 그리드).
프로덕션 산출물 경로를 건드리지 않는다.

## 문서 체계

| 문서 | 역할 | 대상 독자 |
|------|------|-----------|
| `README.md` | **Quick Start + 구조 요약 + 사용법.** 처음 보는 사람이 5분 안에 전체 파이프라인을 파악할 수 있도록. Funnel 구조(200+ -> 클러스터 dedup 선정 ~30 -> weight>0), 각 단계 요약, CLI 사용법, 실행 결과 | 신규 팀원, 매니저, 외부 이해관계자 |
| `research.md` | **Deep Dive.** 코드를 건드려야 하는 사람을 위한 내부 로직, 코드 수준 구현 세부사항, 엣지케이스, 수식, 의존성, 제약사항, 기술 부채 | 개발자, 퀀트 리서처 |
| `CLAUDE.md` | Claude Code 전용 지침. 검증 프로세스, 컨벤션 | AI 어시스턴트 |

- README.md에 함수별 I/O Reference를 넣지 말 것 (research.md에 이미 상세 존재)
- 두 문서에 동일 내용이 중복되지 않도록 유지

## Notes for Claude Code

- **맥락 파악:** 전체 구조는 `README.md`, 코드 수준 세부사항은 `research.md`를 읽을 것
- **Entry Point:** `main.py` -> `service/pipeline/model_portfolio.py:run_model_portfolio_pipeline()`
- **Backtest Entry:** `main.py` -> `service/backtest/walk_forward_engine.py:WalkForwardEngine.run()`
- **Data I/O:** `service/download/parquet_io.py`의 `load_factor_parquet()`가 연도별 분할 parquet 자동 병합
- **Direct Load:** `main.py direct-load` -> `db/factor_direct.py:run_direct_load()` (ClariFI 없이 `xf_target` -> `clarifi_*_afl` 형식, research.md §2.4). 기본은 대조만 하고 쓰지 않는다. `--write`(운영 테이블 append) 는 사용자 승인 후에만
- **Daily Load (2026-11-06):** `main.py direct-load-daily` -> `db/daily_direct.py:run_direct_load_daily()` (세 지수 라인 -> kb_global `univ_line_d`, 전체 종목·전체 팩터 AFL 일별 값 -> `afl_value_d`(D: FG_D, 덮기 전 값 `_hist`), 가격은 view `v_px_d`, research.md §2.5). 작업 스케줄러 `QMind Daily Load` 12:10 이 `--write` 로 돈다. 읽기는 `db/daily_read.py` 만 거칠 것. 원천 일별 팩터는 약 22영업일 롤링이라 `afl_value_d` 행을 지우면 복구할 수 없다
- **Test Mode:** `python main.py mp test tests/fixtures/test_data.csv` (소량 데이터 검증용, `output/{BENCHMARK}/test/` 에 `_{test stem}` 접미사로 출력)
- **산출물 경로:** 항상 `service.paths.OUTPUT_DIR`(= `output/{BENCHMARK}/`) 사용. 루트 `output/` 하드코딩 금지. 유니버스 종속 데이터 파일은 `service.paths.UNIVERSE_DATA_DIR`(= `data/{BENCHMARK}/`) 로 조회, 공통 파일(`factor_info.csv`)만 `DATA_DIR`
- **Flow 참조:** `docs/VARIABLE_FLOW.md`
- **성능:** vectorized 연산 유지, 루프 도입 금지 선호
- **OOS 오염 주의:** Walk-Forward 엔진에서 IS 규칙(dropped_sectors, label_rules)을 전체 데이터에 적용할 때 `filter_and_label_factors()`를 재실행하면 OOS look-ahead bias 발생. 반드시 `rule_bundle`의 IS 전용 규칙을 직접 매핑할 것
- **production parity 단일 출처:** 선정(절단/클러스터 dedup/히스테리시스)은 `service/factor/selection.py:select_factors()`, 가중 파라미터 추출은 `optimization.py:weight_kwargs_from()` — mp(`universe.py`)와 엔진(`walk_forward_engine.py`)이 같은 함수를 호출한다. 선정·가중 규칙을 바꿀 땐 이 함수만 고치고 두 경로에 따로 손대지 말 것. backtest CLI 의 `--top-factors` 등은 미지정 시 config 를 따른다
- **운용 북 = 백테스트 (2026-11-02):** 기준일 T 북은 val(T) 순위(`label_book_at_date`), 선정 입력 비용은 `selection_cost_bps` 공유. `filtered_data` 의 T 행(val(T-1) 순위)을 북에 쓰지 말 것. 롤링 IS 는 규칙만 창 안 lag 로 학습하고 수익률 입력은 전체 lag 프레임의 창 구간(`label_window_frames`). 선정·가중·라벨을 바꾸면 "mp 북 x 다음 달 수익 = 백테스트 수익"을 대조한다 (`docs/experiments/mp_book_lag_fix_20261102.md`)
- **git stash 금지 (스테이징 보존):** 이 워크트리는 스테이징된 작업이 남아 있는 경우가 많다. `git stash`/`pop` 은 인덱스를 풀어버리므로(2026-09-16 사고, `git read-tree <stash>^2` 로 복구) 변경 전 비교는 scratchpad 복사본이나 `git show :path` 로 할 것
- **cp949 호환:** Windows Rich 콘솔 출력에서 em dash, 화살표 등 유니코드 특수문자 사용 금지. ASCII 대체 사용 (`->`, `-`, `~=`)
