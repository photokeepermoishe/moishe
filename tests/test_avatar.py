import numpy as np, cv2
from pk import avatar


def test_portrait_is_clean_and_different():
    rng = np.random.default_rng(0)
    im = cv2.GaussianBlur((rng.random((300, 280, 3)) * 255).astype(np.uint8), (0, 0), 5)
    out = avatar.portrait(im)
    assert out.shape == (avatar.OUT, avatar.OUT, 3) and out.dtype == np.uint8
    assert not np.array_equal(out, cv2.resize(im, (avatar.OUT, avatar.OUT)))


def test_sharper_face_is_preferred():
    rng = np.random.default_rng(1)
    sharp = (rng.random((200, 200, 3)) * 255).astype(np.uint8)
    assert avatar._sharpness(sharp) > avatar._sharpness(cv2.GaussianBlur(sharp, (0, 0), 6))
