from plughub.todosnooze import TodoSnooze


def test_snooze_roundtrip(tmp_path):
    s = TodoSnooze(tmp_path)
    s.snooze("plug-a", "info", 7, days=30)
    assert s.list()["plug-a"]["n"] == 7
    again = TodoSnooze(tmp_path)  # 重開也還在
    assert "plug-a" in again.list()
    assert "plug-a" not in again.clear("plug-a")


def test_snooze_rejects_bad_input(tmp_path):
    s = TodoSnooze(tmp_path)
    for key, tone in (("", "info"), ("x", "nope")):
        try:
            s.snooze(key, tone)
        except ValueError:
            continue
        raise AssertionError("should reject")
