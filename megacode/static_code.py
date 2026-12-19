"""Static CMYK MegaCode: single-frame self-contained 2D CMYK barcode codec.

Encodes a self-contained packet (magic header, zstd compression flag, length,
CRC-32, UTF-8 filename, and payload) into a 4-color CMYK grid (2 bits/cell)
protected by systematic LDPC FEC and 2D bit interleaving, framed with 4 corner
finder patterns and 4 top-bar CMYK calibration patches.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

import cv2
import numpy as np
import zstandard

from megacode import fec
from megacode.framing import _draw_finder_square, _find_corner_finders, _order_quad_points

_MAGIC = b"MGCS"
_HEADER_FMT = ">4sBIIB"
_HEADER_SIZE = struct.calcsize(_HEADER_FMT)  # 14 bytes
_SUPPORTED_GRID_SIZES = (128, 160, 192, 256)
_PATCH_HEIGHT_PX = 20

# CMYK palette in BGR uint8: 00->Black, 01->Cyan, 10->Magenta, 11->Yellow
CMYK_PALETTE_BGR = np.array(
    [
        [0, 0, 0],
        [255, 255, 0],
        [255, 0, 255],
        [0, 255, 255],
    ],
    dtype=np.uint8,
)

# 8-color RGB cube palette in BGR uint8 for (b0, b1, b2), idx = (b0 << 2) | (b1 << 1) | b2
RGB8_PALETTE_BGR = np.array(
    [
        [0, 0, 0],        # 0 (000): Black
        [255, 0, 0],      # 1 (001): Blue
        [0, 255, 0],      # 2 (010): Green
        [255, 255, 0],    # 3 (011): Cyan
        [0, 0, 255],      # 4 (100): Red
        [255, 0, 255],    # 5 (101): Magenta
        [0, 255, 255],    # 6 (110): Yellow
        [255, 255, 255],  # 7 (111): White
    ],
    dtype=np.uint8,
)


@dataclass(frozen=True)
class StaticConfig:
    """Configuration for Static CMYK MegaCode frame layout and capacity.

    Attributes:
        grid_size: Number of CMYK cells per side (``128``, ``160``, ``192``, or ``256``).
        cell_px: Pixel width/height of each CMYK cell.
        anchor_px: Pixel width/height of each corner finder square.
        anchor_gap_px: Quiet-zone gap between corner finders and payload/patches.
        margin_px: Outer white quiet-zone margin around the frame.
        num_colors: Palette size (``4`` for CMYK, ``8`` for RGB cube).
        alignment_step: Grid-cell spacing for internal 5x5 alignment markers
            (``0`` disables internal markers).
        ecc_rate: Named LDPC error-correction profile (``"high"``, ``"balanced"``,
            or ``"rugged"``).
    """

    grid_size: int = 128
    cell_px: int = 4
    anchor_px: int = 42
    anchor_gap_px: int = 8
    margin_px: int = 16
    num_colors: int = 4
    alignment_step: int = 0
    ecc_rate: str = "high"

    def __post_init__(self) -> None:
        if self.grid_size not in _SUPPORTED_GRID_SIZES:
            raise ValueError(
                f"grid_size must be one of {_SUPPORTED_GRID_SIZES}, got {self.grid_size}."
            )
        if self.num_colors not in (4, 8):
            raise ValueError(f"num_colors must be 4 or 8, got {self.num_colors}.")
        if self.alignment_step < 0:
            raise ValueError(f"alignment_step must be >= 0, got {self.alignment_step}.")
        if self.ecc_rate not in fec.LDPC_RATE_PARAMS:
            raise ValueError(
                f"ecc_rate must be one of {tuple(fec.LDPC_RATE_PARAMS)}, got {self.ecc_rate!r}."
            )
        if self.cell_px <= 0 or self.anchor_px <= 0 or self.anchor_gap_px < 0 or self.margin_px < 0:
            raise ValueError("Invalid non-positive layout dimensions in StaticConfig.")

    @property
    def bits_per_cell(self) -> int:
        """Number of bits encoded per grid cell (2 for CMYK, 3 for 8-color RGB cube)."""
        if self.num_colors == 4:
            return 2
        if self.num_colors == 8:
            return 3
        raise ValueError(f"num_colors must be 4 or 8, got {self.num_colors}.")

    @property
    def payload_px(self) -> int:
        """Pixel width/height of the square CMYK payload grid."""
        return self.grid_size * self.cell_px

    @property
    def frame_size(self) -> int:
        """Total square frame width/height in pixels."""
        return (
            2 * self.margin_px
            + 2 * self.anchor_px
            + 2 * self.anchor_gap_px
            + self.payload_px
        )

    @property
    def total_bits(self) -> int:
        """Total raw bit capacity of the grid."""
        if self.alignment_step <= 0:
            return self.grid_size * self.grid_size * self.bits_per_cell
        return int(_data_cell_mask(self).sum()) * self.bits_per_cell

    @property
    def num_cw(self) -> int:
        """Number of LDPC codewords fitting in the CMYK grid."""
        ldpc_n, _ = fec.LDPC_RATE_PARAMS[self.ecc_rate]
        return self.total_bits // ldpc_n

    @property
    def max_bytes(self) -> int:
        """Maximum packet size in bytes (including the 14-byte header and filename)."""
        _, ldpc_k = fec.LDPC_RATE_PARAMS[self.ecc_rate]
        return (self.num_cw * ldpc_k) // 8


def _alignment_centers(cfg: StaticConfig) -> list[tuple[int, int]]:
    """Return ``(r, c)`` grid coordinates of internal alignment marker centers."""
    if cfg.alignment_step <= 0:
        return []
    coords = range(cfg.alignment_step, cfg.grid_size, cfg.alignment_step)
    return [(r, c) for r in coords for c in coords]


def _data_cell_mask(cfg: StaticConfig) -> np.ndarray:
    """Return boolean ``(grid_size, grid_size)`` mask where ``True`` marks data cells."""
    mask = np.ones((cfg.grid_size, cfg.grid_size), dtype=bool)
    for r, c in _alignment_centers(cfg):
        r0 = max(0, r - 2)
        r1 = min(cfg.grid_size, r + 3)
        c0 = max(0, c - 2)
        c1 = min(cfg.grid_size, c + 3)
        mask[r0:r1, c0:c1] = False
    return mask


def _calibration_patch_bounds(cfg: StaticConfig) -> list[tuple[int, int, int, int]]:
    """Return ``(x0, x1, y0, y1)`` pixel bounds for the top-bar calibration patches."""
    return _side_calibration_patch_bounds(cfg)["top"]


def _side_calibration_patch_bounds(
    cfg: StaticConfig,
) -> dict[str, list[tuple[int, int, int, int]]]:
    """Return ``(x0, x1, y0, y1)`` pixel bounds for calibration patches on all 4 sides."""
    n = cfg.num_colors
    gap = 8 if n == 4 else 4
    p_start = cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px
    span = cfg.payload_px
    avail = span - (n - 1) * gap
    patch_len = avail // n
    rem = avail - n * patch_len
    offset = p_start + rem // 2

    thick = min(_PATCH_HEIGHT_PX, cfg.anchor_px)
    near0 = cfg.margin_px + (cfg.anchor_px - thick) // 2
    near1 = near0 + thick
    far0 = cfg.frame_size - cfg.margin_px - cfg.anchor_px + (cfg.anchor_px - thick) // 2
    far1 = far0 + thick

    top: list[tuple[int, int, int, int]] = []
    bottom: list[tuple[int, int, int, int]] = []
    left: list[tuple[int, int, int, int]] = []
    right: list[tuple[int, int, int, int]] = []

    cur = offset
    for _ in range(n):
        top.append((cur, cur + patch_len, near0, near1))
        bottom.append((cur, cur + patch_len, far0, far1))
        left.append((near0, near1, cur, cur + patch_len))
        right.append((far0, far1, cur, cur + patch_len))
        cur += patch_len + gap

    return {"top": top, "bottom": bottom, "left": left, "right": right}


def encode_static(
    data: bytes,
    filename: str = "payload.bin",
    cfg: StaticConfig | None = None,
) -> np.ndarray:
    """Encode ``data`` and ``filename`` into a Static CMYK MegaCode BGR frame.

    Args:
        data: Raw payload bytes to encode.
        filename: UTF-8 filename embedded in the self-contained header.
        cfg: Frame layout configuration (defaults to ``StaticConfig()``).

    Returns:
        BGR ``uint8`` image of shape ``(cfg.frame_size, cfg.frame_size, 3)``.

    Raises:
        ValueError: If ``filename`` exceeds 255 UTF-8 bytes or the packet exceeds
            ``cfg.max_bytes``.
    """
    if cfg is None:
        cfg = StaticConfig()

    name_bytes = filename.encode("utf-8")
    if len(name_bytes) > 255:
        raise ValueError(f"UTF-8 filename length ({len(name_bytes)}) exceeds 255 bytes.")

    compressed = zstandard.ZstdCompressor(level=3).compress(data)
    if len(compressed) < len(data):
        payload = compressed
        flags = 1
    else:
        payload = data
        flags = 0

    raw_crc32 = zlib.crc32(data) & 0xFFFFFFFF
    header = struct.pack(
        _HEADER_FMT,
        _MAGIC,
        flags,
        len(payload),
        raw_crc32,
        len(name_bytes),
    )
    packet = header + name_bytes + payload

    if len(packet) > cfg.max_bytes:
        raise ValueError(
            f"Packet size ({len(packet)} bytes) exceeds capacity ({cfg.max_bytes} bytes) "
            f"for grid_size={cfg.grid_size}."
        )

    # Pack packet bits -> zero-pad to LDPC info bits -> encode -> interleave -> pad to grid
    codec = fec.get_ldpc_codec(cfg.ecc_rate)
    pkt_bits = np.unpackbits(np.frombuffer(packet, dtype=np.uint8))
    info_bits = np.zeros(cfg.num_cw * codec.k, dtype=np.uint8)
    info_bits[: pkt_bits.size] = pkt_bits

    cw_bits = codec.encode(info_bits)
    interleaved = fec.interleave_bits(cw_bits)

    grid_bits = np.zeros(cfg.total_bits, dtype=np.uint8)
    grid_bits[: interleaved.size] = interleaved

    grouped = grid_bits.reshape(-1, cfg.bits_per_cell)
    if cfg.num_colors == 4:
        symbols = (grouped[:, 0] << 1) | grouped[:, 1]
        palette = CMYK_PALETTE_BGR
    else:
        symbols = (grouped[:, 0] << 2) | (grouped[:, 1] << 1) | grouped[:, 2]
        palette = RGB8_PALETTE_BGR

    if cfg.alignment_step <= 0:
        cells_bgr = palette[symbols].reshape(cfg.grid_size, cfg.grid_size, 3)
    else:
        mask = _data_cell_mask(cfg)
        cells_bgr = np.zeros((cfg.grid_size, cfg.grid_size, 3), dtype=np.uint8)
        cells_bgr[mask] = palette[symbols]
        yellow_idx = 3 if cfg.num_colors == 4 else 6
        yellow_bgr = palette[yellow_idx]
        black_bgr = palette[0]
        for r, c in _alignment_centers(cfg):
            r0 = max(0, r - 2)
            r1 = min(cfg.grid_size, r + 3)
            c0 = max(0, c - 2)
            c1 = min(cfg.grid_size, c + 3)
            cells_bgr[r0:r1, c0:c1] = black_bgr
            ir0 = max(0, r - 1)
            ir1 = min(cfg.grid_size, r + 2)
            ic0 = max(0, c - 1)
            ic1 = min(cfg.grid_size, c + 2)
            cells_bgr[ir0:ir1, ic0:ic1] = yellow_bgr
            cells_bgr[r, c] = black_bgr

    # Render frame
    size = cfg.frame_size
    canvas = np.full((size, size, 3), 255, dtype=np.uint8)

    m = cfg.margin_px
    a = cfg.anchor_px
    far = size - m - a
    _draw_finder_square(canvas, m, m, a)
    _draw_finder_square(canvas, far, m, a)
    _draw_finder_square(canvas, far, far, a)
    _draw_finder_square(canvas, m, far, a)

    for bounds in _side_calibration_patch_bounds(cfg).values():
        for idx, (x0, x1, y0, y1) in enumerate(bounds):
            canvas[y0:y1, x0:x1] = palette[idx]

    p0 = m + a + cfg.anchor_gap_px
    p1 = p0 + cfg.payload_px
    canvas[p0:p1, p0:p1] = cv2.resize(
        cells_bgr,
        (cfg.payload_px, cfg.payload_px),
        interpolation=cv2.INTER_NEAREST,
    )
    return canvas


def _rectify_frame(bgr: np.ndarray, cfg: StaticConfig) -> np.ndarray | None:
    """Locate 4 corner finders, refine subpixel corners, and warp to canonical frame."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    finders = _find_corner_finders(gray)
    if len(finders) < 4:
        return None

    top4 = finders[:4]
    centers = np.array([f[1] for f in top4], dtype=np.float32)
    ordered_centers = _order_quad_points(centers)

    ordered_finders: list[np.ndarray] = []
    used: set[int] = set()
    for target_c in ordered_centers:
        best_idx = min(
            (i for i in range(4) if i not in used),
            key=lambda i: float(np.linalg.norm(top4[i][1] - target_c)),
        )
        used.add(best_idx)
        ordered_finders.append(top4[best_idx][2])

    src_pts = np.vstack(ordered_finders).astype(np.float32).reshape(-1, 1, 2)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.01)
    cv2.cornerSubPix(gray, src_pts, (5, 5), (-1, -1), criteria)
    src_pts = src_pts.reshape(16, 2)

    m = float(cfg.margin_px)
    a = float(cfg.anchor_px)
    far = float(cfg.frame_size - cfg.margin_px - cfg.anchor_px)
    dst_list: list[list[float]] = []
    for ax, ay in ((m, m), (far, m), (far, far), (m, far)):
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
        return None

    return cv2.warpPerspective(
        bgr,
        homography,
        (cfg.frame_size, cfg.frame_size),
        flags=cv2.INTER_LINEAR,
    )


def _measure_calibration(
    warped_bgr: np.ndarray, cfg: StaticConfig
) -> tuple[dict[str, np.ndarray], np.ndarray, float]:
    """Measure per-side BGR centroids, mean centroids, and noise variance from all 4 bars."""
    side_bounds = _side_calibration_patch_bounds(cfg)
    side_centroids: dict[str, np.ndarray] = {}
    patch_vars: list[float] = []

    for side, bounds in side_bounds.items():
        c_arr = np.empty((cfg.num_colors, 3), dtype=np.float32)
        for idx, (x0, x1, y0, y1) in enumerate(bounds):
            roi = warped_bgr[y0:y1, x0:x1]
            h, w, _ = roi.shape
            pad_y = max(1, h // 4)
            pad_x = max(1, w // 4)
            core = roi[pad_y : h - pad_y, pad_x : w - pad_x]
            if core.size == 0:
                core = roi
            core_f = core.astype(np.float32)
            c_arr[idx] = core_f.mean(axis=(0, 1), dtype=np.float32)
            if core_f.shape[0] * core_f.shape[1] >= 4:
                patch_vars.append(float(core_f.var(axis=(0, 1)).sum()))
        side_centroids[side] = c_arr

    mean_centroids = (
        side_centroids["top"]
        + side_centroids["bottom"]
        + side_centroids["left"]
        + side_centroids["right"]
    ) * np.float32(0.25)
    sigma2 = float(np.median(patch_vars)) if patch_vars else 1250.0
    sigma2 = float(np.clip(sigma2, 1250.0, 20000.0))
    return side_centroids, mean_centroids, sigma2


def _interpolate_cell_centroids(
    side_centroids: dict[str, np.ndarray], cfg: StaticConfig
) -> np.ndarray:
    """Interpolate ``(num_data_cells, num_colors, 3)`` BGR centroids from 4 side bars."""
    g = cfg.grid_size
    coords = np.linspace(0.0, 1.0, g, dtype=np.float32)
    uu, vv = np.meshgrid(coords, coords)
    if cfg.alignment_step > 0:
        mask = _data_cell_mask(cfg)
        u = uu[mask]
        v = vv[mask]
    else:
        u = uu.ravel()
        v = vv.ravel()

    center = (
        side_centroids["top"]
        + side_centroids["bottom"]
        + side_centroids["left"]
        + side_centroids["right"]
    ) * np.float32(0.25)
    gx = side_centroids["right"] - side_centroids["left"]
    gy = side_centroids["bottom"] - side_centroids["top"]

    local = (
        center[None, :, :]
        + (u - np.float32(0.5))[:, None, None] * gx[None, :, :]
        + (v - np.float32(0.5))[:, None, None] * gy[None, :, :]
    )
    return np.clip(local, 0.0, 255.0).astype(np.float32)


def _measure_centroids(warped_bgr: np.ndarray, cfg: StaticConfig) -> np.ndarray:
    """Measure ``(num_colors, 3)`` float32 BGR centroids averaged across all 4 bars."""
    _, mean_centroids, _ = _measure_calibration(warped_bgr, cfg)
    return mean_centroids


def _sample_aligned_cells(
    warped: np.ndarray,
    centroids: np.ndarray,
    cfg: StaticConfig,
) -> np.ndarray:
    """Refine local alignment using internal 5x5 markers and sample data cells."""
    c = cfg.cell_px
    g = cfg.grid_size
    p0 = cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px

    inner_coords = list(range(cfg.alignment_step, g, cfg.alignment_step))
    coords_1d = [0, *inner_coords, g]
    k = len(inner_coords)

    yellow_idx = 3 if cfg.num_colors == 4 else 6
    tmpl = np.empty((5 * c, 5 * c, 3), dtype=np.float32)
    tmpl[:, :] = centroids[0]
    tmpl[c : 4 * c, c : 4 * c] = centroids[yellow_idx]
    tmpl[2 * c : 3 * c, 2 * c : 3 * c] = centroids[0]

    search_r = max(2, int(np.ceil(1.5 * c)))
    dx_grid = np.zeros((k + 2, k + 2), dtype=np.float32)
    dy_grid = np.zeros((k + 2, k + 2), dtype=np.float32)
    warped_f = warped.astype(np.float32)

    for i, ar in enumerate(inner_coords, start=1):
        for j, ac in enumerate(inner_coords, start=1):
            x0_m = p0 + (ac - 2) * c
            y0_m = p0 + (ar - 2) * c
            rx0 = max(0, x0_m - search_r)
            ry0 = max(0, y0_m - search_r)
            rx1 = min(warped.shape[1], x0_m + 5 * c + search_r)
            ry1 = min(warped.shape[0], y0_m + 5 * c + search_r)
            roi = warped_f[ry0:ry1, rx0:rx1]
            if roi.shape[0] < 5 * c or roi.shape[1] < 5 * c:
                continue

            res = cv2.matchTemplate(roi, tmpl, cv2.TM_CCOEFF_NORMED)
            iy, ix = np.unravel_index(int(np.argmax(res)), res.shape)

            dx_sub = 0.0
            if 0 < ix < res.shape[1] - 1:
                denom = float(res[iy, ix - 1] - 2.0 * res[iy, ix] + res[iy, ix + 1])
                if denom < -1e-6:
                    dx_sub = float(
                        np.clip(0.5 * (res[iy, ix - 1] - res[iy, ix + 1]) / denom, -0.5, 0.5)
                    )
            dy_sub = 0.0
            if 0 < iy < res.shape[0] - 1:
                denom = float(res[iy - 1, ix] - 2.0 * res[iy, ix] + res[iy + 1, ix])
                if denom < -1e-6:
                    dy_sub = float(
                        np.clip(0.5 * (res[iy - 1, ix] - res[iy + 1, ix]) / denom, -0.5, 0.5)
                    )

            dx_grid[i, j] = float(rx0 + ix - x0_m) + dx_sub
            dy_grid[i, j] = float(ry0 + iy - y0_m) + dy_sub

    node_coords = np.array(coords_1d, dtype=np.float32)
    u = np.arange(g, dtype=np.float32)
    idx = np.clip(np.searchsorted(node_coords, u, side="right") - 1, 0, k)
    t = (u - node_coords[idx]) / (node_coords[idx + 1] - node_coords[idx])

    w00 = (1.0 - t)[:, None] * (1.0 - t)[None, :]
    w01 = (1.0 - t)[:, None] * t[None, :]
    w10 = t[:, None] * (1.0 - t)[None, :]
    w11 = t[:, None] * t[None, :]

    dx_cells = (
        w00 * dx_grid[idx[:, None], idx[None, :]]
        + w01 * dx_grid[idx[:, None], idx[None, :] + 1]
        + w10 * dx_grid[idx[:, None] + 1, idx[None, :]]
        + w11 * dx_grid[idx[:, None] + 1, idx[None, :] + 1]
    )
    dy_cells = (
        w00 * dy_grid[idx[:, None], idx[None, :]]
        + w01 * dy_grid[idx[:, None], idx[None, :] + 1]
        + w10 * dy_grid[idx[:, None] + 1, idx[None, :]]
        + w11 * dy_grid[idx[:, None] + 1, idx[None, :] + 1]
    )

    base = p0 + (u + 0.5) * c - 0.5
    if c >= 4:
        lo = c // 4
        hi = c - lo
        offsets = np.arange(lo, hi, dtype=np.float32) - (c - 1) * 0.5
        acc = np.zeros((g, g, 3), dtype=np.float32)
        for oy in offsets:
            for ox in offsets:
                acc += cv2.remap(
                    warped_f,
                    (base[None, :] + dx_cells + ox).astype(np.float32),
                    (base[:, None] + dy_cells + oy).astype(np.float32),
                    interpolation=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )
        sampled = acc / float(len(offsets) * len(offsets))
    else:
        sampled = cv2.remap(
            warped_f,
            (base[None, :] + dx_cells).astype(np.float32),
            (base[:, None] + dy_cells).astype(np.float32),
            interpolation=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )

    mask = _data_cell_mask(cfg)
    return sampled[mask].astype(np.float32)


def decode_static(
    bgr: np.ndarray,
    cfg: StaticConfig | None = None,
) -> tuple[str, bytes] | None:
    """Decode a captured Static CMYK MegaCode BGR image.

    Args:
        bgr: Captured BGR ``uint8`` image.
        cfg: Frame layout configuration (defaults to ``StaticConfig()``).

    Returns:
        ``(filename, data)`` if localization, LDPC decoding, decompression, and
        CRC-32 verification succeed; otherwise ``None``.
    """
    if cfg is None:
        cfg = StaticConfig()
    if bgr.ndim != 3 or bgr.shape[2] != 3:
        raise ValueError(f"Expected BGR image (H, W, 3), got shape {bgr.shape}.")

    warped = _rectify_frame(bgr, cfg)
    if warped is None:
        return None

    side_centroids, mean_centroids, sigma2 = _measure_calibration(warped, cfg)

    if cfg.alignment_step > 0:
        cell_bgr = _sample_aligned_cells(warped, mean_centroids, cfg)
    else:
        p0 = cfg.margin_px + cfg.anchor_px + cfg.anchor_gap_px
        p1 = p0 + cfg.payload_px
        payload_bgr = warped[p0:p1, p0:p1]

        c = cfg.cell_px
        g = cfg.grid_size
        cells = payload_bgr.reshape(g, c, g, c, 3)
        if c >= 4:
            lo = c // 4
            hi = c - lo
            cells = cells[:, lo:hi, :, lo:hi, :]
        elif c == 3:
            cells = cells[:, 1:2, :, 1:2, :]
        cell_bgr = cells.mean(axis=(1, 3), dtype=np.float32).reshape(-1, 3)

    # Squared Euclidean distance to locally interpolated palette centroids
    local_centroids = _interpolate_cell_centroids(side_centroids, cfg)
    inv_var = np.float32(1.0 / (2.0 * sigma2))
    codec = fec.get_ldpc_codec(cfg.ecc_rate)
    cw_total_bits = cfg.num_cw * codec.n

    def _decode_cells(cells_flat: np.ndarray) -> tuple[str, bytes] | None:
        diff = cells_flat[:, None, :] - local_centroids
        d2 = np.sum(diff * diff, axis=2)
        # Soft LLRs scaled by per-shot estimated noise variance: LLR > 0 -> 0, LLR < 0 -> 1
        if cfg.num_colors == 4:
            llr_b0 = (np.minimum(d2[:, 2], d2[:, 3]) - np.minimum(d2[:, 0], d2[:, 1])) * inv_var
            llr_b1 = (np.minimum(d2[:, 1], d2[:, 3]) - np.minimum(d2[:, 0], d2[:, 2])) * inv_var
            llrs = np.stack([llr_b0, llr_b1], axis=1).ravel().astype(np.float32)
        else:
            llr_b0 = (np.min(d2[:, [4, 5, 6, 7]], axis=1) - np.min(d2[:, [0, 1, 2, 3]], axis=1)) * inv_var
            llr_b1 = (np.min(d2[:, [2, 3, 6, 7]], axis=1) - np.min(d2[:, [0, 1, 4, 5]], axis=1)) * inv_var
            llr_b2 = (np.min(d2[:, [1, 3, 5, 7]], axis=1) - np.min(d2[:, [0, 2, 4, 6]], axis=1)) * inv_var
            llrs = np.stack([llr_b0, llr_b1, llr_b2], axis=1).ravel().astype(np.float32)

        deint_llrs = fec.deinterleave_bits(llrs[:cw_total_bits])
        decoded_bits = codec.decode_llr(deint_llrs, max_iter=25)
        raw_bytes = np.packbits(decoded_bits).tobytes()

        if len(raw_bytes) < _HEADER_SIZE:
            return None
        magic, flags, payload_len, raw_crc32, name_len = struct.unpack(
            _HEADER_FMT, raw_bytes[:_HEADER_SIZE]
        )
        if magic != _MAGIC:
            return None

        end = _HEADER_SIZE + name_len + payload_len
        if end > len(raw_bytes):
            return None

        try:
            filename = raw_bytes[_HEADER_SIZE : _HEADER_SIZE + name_len].decode("utf-8")
        except UnicodeDecodeError:
            return None

        payload = raw_bytes[_HEADER_SIZE + name_len : end]
        if flags & 1:
            try:
                out = zstandard.ZstdDecompressor().decompress(payload)
            except zstandard.ZstdError:
                return None
        else:
            out = payload

        if (zlib.crc32(out) & 0xFFFFFFFF) != raw_crc32:
            return None

        return filename, out

    res = _decode_cells(cell_bgr)
    if res is not None:
        return res

    # Fallback: 4-neighbor cross-module interference (CMI) deconvolution
    if cfg.alignment_step <= 0:
        g = cfg.grid_size
        grid = cell_bgr.reshape(g, g, 3)
        pad = np.pad(grid, ((1, 1), (1, 1), (0, 0)), mode="edge")
        nb4 = 0.25 * (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:])
        deconv = np.clip((grid - 0.25 * nb4) / 0.75, 0.0, 255.0).reshape(-1, 3)
        return _decode_cells(deconv)
    return None
