import pandas as pd

from db.daily_load_check import lag_problems, log_problems

T = pd.Timestamp("2026-12-07")


def test_log_ok_missing_and_failed():
    ok = "===== 2026-12-06 12:10:01.20\n...\nexit 0\n===== 2026-12-07 12:10:01.10\n...\nexit 0\n"
    assert log_problems(ok, T) == []
    assert "오늘 실행 기록 없음" in log_problems(ok.split("===== 2026-12-07")[0], T)[0]
    assert "exit 1" in log_problems(ok.replace("exit 0\n", "exit 1\n"), T)[0]
    assert "끝나지 않음" in log_problems("===== 2026-12-07 12:10\nrunning\n", T)[0]


def test_lag():
    assert lag_problems({"NA": pd.Timestamp("2026-12-03")}, T) == []  # 평일 2일
    assert len(lag_problems({"NA": pd.Timestamp("2026-11-30")}, T)) == 1  # 평일 5일
    assert len(lag_problems({"NA": None}, T)) == 1


def test_same_lines():
    from db.daily_direct import same_lines

    a = pd.DataFrame({"gvkey": ["001", "002"], "iid": ["01", "01"], "px_iid": ["01", "01"], "isin": ["X1", None], "wgt": [0.6, 0.4]})
    assert same_lines(a, a.iloc[::-1])  # 순서 무관
    assert not same_lines(a, a.assign(wgt=[0.5, 0.5]))
    assert not same_lines(a, a.iloc[:1])
    assert not same_lines(a.iloc[:0], a)
