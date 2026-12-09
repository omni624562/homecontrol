from plughub import faces


def test_jpeg_size():
    import cv2
    import numpy as np

    ok, buf = cv2.imencode(".jpg", np.zeros((90, 160, 3), np.uint8))
    assert ok and faces.jpeg_size(buf.tobytes()) == (160, 90)
    assert faces.jpeg_size(b"not a jpeg") is None


def test_face_on_tv_is_skipped_but_person_in_front_is_not():
    size = (1920, 1080)
    tv = [[0.56, 0.30, 0.20, 0.34]]  # 客廳的電視（0～1）
    face = (1250, 450, 60, 70)  # 中心在電視裡
    assert faces.on_screen(face, size, tv)
    assert faces.on_screen(face, size, tv, [[0.6, 0.35, 0.1, 0.25]])  # 電視裡的人：身體框也在電視裡
    assert not faces.on_screen(face, size, tv, [[0.6, 0.35, 0.12, 0.6]])  # 站在電視前面的人：身體伸到地上
    assert not faces.on_screen((200, 300, 60, 70), size, tv)  # 不在電視裡的臉
