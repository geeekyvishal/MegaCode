# 2D Spatial OFDM for Screen-to-Camera Communication: Implementation Guide

This guide synthesizes implementation-grade design rules, mathematical formulations, and pipeline architectures for **2D Spatial OFDM** in screen-to-camera communication (S2CC) systems—drawing from **PixNet** (Perli et al., MobiCom 2010), **Visual-MIMO**, **D-OFDM**, **CamCom**, and **DCO-OFDM**—tailored for **MegaCode v2**.

---

## 1. 2D IFFT & Hermitian Symmetry (Real-Valued Spatial Pixels)

Displays emit real, non-negative light intensities, whereas QAM subcarriers are complex-valued. To guarantee that a 2D Inverse Fast Fourier Transform (`IFFT2`) produces a strictly **real-valued** $M \times N$ spatial matrix $x[m, n]$, the $M \times N$ frequency-domain matrix $X[u, v]$ must satisfy **2D Hermitian (conjugate) symmetry**.

### 1.1 Exact Mathematical Condition
For $u \in \{0, \dots, M-1\}$ and $v \in \{0, \dots, N-1\}$:

$$X[u, v] = X^*\big[(-u) \bmod M,\; (-v) \bmod N\big]$$

where $(\cdot)^*$ denotes complex conjugation.

#### Self-Conjugate Bins (Must Be Strictly Real)
Any bin $(u, v)$ that maps to itself under $(-u \bmod M, -v \bmod N)$ must have $\operatorname{Im}\{X[u, v]\} = 0$. For even $M$ and $N$, there are **4** self-conjugate bins:
1. **DC bin:** $(0, 0)$
2. **Vertical Nyquist:** $(M/2, 0)$
3. **Horizontal Nyquist:** $(0, N/2)$
4. **Corner Nyquist:** $(M/2, N/2)$

### 1.2 Half-Plane Packing Layout ($M \times N$, Even $M, N$)
Because half the 2D spectrum is the complex conjugate of the other half, only $\approx 50\%$ of the bins carry independent information. Specifically:
- **Rows $u = 0$ and $u = M/2$:** Only columns $v \in [1, N/2 - 1]$ are independent complex bins (paired with $v \in [N/2 + 1, N - 1]$ on the same row).
- **Upper half $u \in [1, M/2 - 1]$:** All columns $v \in [0, N - 1]$ are independent complex bins; their conjugate partners lie in the lower half $u' = M - u,\; v' = (N - v) \bmod N$.

```text
       v = 0        1 ... N/2-1      N/2      N/2+1 ... N-1
u = 0  [ REAL(DC) |  Indep (0,v)  | REAL   | Conj(0, N-v)   ]
1..M/2-1 [ Indep  |  Indep (u,v)  | Indep  | Indep (u,v)    ]
u = M/2  [ REAL   |  Indep(M/2,v) | REAL   | Conj(M/2, N-v) ]
M/2+1..M-1 [ Conj of upper half: X*[M-u, (N-v)%N]           ]
```

### 1.3 Reference Packing & `IFFT2` Implementation
```python
import numpy as np

def pack_hermitian_2d(upper_half: np.ndarray, dc_val: float = 0.0) -> np.ndarray:
    """
    Constructs an M x N Hermitian-symmetric frequency grid (M, N even).
    upper_half: shape (M//2 + 1, N) complex array.
      - Row 0: cols 1..N//2-1 used; col 0 and N//2 forced real.
      - Rows 1..M//2-1: all cols 0..N-1 independent.
      - Row M//2: cols 1..N//2-1 used; col 0 and N//2 forced real.
    """
    M_half_p1, N = upper_half.shape
    M = (M_half_p1 - 1) * 2
    assert M % 2 == 0 and N % 2 == 0

    X = np.zeros((M, N), dtype=np.complex128)
    X[:M // 2 + 1, :] = upper_half

    # Force self-conjugate bins real
    X[0, 0] = dc_val
    X[0, N // 2] = np.real(X[0, N // 2])
    X[M // 2, 0] = np.real(X[M // 2, 0])
    X[M // 2, N // 2] = np.real(X[M // 2, N // 2])

    # Mirror row 0 and row M//2 across columns
    for v in range(N // 2 + 1, N):
        X[0, v] = np.conj(X[0, N - v])
        X[M // 2, v] = np.conj(X[M // 2, N - v])

    # Mirror rows M//2+1..M-1 from rows 1..M//2-1
    for u in range(M // 2 + 1, M):
        u_src = M - u
        for v in range(N):
            v_src = (N - v) % N
            X[u, v] = np.conj(X[u_src, v_src])

    x_spatial = np.fft.ifft2(X)
    # Imaginary residual should be ~1e-16 (numerical noise only)
    return np.real(x_spatial)
```

### 1.4 Unipolar Mapping (DCO-OFDM), DC Bias, and PAPR Clipping
`ifft2(X)` outputs a **zero-mean bipolar** signal $x[m, n] \in (-\infty, +\infty)$ (approximately Gaussian by the Central Limit Theorem for large $M \times N$). To render on a display in $[0, 1]$:

1. **DC Bias & Scaling (DCO-OFDM):**
   $$x_{\text{tx}}[m, n] = \operatorname{clip}\!\left(\mu_{\text{bias}} + \frac{x[m, n]}{k_{\text{clip}} \cdot \sigma_x},\; 0,\; 1\right)$$
   where $\sigma_x = \operatorname{std}(x)$, $\mu_{\text{bias}} = 0.5$ (mid-gray), and $k_{\text{clip}} \in [2.5, 3.5]$ controls the **clipping ratio** vs. **dynamic range** tradeoff:
   - **Too small $k_{\text{clip}}$ ($< 2.5$):** High peak clipping noise, creating in-band inter-carrier interference (ICI) across all subcarriers.
   - **Too large $k_{\text{clip}}$ ($> 4.0$):** Wastes quantization bits (8-bit display has only 256 levels), lowering per-subcarrier SNR.
   - **Recommended starting point:** $k_{\text{clip}} = 3.0$ (clips only $\sim 0.27\%$ of Gaussian samples) or $3.2$, with $\mu_{\text{bias}} = 0.5$.

---

## 2. Subcarrier Allocation: DC Nulling, Optical MTF Rolloff, & Pilots

In a centered frequency view (`fftshift` where $(0,0)$ is at the center), let shifted indices be:
$$u' \in [-M/2, M/2 - 1], \qquad v' \in [-N/2, N/2 - 1]$$
and normalized radial spatial frequency be:
$$\rho(u', v') = \sqrt{\left(\frac{u'}{M/2}\right)^2 + \left(\frac{v'}{N/2}\right)^2} \in [0, \sqrt{2}]$$

### 2.1 DC & Low-Frequency Nulling
- **Why null DC & low frequencies:**
  1. **DC bin $(0,0)$:** Absorbs the DCO-OFDM bias ($\mu_{\text{bias}}$), ambient room lighting, and camera auto-exposure gain. Never carry data on $(0,0)$.
  2. **Low-frequency ring ($\rho < \rho_{\text{min}}$):** Screen vignetting, uneven backlight, reflections, and perspective-induced illumination gradients concentrate energy near $(0,0)$.
- **Design rule:** Null $(0,0)$ and a small low-frequency exclusion zone, e.g., $|u'| \le 1,\; |v'| \le 1$ (or $\rho < 0.05\text{–}0.08$).

### 2.2 High-Frequency Rolloff (Optical MTF / Lens Blur)
The screen-to-camera optical channel acts as a 2D spatial low-pass filter governed by the **Modulation Transfer Function (MTF)**:
$$H_{\text{MTF}}(f_x, f_y) \approx \underbrace{\exp\!\left(-2\pi^2 \sigma_b^2 (f_x^2 + f_y^2)\right)}_{\text{Defocus / Lens PSF}} \cdot \underbrace{\operatorname{sinc}(\beta_x f_x)\operatorname{sinc}(\beta_y f_y)}_{\text{Pixel Aperture / Sampling}}$$
where $\sigma_b$ is the Gaussian blur radius and $\beta_x, \beta_y$ are the effective pixel-integration widths.

- **Consequence:** Outer high-frequency subcarriers ($\rho \to 1.0$, especially diagonal corners $\rho \to \sqrt{2}$) suffer severe MTF attenuation and aliasing.
- **Design rules:**
  1. **Circular/Elliptical Guard Band:** Null all subcarriers with $\rho(u', v') > \rho_{\text{max}}$ (typical $\rho_{\text{max}} \in [0.65, 0.85]$ depending on target distance/defocus). This also acts as an anti-aliasing buffer for perspective warping.
  2. **Adaptive Bit Loading (PixNet-style):** Use **higher-order QAM** (e.g., 16-QAM or 64-QAM) on inner/mid-band subcarriers ($\rho \in [0.1, 0.45]$) where MTF is high, and **lower-order QAM** (QPSK or BPSK) on outer subcarriers ($\rho \in [0.45, \rho_{\text{max}}]$) where MTF rolls off.

### 2.3 Pilot Subcarriers & 2D Channel Estimation
Even after homography/perspective rectification, a residual sub-pixel translation $(\Delta s_1, \Delta s_2)$ between the screen grid and camera sampling grid remains. By the 2D DFT shift theorem, a spatial shift $(\Delta s_1, \Delta s_2)$ introduces a **linear 2D phase ramp** across frequency bins:
$$H_{\text{shift}}[u', v'] = \exp\!\left(-j 2\pi \left(\frac{u' \Delta s_1}{M} + \frac{v' \Delta s_2}{N}\right)\right)$$
Combined with lens MTF amplitude attenuation $|H_{\text{MTF}}[u', v']|$, each subcarrier sees a complex gain $H[u', v']$.

- **Pilot Placement (Scattered / Lattice Pattern):**
  - Place known BPSK/QPSK pilot symbols (boosted by $+3\text{ dB}$ to $+6\text{ dB}$ relative to data RMS if needed, while respecting PAPR) on a regular 2D lattice with spacing $(\Delta u, \Delta v)$, e.g., every **4th or 8th** subcarrier in each dimension inside the active band $\rho \in [\rho_{\text{min}}, \rho_{\text{max}}]$.
  - **Nyquist condition for phase ramp:** To track a residual spatial shift up to $|\Delta s| \le \Delta s_{\text{max}}$ pixels without phase unwrapping ambiguity ($|\Delta \phi| < \pi$), pilot spacing must satisfy:
    $$\Delta u < \frac{M}{2 \cdot |\Delta s_{1,\max}|}, \qquad \Delta v < \frac{N}{2 \cdot |\Delta s_{2,\max}|}$$
    *(Example: for $M = 64$ and $|\Delta s_{\max}| = 2$ pixels, $\Delta u \le 16$; using $\Delta u = 4$ or $8$ gives comfortable margin against noise and non-linear lens distortion.)*
- **Receiver Channel Estimation & Equalization:**
  1. **Least Squares (LS) at pilots:** $\hat{H}[u_p, v_p] = Y[u_p, v_p] / P[u_p, v_p]$.
  2. **2D Interpolation:** Interpolate $\hat{H}[u', v']$ across data subcarriers using **2D bilinear/bicubic interpolation** (or 2D Wiener filtering). *Tip:* Interpolate **phase** (after unwrapping) and **log-magnitude** separately, or interpolate real/imag parts only when pilot spacing satisfies $\Delta \phi \ll \pi/2$.
  3. **Zero-Forcing / MMSE Equalization:** $\hat{X}[u', v'] = Y[u', v'] / \hat{H}[u', v']$ (or MMSE $\frac{\hat{H}^*}{|\hat{H}|^2 + \sigma_n^2 / \sigma_x^2}$ to avoid noise amplification in MTF-attenuated high-frequency bins).

```text
Example 64x64 Centered Subcarrier Map (One Quadrant Shown; Hermitian-Mirrored)
  v' ->  0   1   2   3   4   5 ...        ... 24  25 ... 31
u'=0   [DC][ N ][ P ][ D ][ D ][ D ] ... [ P ][ G ][ G ]
u'=1   [ N][ N ][ D ][ D ][ D ][ D ] ... [ D ][ G ][ G ]
u'=2   [ P][ D ][ D ][ D ][ P ][ D ] ... [ D ][ G ][ G ]
...
u'=24  [ P][ D ][ D ][ D ][ P ][ D ] ... [ G ][ G ][ G ]
u'=25+ [ G][ G ][ G ][ G ][ G ][ G ] ... [ G ][ G ][ G ]

Legend: DC = (0,0) bias, N = Low-freq Null, P = Pilot, D = Data (QAM), G = High-freq MTF Guard (Null)
```

---

## 3. 2D Cyclic Prefix (CP)

In 1D RF OFDM, a cyclic prefix turns linear channel convolution into circular convolution. In **2D Spatial OFDM**, camera defocus blur and spatial misalignment act as a 2D spatial impulse response $h[n_1, n_2]$:
$$y[n_1, n_2] = (x \ast_2 h)[n_1, n_2] + w[n_1, n_2]$$

### 3.1 2D Periodic Extension Formula
Given an $M \times N$ core spatial block $x[m, n]$, we extend it by $L_{cp1}$ rows (top/bottom) and $L_{cp2}$ columns (left/right) using modulo wrap-around:
$$x_{\text{cp}}[m, n] = x[m \bmod M,\; n \bmod N]$$
for $m \in [-L_{\text{top}},\; M + L_{\text{bot}} - 1]$ and $n \in [-L_{\text{left}},\; N + L_{\text{right}} - 1]$.

When the receiver crops the central $M \times N$ window after homography alignment, as long as the support of the 2D blur + misalignment kernel $h[n_1, n_2]$ fits within the CP margins:
$$\text{Support}(h) \subseteq [-L_{\text{bot}}, L_{\text{top}}] \times [-L_{\text{right}}, L_{\text{left}}]$$
the 2D linear convolution becomes **exact 2D circular convolution**, yielding:
$$Y[u, v] = H[u, v] \cdot X[u, v] + W[u, v]$$
with **zero spatial inter-block interference (S-ISI)** and **zero inter-carrier interference (ICI)**.

### 3.2 Concrete Sizing for MegaCode v2
- **Symmetric CP is required** for 2D optics because lens PSF and misalignment are bidirectional (both $+x/-x$ and $+y/-y$), unlike causal RF multipath.
- **Sizing rule:** If each OFDM sample maps to $1$ display cell (super-pixel) and the combined camera blur radius + residual alignment error is at most $K$ cells (e.g., $K = 3\text{–}4$ cells):
  - Use $L_{\text{top}} = L_{\text{bot}} = L_{\text{left}} = L_{\text{right}} = 4\text{ to }8$ cells.
  - For a $64 \times 64$ core block with $L = 4$ on all 4 sides, the transmitted tile is $72 \times 72$ cells (overhead $= 1 - 64^2 / 72^2 = 21\%$). For a $128 \times 128$ core block with $L = 8$, the tile is $144 \times 144$ (overhead $= 21\%$).

---

## 4. Display Gamma ($\gamma \approx 2.2$) & RGB Crosstalk

### 4.1 sRGB Nonlinearity & Inverse Pre-Distortion
Commercial displays apply the **IEC 61966-2-1 sRGB EOTF** to digital pixel values $V \in [0, 1]$, outputting linear light $L \in [0, 1]$:
$$L = \text{EOTF}_{\text{sRGB}}(V) = \begin{cases} \dfrac{V}{12.92}, & V \le 0.04045 \\[6pt] \left(\dfrac{V + 0.055}{1.055}\right)^{2.4}, & V > 0.04045 \end{cases}$$

If an OFDM signal $x_{\text{tx}}$ is sent directly as $V$, the nonlinear exponent ($\approx 2.2\text{–}2.4$) generates harmonic distortion and intermodulation products across subcarriers, creating an irreducible SNR floor even in a noiseless link.

**Tx Pre-Distortion (Inverse sRGB / OETF):**
Apply the exact inverse sRGB OETF to the linear unipolar signal $x_{\text{tx}} \in [0, 1]$ before quantization to 8-bit RGB:
$$V_{\text{tx}} = \text{OETF}_{\text{sRGB}}(x_{\text{tx}}) = \begin{cases} 12.92 \cdot x_{\text{tx}}, & x_{\text{tx}} \le 0.0031308 \\[6pt] 1.055 \cdot x_{\text{tx}}^{1/2.4} - 0.055, & x_{\text{tx}} > 0.0031308 \end{cases}$$
At the camera receiver, ensure raw/linear intensity is used (or invert the camera's own tone curve / sRGB OETF back to linear $L$ before `FFT2`).

### 4.2 RGB Color-Filter Crosstalk ($3 \times 3$ MIMO Model)
When modulating R, G, and B channels independently, spectral overlap between display subpixel emission and camera Bayer CFA filters mixes the channels:
$$\mathbf{y}[m, n] = \mathbf{H}_{\text{rgb}} \mathbf{x}_{\text{lin}}[m, n] + \mathbf{n}[m, n], \qquad \mathbf{H}_{\text{rgb}} = \begin{bmatrix} H_{RR} & H_{RG} & H_{RB} \\ H_{GR} & H_{GG} & H_{GB} \\ H_{BR} & H_{BG} & H_{BB} \end{bmatrix}$$

**Calibration & Decoupling:**
1. Include **3 pure-color reference patches** (or orthogonal pilot blocks) in the frame border/header: $\mathbf{x}_1 = [1, 0, 0]^T$, $\mathbf{x}_2 = [0, 1, 0]^T$, $\mathbf{x}_3 = [0, 0, 1]^T$ (plus a black $[0,0,0]^T$ patch to subtract ambient offset $\mathbf{b}_{\text{amb}}$).
2. Measure the camera's linearized responses $\mathbf{y}_1, \mathbf{y}_2, \mathbf{y}_3$ and form $\widehat{\mathbf{H}}_{\text{rgb}} = [\mathbf{y}_1 - \mathbf{b}_{\text{amb}},\; \mathbf{y}_2 - \mathbf{b}_{\text{amb}},\; \mathbf{y}_3 - \mathbf{b}_{\text{amb}}]$.
3. Decouple received pixels before `FFT2` via Zero-Forcing ($\widehat{\mathbf{H}}_{\text{rgb}}^{-1}$) or MMSE:
   $$\hat{\mathbf{x}}_{\text{lin}} = \widehat{\mathbf{H}}_{\text{rgb}}^{-1} (\mathbf{y} - \mathbf{b}_{\text{amb}})$$

---

## 5. Chroma Subsampling (`YUV 4:2:0` / `NV12` / `I420`)

Smartphone camera pipelines (Android Camera2/CameraX, iOS AVFoundation) and WebRTC/video codecs natively deliver frames in **`YUV 4:2:0`** (`NV12` or `I420`), where:
- **$Y$ (Luma):** Full spatial resolution ($W \times H$).
- **$Cb, Cr$ (Chroma):** Half resolution in both axes ($W/2 \times H/2$), produced by $2 \times 2$ spatial averaging.

### 5.1 Color Space Matrices (BT.709 vs. BT.601)
Modern HD/FHD/4K smartphone cameras ($\ge 720$p) use **ITU-R BT.709** (whereas SD $\le 576$p uses BT.601). For limited-range YCbCr ($Y \in [16, 235],\; Cb,Cr \in [16, 240]$):
$$\begin{bmatrix} R \\ G \\ B \end{bmatrix}_{\text{BT.709}} = \begin{bmatrix} 1.0 & 0.0 & 1.5748 \\ 1.0 & -0.1873 & -0.4681 \\ 1.0 & 1.8556 & 0.0 \end{bmatrix} \begin{bmatrix} Y - 16 \\ Cb - 128 \\ Cr - 128 \end{bmatrix}$$
*(Note: Some mobile ISPs output full-range $[0, 255]$ YUV; verify camera metadata `COLOR_RANGE` before converting.)*

### 5.2 Impact on OFDM & MegaCode v2 Design Rules
Because `4:2:0` applies a $2 \times 2$ box-averaging low-pass filter to $Cb$ and $Cr$, **75% of chroma spatial samples are discarded**. Any high-frequency OFDM subcarrier modulated onto $R/G/B$ with independent high-frequency content will leak into $Cb/Cr$, get blurred by $2\times2$ subsampling, and suffer severe ICI when converted back to RGB.

**Design Rules to Survive `YUV 4:2:0`:**
1. **Option A — Luma-Only 2D-OFDM (Highest Robustness):**
   - Modulate data exclusively on the **Luma ($Y$) channel** (grayscale pattern $R = G = B = V_{\text{tx}}$).
   - **Pros:** Completely immune to `4:2:0` chroma subsampling AND immune to $3\times3$ RGB color crosstalk. $Y$ preserves full sensor resolution.
2. **Option B — Asymmetric Luma + Low-Bandwidth Chroma OFDM (Higher Capacity):**
   - Modulate full-bandwidth 2D-OFDM ($\rho \le 0.80$) on $Y$.
   - Modulate $Cb$ and $Cr$ **only** at half the spatial resolution (i.e., restrict chroma subcarriers to $\rho_{\text{chroma}} \le 0.40$, or use $2\times2$ / $4\times4$ super-pixel cells for chroma) so the $2\times2$ subsampling filter lies entirely inside the chroma guard band.
   - Apply Tx inverse-gamma **after** converting $(Y, Cb, Cr) \to (R, G, B)_{\text{lin}}$, or calibrate in the $(Y, Cb, Cr)$ domain directly.
3. **Always Prefer Super-Pixel Cells ($\ge 2\times2$ Camera Pixels per Display Cell):**
   - Ensure each transmitted spatial OFDM sample subtends at least $2\times2$ (ideally $3\times3$ or $4\times4$) pixels on the camera sensor so Nyquist sampling holds even after Bayer demosaicing and `4:2:0` chroma subsampling.

---

## 6. Summary Checklist for MegaCode v2

| Parameter | Recommended MegaCode v2 Setting | Rationale |
| :--- | :--- | :--- |
| **Core Block Size ($M \times N$)** | $64 \times 64$ or $128 \times 128$ (even) | Balances FFT complexity, MTF flatness, and CP overhead |
| **Hermitian Symmetry** | Enforce $X[u,v] = X^*[-u \bmod M, -v \bmod N]$; 4 Nyquist/DC bins real | Guarantees strictly real spatial pixels |
| **DC & Bias (DCO-OFDM)** | $\mu_{\text{bias}} = 0.5$, clipping $k_{\text{clip}} = 3.0\text{–}3.2\,\sigma_x$ | Balances PAPR clipping vs. 8-bit quantization SNR |
| **Null Subcarriers** | DC $(0,0)$ + low-freq ($\rho < 0.06$) + high-freq ($\rho > 0.75\text{–}0.80$) | Avoids ambient gradients, lens MTF rolloff, and aliasing |
| **Pilots** | Scattered 2D lattice ($\Delta u, \Delta v = 4$ or $8$), BPSK/QPSK | Tracks lens MTF + sub-pixel shift phase ramp |
| **2D Cyclic Prefix** | Symmetric wrap-around, $L_{\text{cp}} = 4\text{–}8$ cells per side | Converts blur + misalignment into circular convolution |
| **Gamma Pre-Distortion** | Exact sRGB OETF ($x^{1/2.4}$) at Tx; linearize at Rx | Eliminates $\gamma \approx 2.2$ harmonic ICI |
| **RGB / YUV 4:2:0** | Luma-only ($Y$) for max robustness; or full-BW $Y$ + half-BW $Cb/Cr$ | Survives `NV12`/`YUV420` $2\times2$ subsampling & Bayer crosstalk |
