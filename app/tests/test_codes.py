"""一次性驗證碼：配對碼、攝影機開通碼、推播驗證碼共用的規則。"""

from plughub.codes import OneTimeCodes


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def wrong(code: str) -> str:
    return "0" * len(code) if code != "0" * len(code) else "1" * len(code)


def test_one_time_and_expiry():
    clock = Clock()
    c = OneTimeCodes(6, 600, 5, 300, clock=clock)
    code = c.new()
    assert len(code) == 6 and code.isdigit() and c.left() == 600
    assert c.try_(f"{code[:3]} {code[3:]}") == "ok"  # 中間有空白也收
    assert c.try_(code) == "expired" and c.left() == 0  # 用一次就沒了
    code = c.new()
    clock.t += 601
    assert c.try_(code) == "expired"
    assert code not in str(vars(c))  # 只存雜湊


def test_lock_after_too_many_wrong():
    clock = Clock()
    c = OneTimeCodes(6, 600, 5, 300, clock=clock)
    code = c.new()
    assert [c.try_(wrong(code)) for _ in range(5)] == ["wrong"] * 4 + ["void"]
    assert c.locked_for() == 300 and c.try_(code) == "locked"
    clock.t += 301
    assert c.try_(code) == "expired"  # 鎖解開了，但那組碼已經作廢
    # 錯的次數隔很久會重算
    code = c.new()
    for _ in range(4):
        assert c.try_(wrong(code)) == "wrong"
    clock.t += 500
    code = c.new()  # 拿新的碼不會重算：不然一直要新的碼就能一直猜
    assert c.try_(wrong(code)) == "void" and c.locked_for() == 300
    clock.t += 301
    code = c.new()
    clock.t += 601  # 隔很久（超過碼的有效時間）才重算
    code = c.new()
    assert c.try_(wrong(code)) == "wrong" and c.check(code)


def test_per_key_and_no_lock_and_other_source():
    clock = Clock()
    c = OneTimeCodes(8, 600, 5, 0, clock=clock)
    a, b = c.new("a"), c.new("b")
    assert len(a) == 8 and c.try_(a, "b") == "wrong" and c.try_(b, "b") == "ok" and c.try_(a, "a") == "ok"
    a = c.new("a")
    assert [c.try_(wrong(a), "a") for _ in range(5)][-1] == "void" and c.locked_for("a") == 0  # 沒設鎖：只作廢
    assert c.try_(a, "a") == "expired"
    # 另一個來源（例如指令列產生的配對碼）
    assert c.try_("424242", also=lambda x: x == "424242") == "ok"
    assert c.try_("111111", also=lambda x: False) == "wrong"
