/* ============================================================================
   kb_global 의 AFL 표를 D: 로 옮긴다 (2026-12-07).
   kb_global 데이터·로그 파일은 C:(478GB 중 여유 50GB) 에 있고, 전체 종목 일별 AFL(afl_value_d)은
   하루 1GB 안팎이라 C: 에 둘 수 없다. D:(여유 7.9TB) 에 파일그룹 FG_D 를 만들고 AFL 표를 클러스터 인덱스
   재생성(DROP_EXISTING)으로 옮긴다. 표 이름·키·내용은 그대로라 읽는 쪽(ClariFI, QMind)은 바뀌지 않는다.
   SIMPLE 복구 모델이라 오프라인 재생성은 최소 로깅이다. 옮기는 동안 그 표는 잠긴다 (12:10 일별 적재 시각 피할 것).
   ============================================================================ */
USE [kb_global]
GO

IF NOT EXISTS (SELECT 1 FROM sys.filegroups WHERE name = 'FG_D')
    ALTER DATABASE kb_global ADD FILEGROUP FG_D;
GO
IF NOT EXISTS (SELECT 1 FROM sys.database_files WHERE name = 'kb_global_d1')
    ALTER DATABASE kb_global ADD FILE (NAME = kb_global_d1, FILENAME = 'D:\DATA\kb_global_d1.ndf', SIZE = 8GB, FILEGROWTH = 8GB) TO FILEGROUP FG_D;
GO

-- 일별 AFL (afl_value_d, _hist) 은 daily_tables.sql 에서 처음부터 FG_D 에 만든다.

-- 월간 AFL (ClariFI 형식, direct-load / ClariFI 가 쓴다)
CREATE CLUSTERED INDEX cx_clarifi_mxwo_afl_ddt ON dbo.clarifi_mxwo_afl (ddt) WITH (DROP_EXISTING = ON, SORT_IN_TEMPDB = ON) ON FG_D;
GO
CREATE CLUSTERED INDEX cx_clarifi_mxcn1a_afl_ddt ON dbo.clarifi_mxcn1a_afl (ddt) WITH (DROP_EXISTING = ON, SORT_IN_TEMPDB = ON) ON FG_D;
GO
CREATE CLUSTERED INDEX cx_clarifi_718708_afl_ddt ON dbo.clarifi_718708_afl (ddt) WITH (DROP_EXISTING = ON, SORT_IN_TEMPDB = ON) ON FG_D;
GO
CREATE CLUSTERED INDEX CIX_clarifi_mxwo_afl ON dbo.clarifi_mxwo_afl_backup (ddt, gvkeyiid, fld) WITH (DROP_EXISTING = ON, SORT_IN_TEMPDB = ON) ON FG_D;
GO
CREATE NONCLUSTERED INDEX IX_clarifi_mxwo_fld_country ON dbo.clarifi_mxwo_afl_backup (fld, country, ddt) INCLUDE (gvkeyiid, val)
    WITH (DROP_EXISTING = ON, SORT_IN_TEMPDB = ON) ON FG_D;
GO
CREATE CLUSTERED INDEX CIX_clarifi_mxcn1a_afl ON dbo.clarifi_mxcn1a_afl_backup (ddt, gvkeyiid, fld) WITH (DROP_EXISTING = ON, SORT_IN_TEMPDB = ON) ON FG_D;
GO
CREATE NONCLUSTERED INDEX IX_clarifi_mxwo_fld_country ON dbo.clarifi_mxcn1a_afl_backup (fld, country, ddt) INCLUDE (gvkeyiid, val)
    WITH (DROP_EXISTING = ON, SORT_IN_TEMPDB = ON) ON FG_D;
GO
