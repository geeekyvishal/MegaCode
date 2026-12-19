# 60 Hz Screen-to-Camera Synchronization, Rolling Shutter, and Sub-Pixel Geometry Recovery

**Scope:** Implementation-grade reference for optical screen-to-camera data links (e.g., `libcimbar`, JAB Code, LightSync, RainBar, COBRA) operating over uncalibrated 60 Hz consumer displays and rolling-shutter CMOS smartphone/webcam sensors without a back-channel.

---

## 1. Fiducial & Corner Localization and Geometry Recovery

Dense 2D optical codes (e.g., $64 \times 64$ to $128 \times 128+$ module grids) fail catastrophically under even $0.5\text{ px}$ of geometric misalignment because sampling drifts into neighboring modules (inter-symbol interference). Achieving $<0.2\text{ px}$ reprojection error requires sub-pixel fiducial localization paired with local distortion compensation.

### 1.1 Fast Sub-Pixel Corner & Anchor Detection

| System / Method | Pattern Geometry | Localization Algorithm | Precision & Trade-offs |
| :--- | :--- | :--- | :--- |
| **QR / `libcimbar` Anchors** | Concentric square finder patterns with **`1:1:4:1:1`** (`libcimbar`) or `1:1:3:1:1` (QR) dark:light:dark:light:dark run-length ratio | 1D horizontal/vertical scanline run-length state machine $\rightarrow$ centroid clustering $\rightarrow$ `cv::cornerSubPix` or edge-gradient refinement | $O(N)$ scanline pass; invariant to scale and affine foreshortening along the scanline; fast on mobile CPUs. |
| **JAB Code (ISO/IEC 23634:2022)** | **4 corner finder patterns** (two interconnected $3 \times 3$ module squares joined by a core module) + **internal alignment patterns** (for Side-Version $\ge 6$) | Color-channel binarization / chroma-contrast segmentation $\rightarrow$ finder pattern matching $\rightarrow$ internal alignment grid tracking | Built-in internal alignment grid directly supports local mesh warping on dense polychrome matrices. |
| **AprilTag / ArUco Quad Fitting** | High-contrast black square border enclosing binary payload | Adaptive threshold $\rightarrow$ connected-component edge clustering $\rightarrow$ **weighted least-squares line fitting** on image gradient magnitudes along the 4 edges $\rightarrow$ intersect the 4 fitted lines | Sub-pixel corner accuracy ($\sim 0.05\text{–}0.15\text{ px}$) without iterative `cornerSubPix` drift; immune to integer pixel quantization. |
| **Concentric Rings / Saddle Points** | Concentric circles or checkerboard corners | Radial symmetry / Zernike moment / Hessian saddle-point fit | Very high sub-pixel stability under moderate defocus blur, but consumes more symbol area. |

**Implementation Pattern (Sub-Pixel Line-Intersection over Integer Corners):**
1. **Coarse Detection:** Run 1D run-length ratio scanning (`1:1:4:1:1` for `libcimbar`) or contour/quad extraction at decimated resolution ($2\times$ downsampled) to bound candidate corners.
2. **Sub-Pixel Refinement:**
   - For **square/quad anchors** (AprilTag-style): Sample gradient magnitudes $\|\nabla I\|$ along each edge strip, fit a line $ax + by + c = 0$ via weighted least-squares (weights $= \|\nabla I\|$), and compute the 4 corner intersections analytically.
   - For **checkerboard/corner anchors**: Apply `cv::cornerSubPix` with a small search window (e.g., `winSize = (5, 5)`, `zeroZone = (-1, -1)`), ensuring the window does not overlap adjacent data modules.

### 1.2 Global Homography vs. Piecewise / Mesh Homography

* **Single Global Homography ($3 \times 3$ matrix $H$):**
  * Computed via `cv::getPerspectiveTransform` (4 corner pairs) or `cv::findHomography` (RANSAC/LMEDS over $\ge 4$ points) and applied via `cv::warpPerspective`.
  * **Assumptions:** Strict pinhole camera + perfectly flat display plane + zero lens distortion.
  * **Where it breaks on dense grids:**
    1. **Radial/tangential lens distortion** (wide-angle smartphone lenses bow straight screen edges outward/inward).
    2. **Rolling-shutter motion skew** (handheld jitter during the $10\text{–}30\text{ ms}$ sensor readout shears the top of the frame relative to the bottom).
    3. **Screen curvature / non-uniform sub-pixel layouts** (PenTile OLED vs. RGB stripe LCD).
    * Result: Corners align to $<0.2\text{ px}$, while the grid center drifts by $0.5\text{–}2.0\text{ px}$, corrupting dense symbols.

* **Piecewise / Mesh Homography (Recommended for Dense Grids):**
  1. **Anchor Mesh:** Place internal alignment markers (e.g., JAB Code Side-Version 6+ alignment patterns, or a sparse grid of known pilot/sync cells) to partition the code into a triangular or quadrilateral mesh ($M \times N$ cells).
  2. **Per-Cell Local Homography:** For each mesh quad/triangle, solve a local $3 \times 3$ homography (or affine transform for triangles) using its 4 (or 3) refined sub-pixel vertices.
  3. **Rectification:** Build a single dense coordinate map `(map_x, map_y)` from the piecewise warps and execute one `cv::remap(..., cv::INTER_LINEAR)` pass (or sample module centers directly in camera coordinates to avoid double-resampling blur).

---

## 2. Rolling Shutter Physics on 60 Hz Displays

### 2.1 Sensor & Display Timing Interaction

| Parameter | Typical Value | Physical Effect |
| :--- | :--- | :--- |
| **Display Refresh Period ($T_{\text{disp}}$)** | $16.67\text{ ms}$ ($60\text{ Hz}$) | **LCD (sample-and-hold):** Rows update sequentially over $\sim 16.67\text{ ms}$ and hold until next refresh (pixel response $1\text{–}8\text{ ms}$). |
| **OLED PWM Dimming** | $240\text{ Hz}\text{–}480\text{ Hz}+$ (panel-dependent) | OLEDs modulate brightness via full-ON/full-OFF pulses independent of the $60\text{ Hz}$ video refresh. |
| **CMOS Readout Time ($T_{\text{readout}}$)** | $10\text{–}30\text{ ms}$ | Rolling shutter exposes and reads sensor rows sequentially from top to bottom. |
| **Camera Exposure ($T_{\text{exp}}$)** | Configurable (e.g., $2\text{–}16.67\text{ ms}$) | Each row integrates light for $T_{\text{exp}}$ starting at $t_0 + y \cdot (T_{\text{readout}} / H)$. |

### 2.2 Failure Modes

1. **Torn / Mixed Frames:** Because the camera and display clocks are asynchronous, a single sensor readout window $[t_0, t_0 + T_{\text{readout}}]$ frequently straddles a display refresh boundary. Top image rows capture display frame $F_n$, bottom rows capture $F_{n+1}$, and the middle rows exhibit a horizontal **tear/blend band** where LCD pixels are mid-transition.
2. **PWM Flicker Banding:** If $T_{\text{exp}}$ is shorter than (or not an integer multiple of) the OLED PWM period, different sensor rows integrate different numbers of ON/OFF pulses, producing rolling horizontal dark/bright stripes.
   * *Mitigation:* Set display brightness to **100%** (many OLED panels switch to DC-like dimming or high-frequency duty cycles at max brightness). Setting $T_{\text{exp}} = 1/60\text{ s}$ ($16.67\text{ ms}$) eliminates $60\text{ Hz}$ AC/refresh beat flicker, though high-frequency OLED PWM may still require fine manual shutter tuning or shorter exposure paired with 100% screen brightness.

### 2.3 How Production & Research Systems Handle Torn Frames

* **LightSync (Hu et al., ACM MobiCom 2013):**
  * Instead of discarding torn frames (which previously forced transmitters to halve their rate to $C/2$), LightSync uses **in-frame color/grayscale tracking** across rolling-shutter scanlines to locate the exact transition row between $F_n$ and $F_{n+1}$, decoding both partial regions.
  * Pairs in-frame tracking with **linear erasure codes across frames**, allowing full data reconstruction as long as the camera's effective frame rate is at least half the transmitter's frame rate.
* **RollingLight (Lee et al., ACM MobiSys 2015):**
  * Explicitly models asynchronous rolling-shutter row-sampling intervals to demodulate high-frequency light/screen patterns across uncalibrated, heterogeneous smartphone cameras.
* **`libcimbar` (`sz3/libcimbar`):**
  * Targets ~15 fps default display rate combined with **Wirehair fountain codes** and `zstd` compression.
  * Any torn, motion-blurred, or mis-synced frame fails symbol/ECC verification and is simply dropped; the fountain decoder reconstructs the payload from any sufficient subset of clean frames without requiring retransmission.

---

## 3. Temporal Sync Without a Back-Channel

### 3.1 Why 60 fps Capture + 20–30 fps Display Prevents Frame Loss

By the **Nyquist-Shannon sampling criterion**, capturing at $f_{\text{cam}} \ge 2 \cdot f_{\text{disp}}$ guarantees that every displayed frame is sampled completely at least once, even under worst-case clock drift:

$$\text{Let } f_{\text{disp}} = 20\text{–}30\text{ fps } (T_{\text{hold}} = 33.3\text{–}50\text{ ms}), \quad f_{\text{cam}} = 60\text{ fps } (T_{\text{cam}} = 16.67\text{ ms}).$$

* If $T_{\text{exp}} + T_{\text{readout}}$ is kept compact (e.g., $T_{\text{exp}} \le 8.3\text{ ms}$ at 60 fps), at most one camera capture straddles the $F_n \rightarrow F_{n+1}$ refresh transition, while the adjacent camera capture falls **entirely inside** the stable hold window of $F_n$.
* Conversely, capturing at 30 fps against a 30 fps display (1:1) with slight clock drift causes periodic long runs of torn frames whenever the phase aligns with the refresh boundary.

### 3.2 Frame-Index Headers & Color/Border Parity Markers

To deduplicate repeated captures and reject torn frames in $O(1)$ time before running expensive ECC/fountain decoding:

1. **Frame-Index Header:**
   * Embed a monotonic `frame_id` (or fountain block index + sequence parity) in a small, heavily error-protected header region (or corner metadata cells).
   * The receiver drops consecutive frames with identical `frame_id` (deduplication) and feeds unique frames to the erasure/fountain decoder.
2. **Color / Border Parity Markers:**
   * Alternate a high-contrast border strip or corner parity indicator between 2 or 3 orthogonal states (e.g., Red/Green/Blue or Black/White) on every display frame transition ($F_n \pmod 3$).
   * **Fast Tear Check:** Sample the parity marker at the **top** and **bottom** of the detected barcode. If $\text{parity}_{\text{top}} \neq \text{parity}_{\text{bottom}}$, the camera's rolling shutter crossed a display refresh mid-frame. Drop the frame immediately (or pass to a LightSync-style split-frame decoder).

---

## 4. Exposure, Focus, AWB & ISP Pipeline Locking

Default mobile camera pipelines actively degrade barcode Signal-to-Noise Ratio (SNR):
* **Auto-Exposure (AE)** hunts as screen content changes, causing clipping or underexposure.
* **Auto-Focus (AF)** hunts on screen pixel grids / moiré patterns, causing periodic blur.
* **Auto-White-Balance (AWB)** shifts RGB channel gains dynamically, breaking polychrome classifiers (JAB Code, `libcimbar`).
* **ISP Sharpening (`EDGE_MODE`)** creates dark/light ringing halos around module boundaries.
* **Temporal Noise Reduction (`NOISE_REDUCTION_MODE`)** blends consecutive frames, smearing frame transitions and creating artificial "tearing."

### 4.1 Platform API Configuration Reference

| Setting | Android Camera2 (`CaptureRequest`) | iOS AVFoundation (`AVCaptureDevice`) | WebRTC / Browser (`MediaStreamTrack.applyConstraints`) |
| :--- | :--- | :--- | :--- |
| **Manual / Locked Exposure** | `CONTROL_AE_MODE = OFF` + `SENSOR_EXPOSURE_TIME` (e.g., `8_333_333` ns) + `SENSOR_SENSITIVITY` (ISO); or `CONTROL_AE_LOCK = true` | `exposureMode = .locked` or `setExposureModeCustom(duration:iso:completionHandler:)` | `advanced: [{ exposureMode: 'manual', exposureTime: ... }]` (check `getCapabilities().exposureMode`) |
| **Disable Antibanding** | `CONTROL_AE_ANTIBANDING_MODE = OFF` | *(Controlled via custom `exposureDuration`)* | *(Not exposed in standard WebRTC constraints)* |
| **Locked Focus** | One-shot `CONTROL_AF_TRIGGER` $\rightarrow$ then `CONTROL_AF_MODE = OFF` + `LENS_FOCUS_DISTANCE` | `focusMode = .locked` or `setFocusModeLocked(lensPosition:)` | `advanced: [{ focusMode: 'manual', focusDistance: ... }]` (fallback to `'continuous'` if unsupported) |
| **Locked White Balance** | `CONTROL_AWB_MODE = OFF` or `CONTROL_AWB_LOCK = true` | `whiteBalanceMode = .locked` or `setWhiteBalanceModeLocked(with:)` | `advanced: [{ whiteBalanceMode: 'manual' }]` |
| **Disable Sharpening / Edge** | `EDGE_MODE = OFF` | *(Prefer raw/unprocessed pixel buffer; disable video stabilization)* | *(Not exposed)* |
| **Disable Noise Reduction** | `NOISE_REDUCTION_MODE = OFF` (or `MINIMAL`) | `automaticallyAdjustsVideoHDREnabled = false` (disables HDR tone-mapping) | *(Not exposed)* |

### 4.2 Practical Locking Sequence

1. **Acquire & Stabilize (0.5–1.0 s):** Run one-shot AF and AE/AWB while pointed at a calibration/sync frame.
2. **Lock All 3A Loops:** Freeze focus, exposure time, ISO, and white-balance gains simultaneously before starting high-speed data transfer.
3. **Browser Fallback Rule:** Always inspect `track.getCapabilities()` first and wrap `track.applyConstraints({ advanced: [...] })` in `try/catch`, as mobile browsers (especially iOS Safari vs. Android Chrome) reject unsupported constraint keys rather than ignoring them.
