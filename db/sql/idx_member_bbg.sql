-- kb_global.dbo.idx_member_bbg : bbg SPX 구성 스냅샷 (2020-04-30 ~, ClariFI 복원본 idxcst_his_clarifi 다음 구간)
-- 적재: python research/bbg_sp500_members.py --write  (전체 삭제 후 다시 넣음)
-- 행 = 월말(month_end=1) + 구성이 바뀐 날(0) 의 전 종목. 바뀐 날 = 이웃 조회일 이분 탐색으로 찾은 첫 날
-- gvkey NULL = 매핑 안 되는 임시 라인 (분할 when-issued, placeholder)
IF OBJECT_ID('dbo.idx_member_bbg') IS NULL
CREATE TABLE dbo.idx_member_bbg (
    gvkeyx     varchar(6)  NOT NULL,   -- 000003 = S&P 500 (bbg SPX Index)
    asof       date        NOT NULL,   -- 구성 기준일 (END_DATE_OVERRIDE). 효력일(개장 전) 당일부터 새 구성
    bbg_ticker varchar(30) NOT NULL,
    gvkey      varchar(6)  NULL,       -- 매핑 실패 시 NULL
    iid        varchar(3)  NULL,
    isin       varchar(12) NULL,       -- bbg ID_ISIN (현재 값)
    month_end  bit         NOT NULL,   -- 1 = 월말 스냅샷, 0 = 구성이 바뀐 날
    CONSTRAINT PK_idx_member_bbg PRIMARY KEY (gvkeyx, asof, bbg_ticker)
)