from plughub import stuck


def test_still_object_becomes_stuck_and_person_does_not():
    plush = [0.002, 0.544, 0.0915, 0.164]
    cands: list = []
    t = 0.0
    while t <= stuck.STILL_S:
        jitter = 0.001 if int(t) % 2 else -0.001  # 東西：每張只差零點幾 %
        person = [0.40 + 0.03 * ((t // 60) % 3), 0.3, 0.12, 0.4]  # 人：每分鐘換一下姿勢
        cands = stuck.feed(cands, [[plush[0], plush[1] + jitter, plush[2], plush[3]], person], t)
        t += 5
    got = stuck.stuck(cands, t)
    assert len(got) == 1 and abs(got[0]["box"][0] - plush[0]) < 0.01


def test_gone_and_not_long_enough():
    b = [0.1, 0.1, 0.1, 0.2]
    cands: list = []
    for t in range(0, stuck.STILL_S - 9, 60):  # 一直看到，但還不到 30 分鐘
        cands = stuck.feed(cands, [b], t)
    cands = stuck.feed(cands, [b], stuck.STILL_S - 10)
    assert stuck.stuck(cands, stuck.STILL_S - 10) == []
    cands = stuck.feed(cands, [b], stuck.STILL_S + 5)
    assert len(stuck.stuck(cands, stuck.STILL_S + 5)) == 1
    later = stuck.STILL_S + 5 + stuck.GONE_S + 1
    assert stuck.stuck(cands, later) == [] and stuck.feed(cands, [], later) == []


def test_ignore_poly_pads_and_clamps():
    p = stuck.ignore_poly([0.0, 0.5, 0.1, 0.2])
    assert p[0] == [0.0, 0.47] and p[2] == [0.12, 0.73]
