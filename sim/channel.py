"""Linear-light synthetic optical channel simulator for screen-to-camera links."""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class ChannelParams:
    """Parameters for the synthetic screen-to-camera optical channel.

    Attributes:
        tilt_x: Horizontal perspective keystone strength.
        tilt_y: Vertical perspective keystone strength.
        scale: Frame size relative to the output canvas.
        blur_sigma: Gaussian MTF blur standard deviation in camera pixels.
        awgn_sigma: Linear-light additive white Gaussian sensor noise std dev.
        ambient_offset: Linear-light raised black floor from ambient reflections.
        glare_amp: Peak amplitude of an optional 2D Gaussian specular glare.
        yuv420: Whether to simulate YUV420/I420 chroma subsampling roundtrip.
        tear_row: Normalized y in (0, 1) where rolling shutter switches to tx_bgr_next.
        seed: Random seed for AWGN and glare placement.
    """

    tilt_x: float = 0.0
    tilt_y: float = 0.0
    scale: float = 0.85
    blur_sigma: float = 0.6
    awgn_sigma: float = 0.015
    ambient_offset: float = 0.02
    glare_amp: float = 0.0
    yuv420: bool = False
    tear_row: float | None = None
    seed: int = 42


def srgb_to_linear(img: np.ndarray) -> np.ndarray:
    """Convert sRGB values in [0, 1] to linear light via the IEC 61966-2-1 EOTF."""
    x = np.clip(img, 0.0, 1.0).astype(np.float32, copy=False)
    return np.where(
        x <= 0.04045,
        x / 12.92,
        np.power((x + 0.055) / 1.055, 2.4),
    ).astype(np.float32, copy=False)


def linear_to_srgb(img: np.ndarray) -> np.ndarray:
    """Convert linear-light values in [0, 1] to sRGB via the IEC 61966-2-1 OETF."""
    x = np.clip(img, 0.0, 1.0).astype(np.float32, copy=False)
    return np.where(
        x <= 0.0031308,
        12.92 * x,
        1.055 * np.power(x, 1.0 / 2.4) - 0.055,
    ).astype(np.float32, copy=False)


def _to_linear_float(bgr: np.ndarray) -> np.ndarray:
    """Convert a uint8 or [0, 1] float BGR image to linear-light float32."""
    if bgr.ndim != 3 or bgr.shape[2] != 3:
        raise ValueError(f"Expected (H, W, 3) BGR image, got shape {bgr.shape}.")
    if np.issubdtype(bgr.dtype, np.integer):
        srgb = bgr.astype(np.float32) / 255.0
    else:
        srgb = np.clip(bgr.astype(np.float32, copy=False), 0.0, 1.0)
    return srgb_to_linear(srgb)


def _build_homography(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    params: ChannelParams,
) -> np.ndarray:
    """Build a 3x3 perspective homography mapping the TX frame into the canvas."""
    src_pts = np.array(
        [
            [0.0, 0.0],
            [src_w - 1.0, 0.0],
            [src_w - 1.0, src_h - 1.0],
            [0.0, src_h - 1.0],
        ],
        dtype=np.float32,
    )

    cx = out_w * 0.5
    cy = out_h * 0.5
    hw = 0.5 * params.scale * out_w
    hh = 0.5 * params.scale * out_h

    sx = params.tilt_x * 0.25
    sy = params.tilt_y * 0.25

    dst_pts = np.array(
        [
            [cx - hw * (1.0 - sy), cy - hh * (1.0 - sx)],
            [cx + hw * (1.0 - sy), cy - hh * (1.0 + sx)],
            [cx + hw * (1.0 + sy), cy + hh * (1.0 + sx)],
            [cx - hw * (1.0 + sy), cy + hh * (1.0 - sx)],
        ],
        dtype=np.float32,
    )
    return cv2.getPerspectiveTransform(src_pts, dst_pts)


def simulate_channel(
    tx_bgr: np.ndarray,
    params: ChannelParams,
    tx_bgr_next: np.ndarray | None = None,
) -> np.ndarray:
    """Simulate a linear-light screen-to-camera optical channel.

    Args:
        tx_bgr: Transmitted BGR image (uint8 or float in [0, 1]).
        params: Optical channel degradation parameters.
        tx_bgr_next: Optional next frame for rolling-shutter tear simulation.

    Returns:
        Simulated received uint8 BGR image on a 1.25x neutral-gray canvas.
    """
    tx_lin = _to_linear_float(tx_bgr)
    h, w, _ = tx_lin.shape

    if params.tear_row is not None and tx_bgr_next is not None:
        if not (0.0 < params.tear_row < 1.0):
            raise ValueError(
                f"tear_row must be in (0, 1), got {params.tear_row}."
            )
        if tx_bgr_next.shape != tx_bgr.shape:
            raise ValueError(
                f"tx_bgr_next shape {tx_bgr_next.shape} does not match tx_bgr {tx_bgr.shape}."
            )
        tx_next_lin = _to_linear_float(tx_bgr_next)
        split_row = max(1, min(h - 1, int(round(params.tear_row * h))))
        tx_lin = tx_lin.copy()
        tx_lin[split_row:, :, :] = tx_next_lin[split_row:, :, :]

    # Output canvas is 1.25x frame size, rounded to even dimensions for YUV_I420.
    out_w = (int(round(w * 1.25)) + 1) & ~1
    out_h = (int(round(h * 1.25)) + 1) & ~1

    homography = _build_homography(w, h, out_w, out_h, params)
    neutral_gray_lin = float(srgb_to_linear(np.array(0.5, dtype=np.float32)))

    warped = cv2.warpPerspective(
        tx_lin,
        homography,
        (out_w, out_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(neutral_gray_lin, neutral_gray_lin, neutral_gray_lin),
    )

    if params.blur_sigma > 0.0:
        warped = cv2.GaussianBlur(
            warped,
            ksize=(0, 0),
            sigmaX=params.blur_sigma,
            sigmaY=params.blur_sigma,
            borderType=cv2.BORDER_REPLICATE,
        )

    rx_lin = warped + np.float32(params.ambient_offset)
    rng = np.random.default_rng(params.seed)

    if params.glare_amp > 0.0:
        gx = float(rng.uniform(0.3 * out_w, 0.7 * out_w))
        gy = float(rng.uniform(0.3 * out_h, 0.7 * out_h))
        sigma_g = 0.15 * float(min(out_w, out_h))
        yy, xx = np.mgrid[0:out_h, 0:out_w].astype(np.float32)
        glare = np.float32(params.glare_amp) * np.exp(
            -((xx - gx) ** 2 + (yy - gy) ** 2) / (2.0 * sigma_g * sigma_g)
        )
        rx_lin = rx_lin + glare[:, :, None]

    if params.awgn_sigma > 0.0:
        noise = rng.normal(0.0, params.awgn_sigma, size=rx_lin.shape).astype(np.float32)
        rx_lin = rx_lin + noise

    rx_srgb = linear_to_srgb(np.clip(rx_lin, 0.0, 1.0))
    rx_bgr = np.clip(np.rint(rx_srgb * 255.0), 0, 255).astype(np.uint8)

    if params.yuv420:
        yuv = cv2.cvtColor(rx_bgr, cv2.COLOR_BGR2YUV_I420)
        rx_bgr = cv2.cvtColor(yuv, cv2.COLOR_YUV2BGR_I420)

    return rx_bgr
