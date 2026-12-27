"""Cartoon-style profile pictures. A drawing made on this computer from a person's own face crop:
smooth flat colours plus dark outlines. Nothing is uploaded and no photo is shown as the profile."""
import cv2
import numpy as np


def cartoonize(bgr, size=240):
    h, w = bgr.shape[:2]
    side = min(h, w)
    y0, x0 = (h - side) // 2, (w - side) // 2
    im = cv2.resize(bgr[y0:y0 + side, x0:x0 + side], (size, size), interpolation=cv2.INTER_AREA)
    small = im
    for _ in range(3):  # smooth skin and hair but keep the edges
        small = cv2.bilateralFilter(small, 9, 40, 9)
    # flat colour regions
    data = small.reshape(-1, 3).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 12, 1.0)
    _, lab, cen = cv2.kmeans(data, 9, None, crit, 2, cv2.KMEANS_PP_CENTERS)
    flat = cen[lab.flatten()].reshape(small.shape).astype(np.uint8)
    flat = cv2.bilateralFilter(flat, 7, 30, 7)
    # outlines
    gray = cv2.medianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), 5)
    edges = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 9, 6)
    edges = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    out = cv2.bitwise_and(flat, edges)
    # a little extra colour so it looks like a drawing
    hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[..., 1] = np.clip(hsv[..., 1] * 1.25, 0, 255); hsv[..., 2] = np.clip(hsv[..., 2] * 1.05, 0, 255)
    return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)


def make_cartoon(crop_path, out_path):
    im = cv2.imread(crop_path)
    if im is None:
        raise ValueError("cannot read face picture")
    cv2.imwrite(out_path, cartoonize(im), [cv2.IMWRITE_JPEG_QUALITY, 92])
