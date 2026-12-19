"""Frame rendering, sRGB transfer functions, and perspective/torn-frame decoding.

All images produced by :func:`render_frame` and consumed by :func:`decode_frame`
use OpenCV-compatible 3-channel ``uint8`` **BGR** ordering.
"""

from __future__ import annotations

import cv2
import numpy as np

from megacode.config import OFDMConfig

# Maximally separated saturated BGR colors for frame_idx % 3 parity bars:
# 0 -> Blue, 1 -> Green, 2 -> Red.
_PARITY_BGR: tuple[tuple[int, int, int], ...] = (
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
)

_BT709_KR = 0.2126
_BT709_KG = 0.7152
_BT709_KB = 0.0722


def _ycbcr_to_rgb_linear(ycbcr: np.ndarray) -> np.ndarray:
    """Convert linear-light YCbCr (Cb, Cr centered at 0.5) to clipped RGB in [0, 1]."""
    y = ycbcr[..., 0].astype(np.float64)
    cb = ycbcr[..., 1].astype(np.float64) - 0.5
    cr = ycbcr[..., 2].astype(np.float64) - 0.5

    r = y + 2.0 * (1.0 - _BT709_KR) * cr
    b = y + 2.0 * (1.0 - _BT709_KB) * cb
    g = (
        y
        - (2.0 * _BT709_KB * (1.0 - _BT709_KB) / _BT709_KG) * cb
        - (2.0 * _BT709_KR * (1.0 - _BT709_KR) / _BT709_KG) * cr
    )
    return np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0).astype(np.float32)


def _rgb_to_ycbcr_linear(rgb: np.ndarray) -> np.ndarray:
    """Convert linear-light RGB in [0, 1] to YCbCr (Cb, Cr centered at 0.5)."""
    r = rgb[..., 0].astype(np.float64)
    g = rgb[..., 1].astype(np.float64)
    b = rgb[..., 2].astype(np.float64)

    y = _BT709_KR * r + _BT709_KG * g + _BT709_KB * b
    cb = (b - y) / (2.0 * (1.0 - _BT709_KB)) + 0.5
    cr = (r - y) / (2.0 * (1.0 - _BT709_KR)) + 0.5
    return np.clip(np.stack([y, cb, cr], axis=-1), 0.0, 1.0).astype(np.float32)


def linear_to_srgb(x: np.ndarray) -> np.ndarray:
    """Convert linear-light values in ``[0, 1]`` to sRGB (IEC 61966-2-1).

    Args:
        x: Array of linear-light intensities in ``[0, 1]``.

    Returns:
        Array of sRGB values in ``[0, 1]`` with the same shape as ``x``.
    """
    arr = np.asarray(x)
    out_dtype = np.float64 if arr.dtype == np.float64 else np.float32
    lin = np.clip(arr.astype(np.float64), 0.0, 1.0)
    srgb = np.where(
        lin <= 0.0031308,
        12.92 * lin,
        1.055 * np.power(np.maximum(lin, 0.0031308), 1.0 / 2.4) - 0.055,
    )
    return srgb.astype(out_dtype)


def srgb_to_linear(y: np.ndarray) -> np.ndarray:
    """Convert sRGB values in ``[0, 1]`` to linear light (exact IEC 61966-2-1 inverse).

    Args:
        y: Array of sRGB intensities in ``[0, 1]``.

    Returns:
        Array of linear-light values in ``[0, 1]`` with the same shape as ``y``.
    """
    arr = np.asarray(y)
    out_dtype = np.float64 if arr.dtype == np.float64 else np.float32
    srgb = np.clip(arr.astype(np.float64), 0.0, 1.0)
    lin = np.where(
        srgb <= 0.04045,
        srgb / 12.92,
        np.power((srgb + 0.055) / 1.055, 2.4),
    )
    return lin.astype(out_dtype)


def _draw_finder_square(canvas: np.ndarray, x0: int, y0: int, size: int) -> None:
    """Draw a nested 1:1:3:1:1 black-white-black finder pattern at ``(x0, y0)``."""
    # Outer black square
    canvas[y0 : y0 + size, x0 : x0 + size] = (0, 0, 0)
    # Middle white ring (1/7 inset on each side)
    m1 = max(2, round(size / 7.0))
    if 2 * m1 < size:
        canvas[y0 + m1 : y0 + size - m1, x0 + m1 : x0 + size - m1] = (255, 255, 255)
    # Center black square (2/7 inset on each side -> 3/7 width)
    m2 = max(m1 + 2, round(2.0 * size / 7.0))
    if 2 * m2 < size:
        canvas[y0 + m2 : y0 + size - m2, x0 + m2 : x0 + size - m2] = (0, 0, 0)


def _parity_bar_bounds(cfg: OFDMConfig) -> tuple[int, int, int, int, int]:
    """Return ``(x_start, x_end, y_top_start, y_bot_start, bar_h)`` for parity bars."""
    p0 = cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px
    p1 = p0 + cfg.payload_px
    x_start = p0
    x_end = p1

    bar_h = min(cfg.border_px, cfg.anchor_px)
    y_top_start = cfg.margin_px + (cfg.anchor_px - bar_h) // 2
    y_bot_start = cfg.frame_size - cfg.margin_px - cfg.anchor_px + (cfg.anchor_px - bar_h) // 2
    return x_start, x_end, y_top_start, y_bot_start, bar_h


def render_frame(ofdm_block: np.ndarray, frame_idx: int, cfg: OFDMConfig) -> np.ndarray:
    """Render a 2D-OFDM block into a display-ready BGR uint8 frame.

    Args:
        ofdm_block: Linear-light 2D array ``(cfg.padded_size, cfg.padded_size)`` when
            ``cfg.use_chroma=False``, or 3D ``(cfg.padded_size, cfg.padded_size, 3)``
            YCbCr array (Cb/Cr centered at 0.5) when ``cfg.use_chroma=True``.
        frame_idx: Frame index used to color the top/bottom ``frame_idx % 3`` parity bars.
        cfg: Frame and OFDM layout configuration.

    Returns:
        BGR ``uint8`` image of shape ``(cfg.frame_size, cfg.frame_size, 3)``.
    """
    expected = (
        (cfg.padded_size, cfg.padded_size, 3)
        if cfg.use_chroma
        else (cfg.padded_size, cfg.padded_size)
    )
    if ofdm_block.shape != expected:
        raise ValueError(f"Expected ofdm_block shape {expected}, got {ofdm_block.shape}.")

    size = cfg.frame_size
    canvas = np.full((size, size, 3), 255, dtype=np.uint8)

    m = cfg.margin_px
    a = cfg.anchor_px
    far = size - m - a

    # Four corner finder patterns
    _draw_finder_square(canvas, m, m, a)
    _draw_finder_square(canvas, far, m, a)
    _draw_finder_square(canvas, far, far, a)
    _draw_finder_square(canvas, m, far, a)

    # Top and bottom F_n mod 3 color parity bars
    parity_color = _PARITY_BGR[frame_idx % 3]
    x_start, x_end, y_top, y_bot, bar_h = _parity_bar_bounds(cfg)
    if x_end > x_start and bar_h > 0:
        canvas[y_top : y_top + bar_h, x_start:x_end] = parity_color
        canvas[y_bot : y_bot + bar_h, x_start:x_end] = parity_color

    # Convert linear OFDM block -> sRGB uint8 -> nearest-neighbor upsampled payload
    p0 = m + a + cfg.anchor_gap_px
    p1 = p0 + cfg.payload_px
    if cfg.use_chroma:
        rgb_lin = _ycbcr_to_rgb_linear(ofdm_block)
        bgr_lin = rgb_lin[..., ::-1]
        srgb = linear_to_srgb(bgr_lin)
        payload_bgr = np.clip(np.rint(srgb * 255.0), 0, 255).astype(np.uint8)
        payload_up = cv2.resize(
            payload_bgr,
            (cfg.payload_px, cfg.payload_px),
            interpolation=cv2.INTER_NEAREST,
        )
        canvas[p0:p1, p0:p1] = payload_up
    else:
        srgb = linear_to_srgb(ofdm_block)
        payload_gray = np.clip(np.rint(srgb * 255.0), 0, 255).astype(np.uint8)
        payload_up = cv2.resize(
            payload_gray,
            (cfg.payload_px, cfg.payload_px),
            interpolation=cv2.INTER_NEAREST,
        )
        canvas[p0:p1, p0:p1] = cv2.cvtColor(payload_up, cv2.COLOR_GRAY2BGR)
    return canvas


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    """Order 4 2D points as ``[TL, TR, BR, BL]``."""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()  # y - x
    tl = pts[np.argmin(s)]
    br = pts[np.argmax(s)]
    tr = pts[np.argmin(d)]
    bl = pts[np.argmax(d)]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def _contour_center(contour: np.ndarray) -> np.ndarray | None:
    """Compute the centroid of a contour using image moments."""
    mom = cv2.moments(contour)
    if mom["m00"] <= 1e-6:
        return None
    return np.array([mom["m10"] / mom["m00"], mom["m01"] / mom["m00"]], dtype=np.float32)


def _extract_quad_corners(contour: np.ndarray) -> np.ndarray:
    """Extract 4 ordered ``[TL, TR, BR, BL]`` corners from a finder outer contour."""
    peri = cv2.arcLength(contour, True)
    approx = cv2.approxPolyDP(contour, 0.04 * peri, True)
    if len(approx) == 4:
        return _order_quad_points(approx.reshape(4, 2))
    rect = cv2.minAreaRect(contour)
    box = cv2.boxPoints(rect)
    return _order_quad_points(box)


def _find_corner_finders(gray: np.ndarray) -> list[tuple[float, np.ndarray, np.ndarray]]:
    """Locate nested 3-level finder squares in a grayscale image.

    Downscales large frames for fast contour localization, then maps coordinates
    back to full-resolution pixels for subsequent ``cornerSubPix`` refinement.
    Returns a list of ``(area, center_xy, ordered_4_corners)`` sorted by area descending.
    """
    h, w = gray.shape
    max_dim = max(h, w)
    scale = 1.0
    if max_dim > 384:
        scale = 384.0 / float(max_dim)
        work = cv2.resize(
            gray,
            (max(64, int(round(w * scale))), max(64, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = gray

    wh, ww = work.shape
    block_sz = max(11, (min(wh, ww) // 24) | 1)
    binary = cv2.adaptiveThreshold(
        work,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        block_sz,
        5,
    )
    contours, hierarchy = cv2.findContours(binary, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None or len(contours) == 0:
        return []

    hier = hierarchy[0]
    min_area = max(36.0, (min(wh, ww) * 0.015) ** 2)
    inv_scale = 1.0 / scale
    inv_area_scale = inv_scale * inv_scale
    candidates: list[tuple[float, np.ndarray, np.ndarray]] = []

    for idx, c0 in enumerate(contours):
        child1 = int(hier[idx][2])
        if child1 < 0:
            continue
        child2 = int(hier[child1][2])
        if child2 < 0:
            continue

        area0 = cv2.contourArea(c0)
        if area0 < min_area:
            continue

        rect = cv2.minAreaRect(c0)
        rw, rh = rect[1]
        if rw <= 1.0 or rh <= 1.0:
            continue
        aspect = max(rw, rh) / min(rw, rh)
        if aspect > 2.2:
            continue
        if area0 / (rw * rh) < 0.55:
            continue

        c0_center = _contour_center(c0)
        c2_center = _contour_center(contours[child2])
        if c0_center is None or c2_center is None:
            continue

        # Finder rings must be concentric
        if np.linalg.norm(c0_center - c2_center) > 0.25 * max(rw, rh):
            continue

        corners = _extract_quad_corners(c0)
        candidates.append((area0 * inv_area_scale, c0_center * inv_scale, corners * inv_scale))

    # Deduplicate overlapping detections, keeping the largest outer contour
    candidates.sort(key=lambda item: item[0], reverse=True)
    unique: list[tuple[float, np.ndarray, np.ndarray]] = []
    for area, center, corners in candidates:
        radius = 0.5 * np.sqrt(area)
        if all(np.linalg.norm(center - u_center) > radius for _, u_center, _ in unique):
            unique.append((area, center, corners))
    return unique


def _classify_parity_bar(roi_bgr: np.ndarray) -> int:
    """Classify a parity bar ROI into ``{0, 1, 2}`` by dominant B/G/R channel."""
    h, w, _ = roi_bgr.shape
    pad_y = min(2, max(0, (h - 1) // 4))
    pad_x = min(4, max(0, (w - 1) // 8))
    core = roi_bgr[pad_y : h - pad_y, pad_x : w - pad_x]
    if core.size == 0:
        core = roi_bgr
    mean_bgr = core.mean(axis=(0, 1))
    return int(np.argmax(mean_bgr))


def decode_frame(
    captured_bgr: np.ndarray,
    cfg: OFDMConfig,
) -> tuple[np.ndarray | None, int | None, bool]:
    """Localize, perspective-rectify, and decode a captured MegaCode frame.

    Args:
        captured_bgr: Captured BGR ``uint8`` image.
        cfg: Frame and OFDM layout configuration.

    Returns:
        Tuple ``(ofdm_block_linear, parity, is_torn)`` where:
        - ``ofdm_block_linear`` is ``(cfg.padded_size, cfg.padded_size)`` float32 in ``[0, 1]``,
        - ``parity`` is the top parity bar index in ``{0, 1, 2}``,
        - ``is_torn`` is ``True`` if top and bottom parity bars disagree.
        Returns ``(None, None, False)`` if the 4 corner finders cannot be localized.
    """
    if captured_bgr.ndim != 3 or captured_bgr.shape[2] != 3:
        raise ValueError(f"Expected BGR image (H, W, 3), got shape {captured_bgr.shape}.")

    gray = cv2.cvtColor(captured_bgr, cv2.COLOR_BGR2GRAY)
    finders = _find_corner_finders(gray)
    if len(finders) < 4:
        return None, None, False

    # Take the 4 largest valid finder patterns and order them [TL, TR, BR, BL]
    top4 = finders[:4]
    centers = np.array([f[1] for f in top4], dtype=np.float32)
    ordered_centers = _order_quad_points(centers)

    # Match each finder to its ordered [TL, TR, BR, BL] slot
    ordered_finders: list[np.ndarray] = []
    used: set[int] = set()
    for target_c in ordered_centers:
        best_idx = min(
            (i for i in range(4) if i not in used),
            key=lambda i: float(np.linalg.norm(top4[i][1] - target_c)),
        )
        used.add(best_idx)
        ordered_finders.append(top4[best_idx][2])

    # Refine all 16 outer anchor corners to subpixel accuracy
    src_pts = np.vstack(ordered_finders).astype(np.float32).reshape(-1, 1, 2)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.01)
    cv2.cornerSubPix(gray, src_pts, (5, 5), (-1, -1), criteria)
    src_pts = src_pts.reshape(16, 2)

    # Canonical anchor outer-corner coordinates (pixel-edge -0.5 convention matches cornerSubPix)
    m = float(cfg.margin_px)
    a = float(cfg.anchor_px)
    far = float(cfg.frame_size - cfg.margin_px - cfg.anchor_px)
    canonical_anchors = (
        (m, m),
        (far, m),
        (far, far),
        (m, far),
    )
    dst_list: list[list[float]] = []
    for ax, ay in canonical_anchors:
        dst_list.extend(
            [
                [ax - 0.5, ay - 0.5],
                [ax + a - 0.5, ay - 0.5],
                [ax + a - 0.5, ay + a - 0.5],
                [ax - 0.5, ay + a - 0.5],
            ]
        )
    dst_pts = np.array(dst_list, dtype=np.float32)

    homography, _ = cv2.findHomography(src_pts, dst_pts)
    if homography is None:
        return None, None, False

    warped = cv2.warpPerspective(
        captured_bgr,
        homography,
        (cfg.frame_size, cfg.frame_size),
        flags=cv2.INTER_LINEAR,
    )

    # Read top and bottom parity bars
    x_start, x_end, y_top, y_bot, bar_h = _parity_bar_bounds(cfg)
    top_parity = _classify_parity_bar(warped[y_top : y_top + bar_h, x_start:x_end])
    bot_parity = _classify_parity_bar(warped[y_bot : y_bot + bar_h, x_start:x_end])
    is_torn = top_parity != bot_parity

    # Extract payload, invert sRGB to linear light, and downsample cell cores
    p0 = cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px
    p1 = p0 + cfg.payload_px
    payload_bgr = warped[p0:p1, p0:p1]

    c = cfg.cell_px
    n = cfg.padded_size
    if cfg.use_chroma:
        cells = payload_bgr.reshape(n, c, n, c, 3)
        if c >= 4:
            lo = c // 4
            hi = c - lo
            cells = cells[:, lo:hi, :, lo:hi, :]
        elif c == 3:
            cells = cells[:, 1:2, :, 1:2, :]
        block_srgb_bgr = cells.mean(axis=(1, 3), dtype=np.float32) / 255.0
        block_lin_bgr = srgb_to_linear(block_srgb_bgr)
        ofdm_block_linear = _rgb_to_ycbcr_linear(block_lin_bgr[..., ::-1])
    else:
        cells = payload_bgr.reshape(n, c, n, c, 3)
        if c >= 4:
            lo = c // 4
            hi = c - lo
            cells = cells[:, lo:hi, :, lo:hi, :]
        elif c == 3:
            cells = cells[:, 1:2, :, 1:2, :]
        block_srgb = cells.mean(axis=(1, 3, 4), dtype=np.float32) / 255.0
        ofdm_block_linear = srgb_to_linear(block_srgb).astype(np.float32)

    return ofdm_block_linear, top_parity, is_torn
