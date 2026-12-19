# Optical Channel Characterization, Failure Modes, and Benchmark Methodology

An implementation-grade reference for modeling, mitigating, and benchmarking physical-layer impairments in high-density screen-to-camera optical communication links (e.g., PixNet, HiQ, RainBar, `libcimbar`).

---

## 1. Optical MTF (Modulation Transfer Function) & Spatial Blur

A screen-to-camera link is a cascaded electro-optical spatial low-pass filter. High-density data patterns (small tiles, fine color transitions, or high-frequency OFDM subcarriers) are attenuated before reaching the decoder by the product of four transfer functions:

$$\text{MTF}_{\text{sys}}(f_x, f_y) = \text{MTF}_{\text{disp}}(f) \cdot \text{MTF}_{\text{diff}}(f) \cdot \text{MTF}_{\text{defocus}}(f) \cdot \text{MTF}_{\text{sensor}}(f)$$

where $f = \sqrt{f_x^2 + f_y^2}$ is the radial spatial frequency (in cycles/mm on the sensor plane, or cycles/pixel).

### 1.1 Component MTF Models

1. **Display Pixel Aperture ($\text{MTF}_{\text{disp}}$):**
   For a square display pixel of pitch $p_{\text{disp}}$ and fill factor $\alpha_{\text{ff}} \in (0, 1]$, the spatial integration across the pixel aperture yields a sinc roll-off:
   $$\text{MTF}_{\text{disp}}(f_{\text{scr}}) = \left| \operatorname{sinc}\left(\sqrt{\alpha_{\text{ff}}}\, p_{\text{disp}}\, f_{\text{scr}}\right) \right|$$

2. **Diffraction-Limited Lens ($\text{MTF}_{\text{diff}}$):**
   For a circular aperture of f-number $N$ and wavelength $\lambda$ (typically $\lambda \approx 550\text{ nm}$ for green):
   $$\text{MTF}_{\text{diff}}(f) = \frac{2}{\pi} \left[ \arccos\left(\frac{f}{f_c}\right) - \frac{f}{f_c}\sqrt{1 - \left(\frac{f}{f_c}\right)^2} \right], \quad f \le f_c = \frac{1}{\lambda N}$$
   At $N = 1.8$ (typical smartphone wide camera) and $\lambda = 550\text{ nm}$, the optical cutoff is $f_c \approx 1010\text{ lp/mm}$—well above typical sensor Nyquist ($f_{\text{Nyq}} = \frac{1}{2 p_{\text{sens}}} \approx 357\text{ lp/mm}$ for a $1.4\ \mu\text{m}$ pixel), meaning **defocus and motion blur** dominate over diffraction in practice.

3. **Defocus Blur ($\text{MTF}_{\text{defocus}}$, Stokseth Approximation):**
   When the screen is displaced from the focal plane by optical path difference $W_{20}$ (defocus wave aberration), the Stokseth (1969) closed-form approximation models the contrast attenuation and phase reversals:
   $$\text{MTF}_{\text{defocus}}(s) \approx \left(1 - 0.69s + 0.0076s^2 + 0.043s^3\right) \cdot \left| \frac{2 J_1\left( \frac{8\pi W_{20}}{\lambda} s(1 - s/2) \right)}{\frac{8\pi W_{20}}{\lambda} s(1 - s/2)} \right|$$
   where $s = f / f_c$ is the normalized spatial frequency and $J_1(\cdot)$ is the first-order Bessel function of the first kind. For severe defocus ($W_{20} \gg \lambda$), the first zero of $J_1$ occurs at low spatial frequencies, acting as a hard cutoff—and beyond that zero, **contrast reversal** occurs (light/dark patterns invert).
   *Engineering shortcut:* For small-to-moderate defocus without phase reversal, a 2D Gaussian Point Spread Function (PSF) with standard deviation $\sigma_{\text{blur}}$ (in sensor pixels) gives:
   $$\text{MTF}_{\text{gauss}}(f) = \exp\left(-2\pi^2 \sigma_{\text{blur}}^2 f^2\right)$$

4. **Sensor Pixel Aperture ($\text{MTF}_{\text{sensor}}$):**
   $$\text{MTF}_{\text{sensor}}(f) = \left| \operatorname{sinc}(p_{\text{sens}}\, f) \right|$$

---

### 1.2 Distance (20 cm vs. 1 m), Viewing Angle ($0^\circ$ vs. $45^\circ$), and PPI Scaling

Under a pinhole camera model with focal length $f_{\text{lens}}$ and screen-to-camera distance $d \gg f_{\text{lens}}$, the optical magnification is:

$$M(d) = \frac{f_{\text{lens}}}{d - f_{\text{lens}}} \approx \frac{f_{\text{lens}}}{d}$$

A screen pattern with physical spatial frequency $f_{\text{scr}}$ (cycles/mm) projects onto the camera sensor at spatial frequency:

$$f_{\text{sens}}(d, \theta) = \frac{f_{\text{scr}}}{M(d) \cdot \cos\theta} \approx f_{\text{scr}} \cdot \frac{d}{f_{\text{lens}} \cdot \cos\theta}$$

where $\theta$ is the viewing angle relative to the screen normal.

#### Key Scaling Laws
- **Distance ($20\text{ cm} \to 1\text{ m}$):** Increasing $d$ by $5\times$ scales the projected spatial frequency $f_{\text{sens}}$ up by **$5\times$**, shrinking each screen tile's footprint on the sensor by **$5\times$ linearly ($25\times$ in pixel area)**. At $1\text{ m}$, high-density tiles can fall below the sensor Nyquist limit ($< 2\text{ px/tile}$), causing catastrophic inter-symbol interference (ISI) and aliasing.
- **Viewing Angle ($0^\circ \to 45^\circ$):**
  1. **Geometric Foreshortening:** Apparent tile pitch along the tilt axis compresses by $\cos(45^\circ) \approx 0.707$, increasing $f_{\text{sens}}$ by $1/\cos(45^\circ) \approx \mathbf{1.414\times}$ along that axis.
  2. **Depth-of-Field (DoF) Tilt Blur:** Because the screen plane is no longer parallel to the sensor plane, only a narrow strip satisfies focus; the near and far edges experience asymmetric defocus $\sigma_{\text{blur}}(x)$ proportional to $\Delta d = \frac{W_{\text{scr}}}{2}\sin\theta$.
  3. **Radiometric Falloff & LCD Gamma Shift:** Off-axis illumination drops by up to $\cos^4\theta$ (natural vignetting + projected solid angle), and twisted-nematic/VA LCD panels exhibit angle-dependent contrast and chromaticity shifts.
- **Screen PPI:** Higher PPI decreases $p_{\text{disp}} = 25.4 / \text{PPI}\text{ (mm)}$. For a fixed *screen-pixel* tile size (e.g., $8 \times 8$ screen pixels), doubling the screen PPI doubles $f_{\text{scr}}$, cutting the maximum reliable operating distance in half unless the tile size in screen pixels is scaled up proportionally.

#### Worked Example: 220 PPI Laptop Screen $\rightarrow$ Smartphone Camera ($f_{\text{lens}} = 4.2\text{ mm}$, $p_{\text{sens}} = 1.4\ \mu\text{m}$)

Suppose a code uses **$8 \times 8$ screen-pixel tiles** on a 220 PPI display ($p_{\text{disp}} = 0.1155\text{ mm}$, so tile width $w_{\text{tile}} = 0.924\text{ mm}$):

| Operating Point | Magnification $M$ | Projected Tile Width on Sensor | Sensor Pixels / Tile | Nyquist Margin (vs. $2\text{ px}$) | Failure Mode Risk |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **$d = 20\text{ cm}, \theta = 0^\circ$** | $0.0210$ | $19.4\ \mu\text{m}$ | **$13.9\text{ px}$** | $6.95\times$ | Minimal blur; subpixel Moiré possible |
| **$d = 20\text{ cm}, \theta = 45^\circ$** | $0.0210$ | $13.7\ \mu\text{m}$ (tilt axis) | **$9.8\text{ px}$** | $4.90\times$ | Perspective skew + edge defocus |
| **$d = 100\text{ cm}, \theta = 0^\circ$** | $0.0042$ | $3.88\ \mu\text{m}$ | **$2.77\text{ px}$** | $1.39\times$ | Severe MTF attenuation, CMI, Moiré |
| **$d = 100\text{ cm}, \theta = 45^\circ$** | $0.0042$ | $2.74\ \mu\text{m}$ (tilt axis) | **$1.96\text{ px}$** | **$0.98\times$ (Aliased)** | **Below Nyquist — decoding collapses** |

> [!IMPORTANT]
> To operate reliably at $1\text{ m}$ and $45^\circ$, a tile must span at least $4$–$6$ sensor pixels on the foreshortened axis—requiring $\ge 16 \times 16$ to $24 \times 24$ screen pixels per tile on a 220 PPI display (or adaptive tile sizing / OFDM subcarrier loading).

---

## 2. Screen Glare, Moiré Patterns, & Ambient Lighting

### 2.1 Moiré Interference (Display Grid vs. Bayer CFA)

Moiré interference arises when the periodic display pixel/subpixel grid (frequency $\mathbf{f}_{\text{scr, proj}}$) beats against the periodic camera sensor sampling grid ($\mathbf{f}_{\text{sens}}$):

$$\mathbf{f}_{\text{beat}} = \mathbf{f}_{\text{scr, proj}} - k \cdot \mathbf{f}_{\text{sens}}, \quad k \in \mathbb{Z}$$

When $|\mathbf{f}_{\text{beat}}| \ll |\mathbf{f}_{\text{sens}}|$, the high-frequency subpixel grid aliases into low-frequency undulating bands across the decoded barcode.

**Why the Bayer Color Filter Array (CFA) Makes It Worse:**
1. **Per-Channel Sampling Asymmetry:** A standard RGGB Bayer sensor allocates 50% of photosites to Green, 25% to Red, and 25% to Blue. Red and Blue channels are sampled at half the linear spatial frequency of the full sensor grid in each axis.
2. **Chromatic Aliasing (Rainbow Fringes):** Because the display itself uses discrete R, G, B subpixel stripes (or PenTile diamond subpixels), the beat frequency $\mathbf{f}_{\text{beat}}$ differs in phase and magnitude across the R, G, and B Bayer subgrids. Demosaicing interpolates across these mismatched alias bands, producing vivid **magenta/green/cyan rainbow waves** that directly corrupt color constellations ($L^*a^*b^*$ or RGB).

#### Moiré Mitigation Strategies
- **Tile Sizing & Oversampling Margin:** Design tile dimensions so the fundamental tile frequency $f_{\text{tile}}$ sits well below $f_{\text{Nyq}}/2$ (i.e., $\ge 4$–$6$ sensor pixels per tile). When a tile covers $N \times N$ sensor pixels ($N \ge 5$), averaging over the inner core (e.g., center $50\%$ of the tile) integrates out high-frequency subpixel beat oscillations while avoiding Cross-Module Interference (CMI) at tile edges.
- **Slight Optical Defocus / OLPF:** Intentionally defocusing the lens by $\sigma_{\text{blur}} \approx 0.7$–$1.2$ sensor pixels (or using a camera with an Optical Low-Pass Filter) acts as an anti-aliasing pre-filter. It attenuates the display's subpixel grid frequency $f_{\text{subpixel}}$ before Bayer sampling without destroying the lower-frequency tile centers.
- **Spatial Bit Interleaving:** Even with optimal sizing, a specific distance/angle can hit a harmonic resonance. Interleaving coded bits pseudo-randomly across the entire 2D frame (as used in `libcimbar`) converts localized Moiré bands into scattered, independent symbol errors that Reed-Solomon or LDPC decoders easily correct.

---

### 2.2 Specular Reflections, Screen Glare, & Ambient Lighting

Under ambient illumination, the irradiance $I_{\text{cam}}(x,y)$ captured by a camera pixel is the sum of the attenuated display emission, diffuse ambient scatter off the panel, and mirror-like specular glare:

$$I_{\text{cam}}(x,y) = \alpha(\theta)\, I_{\text{screen}}(x,y) + I_{\text{ambient, diffuse}} + I_{\text{specular}}(x,y)$$

#### Impact on Effective Contrast Ratio ($\text{CR}_{\text{eff}}$)
$$\text{CR}_{\text{eff}} = \frac{\alpha\, I_{\text{screen, max}} + I_{\text{ambient}} + I_{\text{specular}}}{\alpha\, I_{\text{screen, min}} + I_{\text{ambient}} + I_{\text{specular}}}$$

1. **Black-Level Lift:** Diffuse ambient light raises $I_{\text{screen, min}}$, compressing dynamic range and shrinking Euclidean distances between color constellation points.
2. **Specular Saturation (Sensor Clipping):** A direct overhead light or window reflection creates a localized hotspot where $I_{\text{specular}} \gg I_{\text{screen, max}}$, driving CMOS pixel wells to full-well saturation ($255$ in 8-bit). In clipped regions, **all channel information is destroyed** ($\text{LLR} \to 0$, pure erasure).

#### Practical Mitigations
- **Hardware / Physical:** Matte anti-glare (AG) screen protectors (diffusing specular spikes into low-gradient diffuse bias) and cross-polarizers (blocking reflected glare while passing polarized LCD light).
- **Pilot / Reference Grid Tracking:** Embed known black, white, and primary color pilot tiles periodically across the frame (e.g., every 8–16 tiles, as in RainBar/HiQ). The decoder interpolates a smooth 2D DC-offset and gain surface $(\hat{I}_{\text{amb}}(x,y), \hat{\alpha}(x,y))$ to normalize local contrast before demapping.
- **Erasure Flagging for Saturated Pixels:** If any RGB channel in a tile's core exceeds a saturation threshold (e.g., $\ge 250 / 255$) or dynamic range collapses below a minimum $\text{CR}_{\text{min}}$, clamp its output LLRs to $0$ (erasure) so the LDPC/Fountain decoder does not receive high-confidence false bits.

---

## 3. Soft-Decision Demapping ($M$-QAM / $L^*a^*b^*$ $\rightarrow$ LLR)

Passing hard-thresholded bits to an LDPC decoder forfeits **2–3 dB of coding gain** compared to soft-decision Log-Likelihood Ratios (LLRs).

### 3.1 Exact MAP and Max-Log-MAP for 2D $M$-QAM (Spatial OFDM / Gray-Coded)

Let transmitted symbol $s \in \mathcal{S}$ ($|\mathcal{S}| = M = 2^m$) carry bit vector $\mathbf{b} = [b_1, \dots, b_m]$, and let the received equalized symbol over complex AWGN ($n \sim \mathcal{CN}(0, N_0)$, where $\sigma^2 = N_0/2$ per real dimension) be $r = s + n$.

Assuming bit `0` maps to positive LLR and bit `1` to negative LLR:

$$\text{LLR}_{\text{exact}}(b_i) = \ln \frac{P(b_i = 0 \mid r)}{P(b_i = 1 \mid r)} = \ln \frac{\sum_{s \in \mathcal{S}_{i,0}} \exp\left(-\frac{|r - s|^2}{N_0}\right)}{\sum_{s \in \mathcal{S}_{i,1}} \exp\left(-\frac{|r - s|^2}{N_0}\right)}$$

where $\mathcal{S}_{i,0}$ and $\mathcal{S}_{i,1}$ are the subsets of constellation points with $b_i = 0$ and $b_i = 1$, respectively.

Applying the Jacobian logarithm approximation $\ln(\sum_k e^{x_k}) \approx \max_k x_k$ yields the **Max-Log-MAP** formula:

$$\text{LLR}_{\text{max-log}}(b_i) = \frac{1}{N_0} \left( \min_{s \in \mathcal{S}_{i,1}} |r - s|^2 - \min_{s \in \mathcal{S}_{i,0}} |r - s|^2 \right) = \frac{1}{2\sigma^2} \left( \min_{s \in \mathcal{S}_{i,1}} |r - s|^2 - \min_{s \in \mathcal{S}_{i,0}} |r - s|^2 \right)$$

---

### 3.2 3D CIELAB ($L^*a^*b^*$) & Correlated Color Constellations

In color-tile barcodes (e.g., 8-color or 16-color palettes), noise is **non-isotropic and cross-correlated** across channels due to:
- **Cross-Channel Color Interference (CCI):** Spectral overlap of display RGB primaries and camera Bayer filters.
- **Cross-Module Color Interference (CMI):** Spatial blur bleeding neighboring tile colors into the target tile.
- **Ambient Light Shifts:** Primarily perturbing lightness $L^*$ while leaving chromaticity $(a^*, b^*)$ more stable.

Converting captured sRGB tile cores to CIELAB $\mathbf{y} = [L^*, a^*, b^*]^T$ (using D65 white point) and modeling each constellation symbol $k \in \{1, \dots, M\}$ with mean $\boldsymbol{\mu}_k \in \mathbb{R}^3$ and $3 \times 3$ covariance matrix $\mathbf{\Sigma}_k$ (estimated from pilot tiles or offline calibration) gives the **Mahalanobis distance squared**:

$$D_M^2(\mathbf{y}, \boldsymbol{\mu}_k) = (\mathbf{y} - \boldsymbol{\mu}_k)^T \mathbf{\Sigma}_k^{-1} (\mathbf{y} - \boldsymbol{\mu}_k)$$

Under this multivariate Gaussian model, the **Exact MAP** and **Max-Log-MAP** LLRs for bit $b_i$ are:

$$\text{LLR}_{\text{exact}}(b_i) = \ln \frac{\sum_{k \in \mathcal{S}_{i,0}} |\mathbf{\Sigma}_k|^{-1/2} \exp\left(-\frac{1}{2} D_M^2(\mathbf{y}, \boldsymbol{\mu}_k)\right)}{\sum_{k \in \mathcal{S}_{i,1}} |\mathbf{\Sigma}_k|^{-1/2} \exp\left(-\frac{1}{2} D_M^2(\mathbf{y}, \boldsymbol{\mu}_k)\right)}$$

$$\text{LLR}_{\text{max-log}}(b_i) = \frac{1}{2} \left( \min_{k \in \mathcal{S}_{i,1}} \left[ D_M^2(\mathbf{y}, \boldsymbol{\mu}_k) + \ln|\mathbf{\Sigma}_k| \right] - \min_{k \in \mathcal{S}_{i,0}} \left[ D_M^2(\mathbf{y}, \boldsymbol{\mu}_k) + \ln|\mathbf{\Sigma}_k| \right] \right)$$

#### Practical Simplifications
- **Shared Covariance ($\mathbf{\Sigma}_k = \mathbf{\Sigma}$):** The $\ln|\mathbf{\Sigma}_k|$ determinant terms cancel out completely.
- **Glare-Robust Chromaticity-Only ($a^*b^*$):** When ambient lighting fluctuates rapidly, drop $L^*$ and compute $D_M^2$ in the 2D $[a^*, b^*]^T$ subspace using a $2 \times 2$ covariance $\mathbf{\Sigma}_{ab}$, provided the color palette does not rely on luminance levels (e.g., pure hue/saturation constellations).
- **LLR Scaling & Clipping:** For Normalized Min-Sum LDPC decoders, clip LLRs to $[-L_{\max}, +L_{\max}]$ (e.g., $\pm 20.0$) to prevent numerical overflow from outlier pixels and ensure clean convergence.

---

## 4. Channel Simulation & Benchmarking

### 4.1 Reference Systems & Empirical Benchmarks

| System | Modulation / Coding | Error Correction (FEC) | Reported Throughput | Operating Envelope | Key Channel Mitigation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PixNet** (MobiCom '10) | Spatial OFDM over LCD pixels | Coded OFDM | Up to **12 Mbps** | Up to **$10\text{ m}$**, up to **$120^\circ$** viewing angle | Frequency-domain equalization (FEE) reverses MTF blur; perspective homography |
| **RainBar** (INFOCOM '15) | High-density color barcode grid | Spatial layout + FEC | **~1 Mbps** | Handheld smartphone distances & angles | Dedicated black/color code locators; dynamic color recognition |
| **HiQ** (IEEE TIP '18) | Layered monochrome QR codes (CMY/RGB) | QR Reed-Solomon | ~60% BER reduction vs. baseline color QR | Mobile camera capture | **LSVM-CMI / QDA-CMI** classifiers jointly model CCI + CMI |
| **`libcimbar`** (OSS) | Dual-carrier $8 \times 8$ icon shape + color tiles | Inner **Reed-Solomon** + Outer **Wirehair Fountain** (on `zstd`) | **~850 kbps** (~106 KB/s) | Monitor-to-smartphone, $<1\%$ uncorrected error rate | Large Hamming-distance icon hashes + spatial interleaving + rateless fountain frames |

---

### 4.2 Synthetic Optical Channel Simulator Pipeline

Before testing on physical displays and phones, a synthetic channel simulator should apply physical impairments in the exact causal order of light propagation:

```
Encoded Frame (sRGB)
  │
  ▼  1. Display Electro-Optical Transfer Function (EOTF): I_lin = I_enc^gamma_disp (gamma ≈ 2.2)
  │
  ▼  2. Perspective & Pose Warp: 3x3 Homography H(yaw, pitch, roll, d, f_lens)
  │
  ▼  3. Optical MTF / Blur: 2D Gaussian PSF (sigma_blur) + optional directional motion blur
  │
  ▼  4. Moiré & Bayer CFA Sampling: Resample onto RGGB Bayer mosaic + bilinear/edge-aware demosaicing
  │
  ▼  5. Rolling Shutter Tear: Row-wise slice t_r = t_0 + r * dt_row across frame N and frame N+1
  │
  ▼  6. Ambient Glare & Sensor Noise: + I_ambient + I_specular(x,y) + AWGN N(0, sigma_n^2) -> clip [0, 1]
  │
  ▼  7. Camera ISP OETF: I_cam = I_sensor^(1 / gamma_cam) -> quantize to uint8
```

#### Critical Implementation Details
1. **Linear-Light Processing:** Always apply perspective blur, glare, and AWGN in **linear light** (after undoing display $\gamma \approx 2.2$), then re-apply camera ISP gamma at the end. Applying Gaussian blur in gamma-encoded sRGB underestimates dark-bleed and skews color centroids.
2. **Rolling Shutter Tear Model:** Smartphone CMOS readout times ($T_{\text{readout}}$) are typically $15$–$30\text{ ms}$ for 1080p/4K frames. If the display refreshes at $60\text{ Hz}$ ($16.67\text{ ms}$/frame), a single camera frame will often capture rows from Frame $N$ at the top and Frame $N+1$ at the bottom (a horizontal tear seam). Simulate this by blending row $r$ from Frame $N$ and Frame $N+1$ using a random phase offset $\phi \sim \mathcal{U}(0, 1)$ and a transition width $\Delta r_{\text{exp}}$ determined by exposure time.
3. **Subpixel Moiré Simulation:** Upsample the encoded frame by $3\times$ horizontally into discrete `[R, G, B]` subpixel stripes before applying the homography $H$ and sampling onto the simulated RGGB Bayer array.

---

### 4.3 Benchmark Methodology & Sweep Matrix

To validate a modem before hardware testing, run automated sweeps over the following parameter grid and record **Pre-FEC BER**, **Post-FEC BER / Frame Erasure Rate (FER)**, **Net Goodput (kbps)**, and **Decode Latency (ms/frame)**:

| Sweep Dimension | Recommended Test Grid | Target Acceptance Criterion |
| :--- | :--- | :--- |
| **Distance ($d$)** | $20, 35, 50, 75, 100\text{ cm}$ | Post-FEC FER $< 10^{-2}$ up to target max distance |
| **Viewing Angle ($\theta$)** | $0^\circ, 15^\circ, 30^\circ, 45^\circ$ (yaw & pitch) | Graceful degradation; homography lock $> 99\%$ |
| **Defocus Blur ($\sigma_{\text{blur}}$)** | $0.0, 0.5, 1.0, 1.5, 2.0\text{ sensor px}$ | Pre-FEC BER $< 5\%$ at $\sigma = 1.0\text{ px}$ |
| **Sensor AWGN (SNR)** | $10, 15, 20, 25, 30\text{ dB}$ | Soft-LDPC gains $\ge 2\text{ dB}$ over hard-decision |
| **Specular Glare** | $0\%, 10\%, 25\%$ frame area saturated | Localized erasures absorbed by interleaving + FEC |
| **Rolling Shutter** | Static ($\Delta t=0$), $60\text{ Hz}$ tear seam at $25\%, 50\%, 75\%$ height | Frame sync / Fountain layer drops torn frame cleanly or recovers via temporal pilot |

---

### 4.4 Reference Python Implementation: Synthetic Channel & Max-Log-MAP Demapper

```python
import numpy as np
import cv2

def simulate_optical_channel(
    frame_a: np.ndarray,
    frame_b: np.ndarray,
    H: np.ndarray,
    out_shape: tuple[int, int],
    blur_sigma: float = 0.8,
    gamma_disp: float = 2.2,
    gamma_cam: float = 2.2,
    ambient: float = 0.05,
    specular_peak: float = 0.35,
    awgn_sigma: float = 0.015,
    tear_row_frac: float | None = 0.4,
) -> np.ndarray:
    """
    Simulate screen-to-camera optical channel impairments in linear light.
    frame_a, frame_b: uint8 RGB frames (H_s, W_s, 3).
    H: 3x3 perspective homography from screen coords to camera sensor coords.
    out_shape: (H_cam, W_cam).
    """
    # 1. Display EOTF (sRGB -> linear light)
    lin_a = (frame_a.astype(np.float32) / 255.0) ** gamma_disp
    lin_b = (frame_b.astype(np.float32) / 255.0) ** gamma_disp

    # 2. Perspective warp
    h_cam, w_cam = out_shape
    warp_a = cv2.warpPerspective(lin_a, H, (w_cam, h_cam), flags=cv2.INTER_LINEAR)
    warp_b = cv2.warpPerspective(lin_b, H, (w_cam, h_cam), flags=cv2.INTER_LINEAR)

    # 3. Rolling shutter tear (row-wise transition from frame_a to frame_b)
    if tear_row_frac is not None:
        tear_y = int(tear_row_frac * h_cam)
        cam_lin = warp_a.copy()
        cam_lin[tear_y:] = warp_b[tear_y:]
    else:
        cam_lin = warp_a

    # 4. Optical MTF / Defocus blur
    if blur_sigma > 0:
        ksize = int(2 * np.ceil(3 * blur_sigma) + 1)
        cam_lin = cv2.GaussianBlur(cam_lin, (ksize, ksize), blur_sigma)

    # 5. Bayer RGGB sampling + bilinear demosaicing (simulates Moiré color aliasing)
    bayer = np.zeros((h_cam, w_cam), dtype=np.float32)
    bayer[0::2, 0::2] = cam_lin[0::2, 0::2, 0]  # R
    bayer[0::2, 1::2] = cam_lin[0::2, 1::2, 1]  # G
    bayer[1::2, 0::2] = cam_lin[1::2, 0::2, 1]  # G
    bayer[1::2, 1::2] = cam_lin[1::2, 1::2, 2]  # B
    bayer_u16 = np.clip(bayer * 65535.0, 0, 65535).astype(np.uint16)
    cam_lin = cv2.cvtColor(bayer_u16, cv2.COLOR_BayerBG2RGB).astype(np.float32) / 65535.0

    # 6. Ambient offset, 2D Gaussian specular glare hotspot, and sensor AWGN
    yy, xx = np.mgrid[0:h_cam, 0:w_cam]
    glare = specular_peak * np.exp(
        -(((xx - 0.6 * w_cam) ** 2) / (2 * (0.15 * w_cam) ** 2)
          + ((yy - 0.3 * h_cam) ** 2) / (2 * (0.15 * h_cam) ** 2))
    )
    noise = np.random.normal(0.0, awgn_sigma, cam_lin.shape).astype(np.float32)
    cam_lin = np.clip(cam_lin + ambient + glare[..., None] + noise, 0.0, 1.0)

    # 7. Camera ISP OETF -> uint8
    cam_srgb = np.clip(cam_lin ** (1.0 / gamma_cam) * 255.0, 0, 255).astype(np.uint8)
    return cam_srgb


def max_log_map_llr_lab(
    y_obs: np.ndarray,
    means: np.ndarray,
    inv_covs: np.ndarray,
    log_dets: np.ndarray,
    bit_table: np.ndarray,
    llr_clip: float = 20.0,
) -> np.ndarray:
    """
    Compute soft-decision LLRs for 3D L*a*b* symbols using Max-Log-MAP + Mahalanobis distance.
    Convention: LLR > 0 => bit = 0, LLR < 0 => bit = 1.

    y_obs:     (N, 3) observed [L*, a*, b*] vectors
    means:     (M, 3) constellation centroids
    inv_covs:  (M, 3, 3) inverse covariance matrices Sigma_k^{-1}
    log_dets:  (M,) ln|Sigma_k|
    bit_table: (M, m) binary mapping {0, 1} for M = 2^m symbols
    Returns:   (N, m) clipped LLRs
    """
    # diff: (N, M, 3)
    diff = y_obs[:, None, :] - means[None, :, :]
    # Mahalanobis squared: (N, M)
    d2 = np.einsum("nmi,mij,nmj->nm", diff, inv_covs, diff) + log_dets[None, :]

    n_obs = y_obs.shape[0]
    m_bits = bit_table.shape[1]
    llrs = np.empty((n_obs, m_bits), dtype=np.float32)

    for i in range(m_bits):
        mask_0 = bit_table[:, i] == 0
        mask_1 = ~mask_0
        d2_min_0 = np.min(d2[:, mask_0], axis=1)
        d2_min_1 = np.min(d2[:, mask_1], axis=1)
        llrs[:, i] = 0.5 * (d2_min_1 - d2_min_0)

    return np.clip(llrs, -llr_clip, llr_clip)
```
