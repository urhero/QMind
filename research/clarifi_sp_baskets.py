"""ClariFI 저장소의 S&P 지수 구성 이력 -> kb_global.dbo.idxcst_his_clarifi.

xf_target.idxcst_his 에서 S&P 지수 행이 전부 사라져 (2020-04-06 이후 수신 중단, 삭제 시점 불명)
ClariFI 바스켓 파일(LinkedBasket .ser, 날짜별 편입/편출 목록)이 유일한 사본이다.
원본: D:\\ClariFI\\...\\filestore\\StoredObject, 사본: data/sp_index/clarifi_ser/{object_id}.ser (git 무시).

.ser 는 Java 직렬화다. ClariFI jar 는 서명돼 있고 DateTime 역직렬화가 서버 초기화를 요구해
자바로는 못 열어서, 공개 규격대로 최소 파서를 여기 둔다.
날짜 = 1970-01-01 + (_secondIndex + OFFSET)초. OFFSET 은 FB 편입 2013-12-23, SP500 마지막 변경
2020-04-06 (ClariFI 화면) 두 점에 맞췄다. 바스켓 날짜는 clarifi_dates type 1 = 달력일이라
편출일 d 의 thru = d - 1일 (idxcst_his 와 같은 '마지막 편입일' 의미).

출력 행 = (gvkeyx, gvkey, iid, from, thru, basket, obs_start, obs_end)
  - obs_start 첫 날 이미 들어 있던 종목의 from 은 실제 편입일이 아니라 obs_start 다
  - obs_end = 전 바스켓의 마지막 실제 변경일 (원천 중단 시점). 그때 남은 종목은 thru NULL (그 뒤는 모름)
  - SP1200 Global 바스켓은 Global 1200 + TSX 60 + S&P 500 의 합집합이다 (gvkeyx 150918 로 저장)

사용:  python research/clarifi_sp_baskets.py [--write]   (기본은 검증만, 테이블 정의 db/sql/idxcst_his_clarifi.sql)
"""
import datetime as dt
import re
import struct
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SER_DIR = ROOT / "data" / "sp_index" / "clarifi_ser"
TABLE = "idxcst_his_clarifi"
OFFSET = 1566848
SP1200_GVKEYX = "150918"


class _Ser:
    """Java 직렬화 최소 파서. 객체 = dict(_cls, 필드..., _ann=[writeObject 추가 데이터])."""

    def __init__(self, b):
        self.b, self.i, self.h = b, 4, []

    def u(self, f):
        v = struct.unpack_from(">" + f, self.b, self.i)[0]
        self.i += struct.calcsize(f)
        return v

    def raw(self, n):
        v = self.b[self.i:self.i + n]
        self.i += n
        return v

    def new(self, o):
        self.h.append(o)
        return o

    def content(self):
        t = self.u("B")
        if t == 0x70:
            return None
        if t == 0x71:
            return self.h[self.u("I") - 0x7E0000]
        if t == 0x74:
            return self.new(self.raw(self.u("H")).decode("utf-8", "replace"))
        if t == 0x7C:
            return self.new(self.raw(self.u("Q")).decode("utf-8", "replace"))
        if t == 0x77:
            return ("blk", self.raw(self.u("B")))
        if t == 0x7A:
            return ("blk", self.raw(self.u("I")))
        if t in (0x72, 0x7D):
            self.i -= 1
            return self.classdesc()
        if t == 0x73:
            return self.obj()
        if t == 0x75:
            return self.arr()
        if t == 0x7E:
            d = self.classdesc()
            o = self.new({"_cls": d["name"]})
            o["v"] = self.content()
            return o
        if t == 0x76:
            return self.new(self.classdesc())
        raise ValueError(f"unknown tag {t:#x} at {self.i - 1}")

    def classdesc(self):
        t = self.u("B")
        if t == 0x70:
            return None
        if t == 0x71:
            return self.h[self.u("I") - 0x7E0000]
        if t == 0x7D:
            d = self.new({"name": "proxy", "flags": 2, "fields": []})
            for _ in range(self.u("I")):
                self.raw(self.u("H"))
        else:
            assert t == 0x72, hex(t)
            d = self.new({"name": self.raw(self.u("H")).decode()})
            self.u("Q")
            d["flags"], d["fields"] = self.u("B"), []
            for _ in range(self.u("H")):
                tc, nm = chr(self.u("B")), self.raw(self.u("H")).decode()
                if tc in "L[":
                    self.content()
                d["fields"].append((tc, nm))
        self.annot()
        d["super"] = self.classdesc()
        return d

    def annot(self):
        out = []
        while self.b[self.i] != 0x78:
            out.append(self.content())
        self.i += 1
        return out

    def val(self, tc):
        if tc in "L[":
            return self.content()
        return self.u({"B": "b", "C": "H", "D": "d", "F": "f", "I": "i", "J": "q", "S": "h", "Z": "?"}[tc])

    def obj(self):
        d = self.classdesc()
        o = self.new({"_cls": d["name"], "_ann": []})
        chain = []
        while d:
            chain.append(d)
            d = d["super"]
        for d in reversed(chain):
            if d["flags"] & 0x04:  # Externalizable
                assert d["flags"] & 0x08, "externalizable without block data"
                o["_ann"] += self.annot()
                continue
            for tc, nm in d["fields"]:
                o[nm] = self.val(tc)
            if d["flags"] & 0x01:  # writeObject 추가 데이터
                o["_ann"] += self.annot()
        return o

    def arr(self):
        d = self.classdesc()
        n = self.u("i")
        a = self.new([])
        a.extend(self.val(d["name"][1]) for _ in range(n))
        return a


def _items(o):
    """ArrayList/HashSet 원소."""
    return [] if o is None else [x for x in o["_ann"] if not isinstance(x, tuple)]


def _date(e):
    return dt.date(1970, 1, 1) + dt.timedelta(seconds=e["_date"]["_secondIndex"] + OFFSET)


def read_basket(path):
    """.ser -> (바스켓 이름, gvkeyx, 구간 DataFrame)."""
    b = path.read_bytes()
    assert b[:4] == b"\xac\xed\x00\x05", path
    sql = next(m.group().decode() for m in re.finditer(rb"exec clarifi_cs_baskport[ -~]+", b))
    m = re.search(r"'(\d{6})'", sql)
    gvkeyx = m.group(1) if m else SP1200_GVKEYX
    basket = _Ser(b).content()
    changes = _items(basket["_changeList"])
    obs_start, obs_end = _date(changes[0]), _date(changes[-1])
    opened, rows = {}, []
    for e in changes:
        d = _date(e)
        for x in _items(e["_issueIDsRemoved"]):
            rows.append((x, opened.pop(x), d - dt.timedelta(days=1)))
        for x in _items(e["_issueIDsAdded"]):
            assert x not in opened, (path.name, x, d)
            opened[x] = d
    rows += [(x, f, None) for x, f in opened.items()]
    df = pd.DataFrame(rows, columns=["issue_id", "from", "thru"])
    df.insert(0, "gvkeyx", gvkeyx)
    df.insert(1, "gvkey", df.pop("issue_id"))
    df.insert(2, "iid", df["gvkey"].str[6:])
    df["gvkey"] = df["gvkey"].str[:6]
    df["basket"], df["obs_start"], df["obs_end"] = basket["_name"], obs_start, obs_end
    return basket["_name"], gvkeyx, df


def month_end_counts(df, start="1989-01-31"):
    """월말 구성 종목 수 (검증용)."""
    me = pd.date_range(start, df["obs_end"].max(), freq="ME").date
    f, t = df["from"].values, df["thru"].values
    return pd.Series([((f <= d) & [x is None or x >= d for x in t]).sum() for d in me], index=me)


DDL = (ROOT / "db" / "sql" / "idxcst_his_clarifi.sql").read_text(encoding="utf-8")


def main(write):
    frames = []
    for p in sorted(SER_DIR.glob("*.ser"), key=lambda p: int(p.stem)):
        name, gvkeyx, df = read_basket(p)
        n = month_end_counts(df)
        print(f"{p.stem:>4} {gvkeyx} {name:<32} rows {len(df):>6}  {df['obs_start'].iat[0]} ~ {df['obs_end'].iat[0]}"
              f"  month-end n {n.min()}~{n.max()}")
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    # 바스켓은 2020-07-09 까지 갱신됐지만 원천은 그 전에 멈췄다 (SP500 2020-05-12 편입 없음).
    # 전 바스켓의 마지막 실제 변경일을 유효 끝으로 둔다
    real = pd.concat([out.loc[out["from"] > out["obs_start"], "from"],
                      out["thru"].dropna() + dt.timedelta(days=1)])
    out["obs_end"] = real.max()
    print("last real change (obs_end):", real.max())
    dup = out.duplicated(["gvkeyx", "gvkey", "iid", "from"]).sum()
    assert dup == 0, f"duplicate keys {dup}"
    if not write:
        print(f"total {len(out)} rows, dry run (use --write)")
        return out
    from db.factor_direct import _spg_engine
    eng = _spg_engine("kb_global")
    with eng.begin() as c:
        c.exec_driver_sql(DDL)
        c.exec_driver_sql(f"DELETE FROM dbo.{TABLE}")
    out.to_sql(TABLE, eng, schema="dbo", if_exists="append", index=False, chunksize=1000)
    with eng.connect() as c:
        print("written", c.exec_driver_sql(f"SELECT COUNT(*) FROM dbo.{TABLE}").scalar())
    return out


if __name__ == "__main__":
    main("--write" in sys.argv)
