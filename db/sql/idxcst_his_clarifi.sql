-- kb_global.dbo.idxcst_his_clarifi : S&P 지수 구성 이력 (ClariFI 바스켓에서 복원, 2026-12-08)
-- xf_target.idxcst_his 에서 S&P 지수 행이 전부 사라져 ClariFI 저장소가 유일한 사본이었다.
-- 적재: python research/clarifi_sp_baskets.py --write  (전체 삭제 후 다시 넣음)
-- 열 의미는 idxcst_his 와 같다 (from = 편입일, thru = 마지막 편입일, NULL = obs_end 에 편입 중).
--   basket    ClariFI 바스켓 이름. 'SP1200 Global' 은 Global 1200 + TSX 60 + S&P 500 합집합 (gvkeyx 150918)
--   obs_start 바스켓 시작일. 이날 이미 편입돼 있던 종목의 from 은 실제 편입일이 아니라 obs_start
--   obs_end   원천 중단 시점 (전 바스켓의 마지막 실제 변경일). 그 뒤 구성은 모름
IF OBJECT_ID('dbo.idxcst_his_clarifi') IS NULL
CREATE TABLE dbo.idxcst_his_clarifi (
    gvkeyx    varchar(6)   NOT NULL,
    gvkey     varchar(6)   NOT NULL,
    iid       varchar(3)   NOT NULL,
    [from]    date         NOT NULL,
    thru      date         NULL,
    basket    varchar(100) NOT NULL,
    obs_start date         NOT NULL,
    obs_end   date         NOT NULL,
    CONSTRAINT PK_idxcst_his_clarifi PRIMARY KEY (gvkeyx, gvkey, iid, [from])
)
