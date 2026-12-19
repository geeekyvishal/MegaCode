# MegaCode Research Index & Master Comparison

This directory contains two tiers of parallel research conducted to design and implement **MegaCode** (~1 MB visual data transfer):
1. **Literature & Repository Survey** (static high-density codes, animated screen-to-camera papers, open-source repos, and ECC/CV fundamentals).
2. **Deep Implementation-Grade Guides** (2D Spatial OFDM math, 60 Hz sync & rolling shutter, production Rust/Wasm/GPU libraries, and optical channel simulation + LLR demapping).

---

## Research Reports

### Tier 1: Literature, Standards & Repositories
1. **[Static Color & 2D Matrix Codes](./static-color-2d-codes.md)** — Academic papers and standards pushing single-frame static 2D barcode density.
2. **[Animated Screen-to-Camera Papers](./animated-screen-camera-papers.md)** — High-throughput visual streaming papers for screen-to-camera links.
3. **[Open-Source GitHub Repositories](./github-repositories.md)** — Production and experimental codebases for dense and animated barcodes.
4. **[ECC, Compression & CV Decoding](./ecc-and-cv-decoding.md)** — Fountain codes, LDPC vs. Reed-Solomon, color calibration, and neural/CV deblurring.

### Tier 2: Deep Implementation Guides (MegaCode v2)
5. **[2D Spatial OFDM Implementation](./2d-ofdm-implementation.md)** — Hermitian symmetry, DC/MTF nulling, scattered pilots, 2D cyclic prefix, sRGB gamma pre-distortion, RGB crosstalk, and `YUV 4:2:0` survival.
6. **[60 Hz Sync, Geometry & Rolling Shutter](./sync-geometry-rolling-shutter.md)** — Sub-pixel anchor localization, piecewise mesh homography, torn-frame detection (`F_n mod 3`), and Camera2/AVFoundation/WebRTC ISP locking.
7. **[Implementation Stack & Libraries](./implementation-stack-libraries.md)** — Production crates/libraries for RaptorQ, LDPC, Reed-Solomon, GPU/Wasm 2D FFT, and Python-to-Rust cross-platform delivery.
8. **[Channel Modeling & Benchmarks](./channel-modeling-benchmarks.md)** — Optical MTF scaling, Moiré/glare mitigation, Max-Log-MAP LLR demapping (`QAM` & $L^*a^*b^*$), and a full linear-light synthetic channel simulator.

---

## Master Comparison Table: Surveyed Works & Implementation Modules

| Name | Type | Medium | How It Solves It | What It Achieved | What MegaCode Can Learn |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **JAB Code** (`jabcode/jabcode`, ISO/IEC 23634) | Standard & Repo (C11) | Static Print / Display | 4–32 color modules (4/8 practical), 1 master + up to 60 docked slave symbols, embedded color palette patches, **LDPC** (levels 0–10) + interleaving. | **2–3 bits/module** practical; multi-symbol clusters scale to **~10 KB+** offline. | Use **in-band color calibration patches**, **LDPC + 2D interleaving**, and **modular master/slave docking** for large or non-square layouts. |
| **HCCB / Microsoft Tag** (WACV 2008) | Paper | Static Print | Colored triangles (4 or 8 colors) with white borders, progressive localization with a **decoder-feedback loop**, Reed-Solomon ECC. | **2–3 bits/triangle**; **~2,000 bytes/in²** (~3,500 alpha chars/in² at 600 dpi). | Use a **decoder-feedback loop** (fast pass first; escalate heavy recovery only when ECC fails) and avoid sharp vertices that suffer printer dot-gain. |
| **HCC2D** (ComSIS 2013–2014) | Paper | Static Print | QR-compatible geometry with 4/8/16 colors, embedded Color Palette Pattern, K-means/SVM color classifiers, Reed-Solomon ECC. | **2–4 bits/module**; **~2,800–3,819 bytes/in²** in benchmarks. | Mobile bit error rates spike sharply past **8 colors**, wiping out raw gains via extra ECC overhead. Cap static print palettes at 4–8 colors. |
| **Per-Colorant QR** (CIC 2011 / IEEE TIP 2013) | Paper | Static Print | Multiplexes 3 binary QR layers into **C, M, Y** inks (captured in R, G, B), **$3\times3$ linear cross-channel interference cancellation**, per-channel RS. | **3 bits/module** (**3× standard QR** of equivalent version/ECC). | **Linear spectral unmixing** is cheap on-device, and **per-channel ECC** lets weaker channels (e.g., Yellow) carry more redundancy. |
| **HiQ** (ICIP 2016 / IEEE TIP 2018) | Paper | Static Print | Superimposes $n=3$ QR layers (8 colors), non-linear geometric alignment, **LSVM-CMI / QDA-CMI** modeling **Cross-Module Color Interference**. | **3 bits/module**; up to **8,859 bytes** (3-layer QR v40-L) across 5,390 real phone captures. | At high module densities, **neighboring-module color bleeding** is a primary failure mode—sample with local neighborhood context, not just center pixels. |
| **PixNet** (MobiCom 2010) | Paper | Animated S2C | **2D spatial OFDM / DMT** over LCD frames with 2D cyclic prefix to absorb optical blur and perspective distortion. | Up to **12 Mbps** (typically hundreds of kbps to several Mbps). | 2D OFDM handles blur well; use GPU (`wgpu`/Metal) for real-time mobile 2D FFTs. |
| **COBRA** (MobiSys 2012) | Paper | Animated S2C | Sequential 2D color barcodes with dynamic block sizing and fast corner tracking for hand tremor. | **bps to low kbps** (foundational smartphone S2C baseline). | Fast **corner tracking + adaptive block sizing** is essential for handheld capture. |
| **LightSync** (MobiCom 2013) | Paper | Animated S2C | Unsynchronized framing using in-frame color tracking to separate mixed/rolling-shutter frames + inter-frame erasure coding. | **~2× effective throughput** over rate-locked baselines (15–30 fps). | Never assume 1:1 TX/RX frame lock; pair **in-frame transition markers** with **inter-frame erasure coding**. |
| **Strata** (MobiCom 2014) | Paper | Animated S2C | Hierarchical B&W pixel grid (base + enhancement layers) with independent systematic FEC per layer (**unequal error protection**). | **Scalable kbps** (graceful degradation by distance/focus). | Protect **headers/metadata in a coarse base layer** so they survive even when dense payload blocks blur. |
| **RDCode** (MobiCom 2014) | Paper | Animated S2C | Packet-frame-block spatial-temporal layout with **3-level hierarchical ECC** (intra-block + inter-block + inter-frame). | **≥ 2× over COBRA** (~10% error rate under harsh mobile conditions). | **Localized block framing** isolates partial glare, blur, and rolling-shutter tears so one defect doesn't ruin the whole frame. |
| **RainBar** (ICDCS 2015) | Paper | Animated S2C | High-capacity 2D color barcodes with progressive locator detection, robust color recognition, and Reed-Solomon FEC. | Up to **~958 kbps** in optimized environments. | Purely spatial color grids can hit **~1 Mbps** when paired with progressive localization and RS FEC. |
| **SoftLight** (INFOCOM 2016) | Paper | Animated S2C | Expanded color modulation emitting **confidence "soft hints"** into a bit-level rateless erasure code. | **~317 kbps** raw goodput (**~2.2×** baseline; 22 KB in ~0.6 s). | **Soft-decision demodulation + rateless codes** eliminate the fixed-rate cliff on unidirectional optical links. |
| **`sz3/libcimbar`** | GitHub Repo (C++17) | Animated S2C | `zstd` -> **Wirehair fountain code** (outer) + **Reed-Solomon & interleaving** (inner); `1024×1024` canvas of `8×8` icon+color tiles (**6–7 bits/tile**). | **~800–850 kbps (~100–106 KB/s)** sustained; up to ~33 MB compressed files. | **Gold-standard grid blueprint**: `zstd` + two-tier FEC (RS + rateless fountain) + hybrid icon+color tiles. |
| **`divan/txqr` & `bc-ur`** | GitHub Repos (Go / C++) | Animated S2C | **LT fountain codes** over animated monochrome QR codes (`bc-ur` adds deterministic CBOR framing). | `txqr`: **~25 kbps**; `bc-ur`: production-proven in air-gapped wallets. | Use **deterministic binary framing** and rateless fountain codes, but replace monochrome QR with dense modulation. |
| **`zxing-cpp/zxing-cpp`** | GitHub Repo (C++20) | Decoder Pipeline | Adaptive local binarization -> finder localization -> projective homography -> grid sampling -> $\text{GF}(2^8)$ Reed-Solomon. | High-speed, industry-standard native decoder resilient to glare/skew. | **Adaptive local normalization** and **sub-pixel homography resampling** are mandatory for reliable camera decoding. |
| **2D Spatial OFDM Pipeline** | Implementation Guide | 60 Hz S2C (v2) | Hermitian-symmetric `ifft2` -> DCO-OFDM ($\mu=0.5, k_{\text{clip}}\approx 3.1\sigma$) -> 2D CP ($4\text{–}8$ cells) -> sRGB OETF pre-distortion -> scattered pilots ($\Delta=4,8$). | Absorbs lens MTF blur & small misalignment; survives `YUV 4:2:0` via luma-only ($Y$) or half-band chroma. | Pre-distort sRGB gamma at Tx, null DC ($\rho<0.06$) & outer MTF ($\rho>0.75$), and equalize phase ramps via 2D pilot interpolation. |
| **60 Hz Sync & ISP Locking** | Implementation Guide | 60 Hz S2C | Display at 20–30 fps, capture at $\ge 60$ fps; $F_n \pmod 3$ border parity for $O(1)$ torn-frame rejection; piecewise mesh homography; lock AE/AF/AWB. | Keeps dense-grid reprojection error $<0.2\text{ px}$ and guarantees $\ge 1$ clean frame per display cycle. | Lock camera exposure ($\le 8.3\text{ ms}$), focus, and AWB; set display brightness to 100% to minimize OLED PWM banding. |
| **Production Stack (`Rust` + `wgpu`)** | Implementation Guide | Cross-Platform | `zstd` -> `cberner/raptorq` (or `catid/wirehair`) -> `daniestevez/ldpc-toolbox` / `AFF3CT` -> `wgpu` Stockham 2D FFT / `kornia-rs`. | RaptorQ: $K+2$ failure $<10^{-6}$; `reed-solomon-simd`: >1 GiB/s; single Rust core targets Python (`PyO3`), Web (`Wasm`/`WebGPU`), & Mobile (`UniFFI`). | Prototype fast in **Python (`NumPy`/`OpenCV`)**, then port the core to **Rust (`PyO3` + `Wasm/WebGPU` + `UniFFI`)**. |
| **Channel Sim & LLR Demapping** | Implementation Guide | Testing & FEC | Linear-light simulator (EOTF -> homography -> rolling shutter -> MTF blur -> RGGB Bayer -> glare/AWGN -> OETF) + Max-Log-MAP LLRs. | Prevents moiré ($\ge 4\text{–}6$ sensor px/tile + $\sigma\approx 0.8\text{ px}$ defocus) and converts glare to $\text{LLR}=0$ erasures. | Build the **synthetic optical channel simulator first** to tune QAM bit-loading and LDPC rates before phone testing. |

---

## Recommended MegaCode v2 Blueprint (60 Hz Screen-to-Camera)

1. **Encoder Pipeline:**
   `Payload` $\rightarrow$ `zstd` compression $\rightarrow$ **RaptorQ** (`cberner/raptorq`, outer rateless fountain) $\rightarrow$ **LDPC** (inner soft-decision FEC + 2D interleaving) $\rightarrow$ **2D-OFDM** (Hermitian symmetric `ifft2`, scattered pilots, DC/HF nulling, 2D CP, luma-only $Y$ or $Y + \text{half-band } Cb/Cr$) $\rightarrow$ **sRGB OETF** $\rightarrow$ Frame with **sub-pixel corner anchors + internal alignment lattice + $F_n \pmod 3$ border parity** at **20–30 fps** on a 60 Hz display.
2. **Decoder Pipeline:**
   **60 fps camera** (AE/AF/AWB locked, exposure $\le 8.3\text{ ms}$) $\rightarrow$ $O(1)$ torn-frame check via border parity $\rightarrow$ Sub-pixel anchor & **piecewise mesh homography** $\rightarrow$ Linearize sRGB $\rightarrow$ **2D FFT** (`wgpu`/GPU) $\rightarrow$ Pilot channel & phase-ramp equalization $\rightarrow$ **Max-Log-MAP LLR** demapping (clamping saturated glare to `LLR = 0`) $\rightarrow$ **LDPC** Belief Propagation $\rightarrow$ **RaptorQ** reconstruction $\rightarrow$ `zstd` decompress.
3. **Development Workflow:**
   Build the **linear-light synthetic channel simulator** and **Python (`NumPy` + `OpenCV` + `raptorq`)** prototype first to validate BER/throughput sweeps, then port the core to **Rust + `wgpu`/Wasm**.
