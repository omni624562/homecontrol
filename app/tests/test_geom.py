from plughub import geom

FP = {
    "rooms": [
        {"name": "L 房", "x": 0, "y": 0, "w": 200, "h": 200, "pts": [[0, 0], [200, 0], [200, 100], [100, 100], [100, 200], [0, 200]]},
        {"name": "右", "x": 200, "y": 0, "w": 100, "h": 200},
    ],
    "walls": [{"id": "w1", "x1": 200, "y1": 0, "x2": 200, "y2": 200}, {"id": "w2", "x1": 250, "y1": 0, "x2": 250, "y2": 200}],
    "doors": [{"id": "d1", "wall": "w1", "t": 0.25, "w": 40, "flip": 0}],
}


def test_in_room_l_shape():
    assert geom.in_room(FP["rooms"][0], 50, 150)
    assert not geom.in_room(FP["rooms"][0], 150, 150)  # 切掉的那一角
    assert geom.room_at(FP, 150, 150) is None
    assert geom.room_at(FP, 250, 150)["name"] == "右"


def test_walls_crossed_door_does_not_count():
    assert geom.walls_crossed(FP, 50, 150, 280, 150) == 2
    assert geom.walls_crossed(FP, 50, 50, 230, 50) == 0  # 從門口穿過去
    assert geom.walls_crossed(FP, 50, 50, 280, 50) == 1
    assert geom.walls_crossed({}, 0, 0, 100, 100) == 0


def test_rooms_along():
    assert geom.rooms_along(FP, 50, 50, 280, 50) == ["L 房", "右"]
    assert geom.rooms_along(FP, 50, 150, 50, 10) == ["L 房"]


def test_walls_crossed_low_wall_does_not_count():
    fp = {"walls": [{"id": "w1", "x1": 100, "y1": 0, "x2": 100, "y2": 200, "h": 0.9}, {"id": "w2", "x1": 200, "y1": 0, "x2": 200, "y2": 200, "h": 1.5}]}
    assert geom.walls_crossed(fp, 50, 50, 250, 50) == 1  # 90 公分的女兒牆不擋訊號；150 公分的算


def test_door_opens_overlapping_wall_too():
    # 兩道牆疊在同一條線上，門只掛在短的那道：從門口穿過去，兩道都不算
    fp = {"walls": [{"id": "a", "x1": 477, "y1": 200, "x2": 477, "y2": 310}, {"id": "b", "x1": 479, "y1": 230, "x2": 479, "y2": 298}],
          "doors": [{"id": "d", "wall": "b", "t": 0.5, "w": 60}]}
    assert geom.walls_crossed(fp, 400, 264, 550, 264) == 0
    assert geom.walls_crossed(fp, 400, 215, 550, 215) == 1  # 門口以外：只有長的那道
    assert geom.walls_crossed(fp, 400, 231, 550, 231) == 2  # 短牆上門旁邊那一小段（門口是 234～294）：兩道都在


def test_door_near_wall_end_is_pushed_in():
    # 門放在很靠近牆的一頭：整扇門推回牆上，開口是 0～67，不是只剩一半
    fp = {"walls": [{"id": "a", "x1": 100, "y1": 0, "x2": 100, "y2": 68}], "doors": [{"id": "d", "wall": "a", "t": 0.1, "w": 67}]}
    (_, t), = geom.wall_doors(fp, fp["walls"][0])
    assert abs(t * 68 - 33.5) < 0.01
    assert geom.walls_crossed(fp, 90, 60, 110, 60) == 0  # 以前這裡（門的另一半）會算成有牆
