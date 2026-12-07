-- xf_target 읽기 전용 계정 (2026-11-23). SSMS 에서 sysadmin 으로 실행. 비밀번호는 실행하는 사람이 채운다 (리포에 남기지 말 것).
-- 권한: xf_target 의 표·뷰 SELECT 만 (db_datareader). 쓰기·프로시저 실행·다른 DB(kb_global, xf_control) 접근 없음.

USE master;
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = 'xf_reader')
    CREATE LOGIN xf_reader WITH PASSWORD = N'<비밀번호>', CHECK_POLICY = ON, CHECK_EXPIRATION = OFF, DEFAULT_DATABASE = xf_target;
GO

USE xf_target;
IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = 'xf_reader')
    CREATE USER xf_reader FOR LOGIN xf_reader;
ALTER ROLE db_datareader ADD MEMBER xf_reader;
GO

-- 확인: 1 0 0 0 이면 정상 (읽기 O, 쓰기 X, kb_global X, 서버 권한 X)
EXECUTE AS LOGIN = 'xf_reader';
SELECT HAS_PERMS_BY_NAME('xf_target.dbo.sec_dprc', 'OBJECT', 'SELECT') can_read,
       HAS_PERMS_BY_NAME('xf_target.dbo.sec_dprc', 'OBJECT', 'INSERT') can_write,
       HAS_DBACCESS('kb_global') kb_global,
       IS_SRVROLEMEMBER('sysadmin') sysadmin;
REVERT;
