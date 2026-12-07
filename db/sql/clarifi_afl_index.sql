-- ClariFI 대상 표 ddt 클러스터드 인덱스 (2026-11-23). 원래 힙이라 download / direct-load 가 매번 전체를 읽었다.
-- 중복 행(재내보내기)이 있어 비고유. Standard 에디션이라 ONLINE 불가 - 만드는 동안 표가 잠긴다 (ClariFI 쓰기 시간 피할 것).
-- 데이터 파일에 표 크기만큼 여유가 필요하다 (힙 -> 새 B-tree 복사, 정렬은 tempdb).
-- kb_global: clarifi_mxwo_afl, clarifi_718708_afl / GLOBAL (MXCN1A 서버): clarifi_mxcn1a_afl

IF OBJECT_ID('dbo.clarifi_mxwo_afl') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.clarifi_mxwo_afl') AND name = 'cx_clarifi_mxwo_afl_ddt')
    CREATE CLUSTERED INDEX cx_clarifi_mxwo_afl_ddt ON dbo.clarifi_mxwo_afl (ddt) WITH (SORT_IN_TEMPDB = ON);

IF OBJECT_ID('dbo.clarifi_718708_afl') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.clarifi_718708_afl') AND name = 'cx_clarifi_718708_afl_ddt')
    CREATE CLUSTERED INDEX cx_clarifi_718708_afl_ddt ON dbo.clarifi_718708_afl (ddt) WITH (SORT_IN_TEMPDB = ON);

IF OBJECT_ID('dbo.clarifi_mxcn1a_afl') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.clarifi_mxcn1a_afl') AND name = 'cx_clarifi_mxcn1a_afl_ddt')
    CREATE CLUSTERED INDEX cx_clarifi_mxcn1a_afl_ddt ON dbo.clarifi_mxcn1a_afl (ddt) WITH (SORT_IN_TEMPDB = ON);
