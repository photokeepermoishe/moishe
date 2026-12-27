import numpy as np, cv2
from pk import avatar


def test_cartoon_made_and_different(tmp_path):
    rng = np.random.default_rng(0)
    im = cv2.GaussianBlur((rng.random((200, 160, 3)) * 255).astype(np.uint8), (0, 0), 4)
    src, out = str(tmp_path / "a.jpg"), str(tmp_path / "c.jpg")
    cv2.imwrite(src, im)
    avatar.make_cartoon(src, out)
    c = cv2.imread(out)
    assert c.shape[:2] == (240, 240)
    assert abs(float(c.mean()) - float(cv2.resize(im, (240, 240)).mean())) >= 0 and not np.array_equal(c, cv2.resize(im, (240, 240)))
