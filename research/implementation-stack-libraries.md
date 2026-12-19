# Production Open-Source Libraries & Software Stack for MegaCode

This guide evaluates production-grade open-source libraries, bindings, and cross-platform delivery architectures for **MegaCode** across four core subsystems:

1. **Outer Rateless Fountain Codes** (RaptorQ RFC 6330 & Wirehair)
2. **Inner Soft-Decision LDPC & Reed-Solomon FEC** (Erasure + Error Correction)
3. **Fast 2D FFT, GPU Compute & Camera/Vision Pipelines** (CPU SIMD, Vulkan/Metal/CUDA, WebGPU, OpenCV)
4. **Cross-Platform Delivery** (Browser + iOS + Android + Python R&D)

---

## 1. RaptorQ (RFC 6330) & Wirehair (Outer Rateless Fountain Layer)

In an animated screen-to-camera optical link, frames are dropped, partially occluded, or arrive out of order. A rateless **Fountain Code** lets the transmitter emit an unbounded stream of repair symbols so the receiver can reconstruct the payload from *any* $K + \epsilon$ decoded frames without a feedback channel.

| Library / Package | Repo / Registry | Language | License | Standard / Algorithm | Throughput & Overhead | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`raptorq`** (crate) | [`cberner/raptorq`](https://github.com/cberner/raptorq) | Rust | **Apache-2.0** | RFC 6330 (RaptorQ) | ~490+ Mbit/s (1280B packets); $K+2$ symbols $<10^{-6}$ failure | Sparse-matrix inactivation solver over $\text{GF}(256)$; supports OTI & Payload IDs. |
| **`wirehair`** | [`catid/wirehair`](https://github.com/catid/wirehair) | C / C++ | **BSD-3-Clause** | Custom $\mathcal{O}(N)$ Fountain | Multi-Gbps on modern CPUs; ~1–3% overhead | Clean C API + move-only C++ RAII wrappers (`wirehair.hpp`), CMake `find_package`. |
| **`OpenRQ`** | [`openrq-team/OpenRQ`](https://github.com/openrq-team/OpenRQ) | Java | **Apache-2.0** | RFC 6330 (RaptorQ) | JVM-bound; `java.nio` ByteBuffer support | Best pure-JVM option for Android/server if avoiding NDK/JNI. |
| **`raptorq`** (PyPI) | [`pypi.org/project/raptorq`](https://pypi.org/project/raptorq/) | Python (Rust) | **Apache-2.0** | RFC 6330 (RaptorQ) | Native Rust speed via `PyO3` / `maturin` | Ideal for Python simulation harnesses sharing exact behavior with Rust core. |
| **`pyraptorq`** / **`python-libraptorq`** | [`pyraptorq`](https://pypi.org/project/pyraptorq/) / [`python-libraptorq`](https://pypi.org/project/python-libraptorq/) | Python (C++) | See upstream | RFC 6330 (`libRaptorQ`) | Native C++ speed | Pre-built wheels for Linux/macOS/Windows (`pyraptorq`) or CFFI (`python-libraptorq`). |
| **`@raptorqr/core`** & **`@raptorqr/raptorq-wasm`** | [`@raptorqr/core`](https://www.npmjs.com/package/@raptorqr/core) | JS / Wasm | See npm | RFC 6330 (RaptorQ) | Near-native Wasm | Pre-packaged Wasm codec + packetizer for Browser/Node/Edge. |

### Key Trade-offs: RaptorQ vs. Wirehair
- **Standardization & IP / Patent Posture:**
  - **RaptorQ (RFC 6330)** is an IETF/3GPP/ATSC 3.0 standard. Core patents are held by **Qualcomm** (ex-Digital Fountain). Qualcomm's IETF IPR disclosures generally state enforcement is targeted at wide-area wireless/cellular devices, which leaves short-range optical/wired/custom protocols in a relatively favorable posture, though commercial legal review is still advised.
  - **Wirehair** is *not* an RFC standard, has a permissive **BSD-3-Clause** license, and is significantly simpler and faster in pure software ($\mathcal{O}(N)$ sparse hybrid LDPC/LT). However, some practitioners note conceptual overlap with fountain-code patents.
- **Recommendation for MegaCode:** Use **`cberner/raptorq`** if you want **Rust-native** memory safety, **Wasm** portability without Emscripten, and **PyO3** Python bindings out of the box. Use **`catid/wirehair`** if you build a **C++20** core and need maximum raw Gbps throughput with minimal API ceremony.

---

## 2. LDPC & Reed-Solomon (Inner Soft-Decision & Burst-Error FEC)

Each optical frame suffers from camera sensor noise, lens blur, rolling-shutter distortion, and localized specular glare. MegaCode needs **soft-decision LDPC** (operating on Log-Likelihood Ratios, LLRs) to extract coding gain near the Shannon limit, and/or **Reed-Solomon** for deterministic burst/erasure recovery.

### 2.1 LDPC & Comprehensive FEC Toolboxes

| Library | Repo / Crate | Language | License | Soft-Decision / Algorithms | Acceleration | Best Use Case |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`AFF3CT`** | [`aff3ct/aff3ct`](https://github.com/aff3ct/aff3ct) | C++11/14/17 | **MIT** | **Yes (LLRs):** LDPC (5G NR QC-LDPC, SPA, Min-Sum, Normalized/Offset Min-Sum), Polar (CA-SCL, SC, BP), Turbo, BCH, RS | **SSE, AVX, ARM NEON**, OpenMP, 8/16-bit fixed-point | **Gold standard** for C++ FEC simulation & SDR pipelines (hundreds of Mb/s to multi-Gb/s). |
| **`ldpc-toolbox`** | [`daniestevez/ldpc-toolbox`](https://github.com/daniestevez/ldpc-toolbox) | Rust | **MIT OR Apache-2.0** | **Yes (LLRs):** Belief Propagation & Min-Sum variants; CCSDS & DVB-S2 codes + custom parity-check design | Native Rust | Rust-native soft-decision LDPC decoding and parity-check matrix tooling. |
| **`labrador-ldpc`** | [`adamgreig/labrador-ldpc`](https://github.com/adamgreig/labrador-ldpc) | Rust (`no_std`) | **MIT** | CCSDS telecommand/telemetry LDPC | Compact RAM profile (`no_std`) | Embedded / Wasm environments with strict memory constraints. |

### 2.2 Reed-Solomon (Erasure & Error Correction)

> [!IMPORTANT]
> **Erasure Coding vs. Error Correction:** Libraries like `klauspost/reedsolomon`, `reed-solomon-simd`, and `reed-solomon-erasure` are **erasure-only** codecs—they reconstruct *known* missing shards (e.g., dropped frames or CRC-failed sub-blocks). To correct *unknown* corrupted bytes inside a frame without a separate CRC, you need full **error-correcting** RS (e.g., `libcorrect`, `schifra`, or `AFF3CT`).

| Library | Repo / Crate | Language | License | Mode & Field | Performance & SIMD | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`reed-solomon-simd`** | [`AndersTrier/reed-solomon-simd`](https://github.com/AndersTrier/reed-solomon-simd) | Rust | **MIT AND BSD-3-Clause** | **Erasure** ($\text{GF}(2^{16})$, Leopard-RS $\mathcal{O}(n \log n)$, up to 65,535 shards) | **AVX2, SSSE3, NEON**; ~10.24 GiB/s encode, ~1.30–1.42 GiB/s decode (1024:1024) | Best Rust erasure codec for large shard counts. |
| **`klauspost/reedsolomon`** | [`klauspost/reedsolomon`](https://github.com/klauspost/reedsolomon) | Go | **MIT** | **Erasure** ($\text{GF}(2^8)$ + Leopard $\text{GF}(2^{16})$) | **SSSE3, AVX2, GFNI, NEON** assembly; tens of GB/s | Best-in-class Go backend/server erasure coding. |
| **`reed-solomon-erasure`** | [`darrenldl/reed-solomon-erasure`](https://github.com/darrenldl/reed-solomon-erasure) | Rust (+ opt. C) | **MIT** | **Erasure** ($\text{GF}(2^8)$, Vandermonde/Cauchy) | Optional C SIMD | Good for small shard counts ($\le 255$) in Rust. |
| **`libcorrect`** | [`quiet/libcorrect`](https://github.com/quiet/libcorrect) | C | **BSD** | **Error Correction:** Convolutional + Reed-Solomon | Portable C | Permissive drop-in replacement for LGPL `libfec`. |
| **`schifra`** | [`ArashPartow/schifra`](https://github.com/ArashPartow/schifra) | C++ | **GPLv2** (non-comm) / **Paid Commercial** | **Error Correction:** Standard, shortened, punctured, interleaved, product RS | Template-heavy C++ | **Avoid for commercial/open-source permissive stacks** due to dual license. |

---

## 3. Fast 2D FFT, GPU Compute & Image Processing

MegaCode's physical layer (2D OFDM / frequency-domain pilot & sync detection) and vision pipeline (perspective rectification via homography) run at **30–60 FPS**. CPU-GPU data copies (`mapAsync` / `glReadPixels`) are the #1 latency killer.

### 3.1 2D FFT Libraries

| Library | Repo / Package | Language / API | License | Backends / SIMD | Performance & Key Features |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`VkFFT`** | [`DTolm/VkFFT`](https://github.com/DTolm/VkFFT) | C (bindings: `pyvkfft`, `vkfft-rs`) | **MIT** | **Vulkan, CUDA, Metal, HIP, OpenCL, Level Zero** | 1D/2D/3D C2C/R2C/C2R/R2R; FP16/FP32/FP64; Stockham + Rader/Bluestein; **kernel merging** (fuses FFT + convolution + IFFT); matches/beats `cuFFT`. |
| **`RustFFT` + `realfft` + `ndrustfft`** | [`ejmahler/RustFFT`](https://github.com/ejmahler/RustFFT) / [`HEnquist/realfft`](https://github.com/HEnquist/realfft) / [`preiter93/ndrustfft`](https://github.com/preiter93/ndrustfft) | Rust (`ndarray` integration) | **MIT OR Apache-2.0** (`ndrustfft`: MIT) | **AVX/FMA, SSE4.1, NEON, Wasm `simd128`** | Pure-Rust $\mathcal{O}(n \log n)$ for arbitrary/prime sizes; `realfft` halves work for real inputs. **Wasm caveat:** compile with `-C target-feature=+simd128` (no runtime detection in Wasm). |
| **`FFTW3`** | [`fftw.org`](https://www.fftw.org/) | C | **GPLv2+** / **~$12.5k Commercial** | **AVX/AVX2/AVX-512, SSE, NEON**, OpenMP/pthreads | Runtime planner + *Wisdom* caching. **Licensing blocker** for proprietary apps unless purchasing MIT commercial license or using Intel MKL's `fftw3` wrapper. |
| **WebGPU Compute (`wgpu` / `wgsl_fft`)** | [`gfx-rs/wgpu`](https://github.com/gfx-rs/wgpu) / [`wgsl_fft`](https://docs.rs/wgsl_fft) | Rust + WGSL | **MIT OR Apache-2.0** | **Browser WebGPU, Vulkan, Metal, DX12, WebGL2 fallback** | Separable 2D FFT (Row FFT $\rightarrow$ Transpose $\rightarrow$ Col FFT) using `var<workgroup>` shared memory; keeps entire vision+FFT pipeline on GPU. |
| **`NumPy` / `scipy.fft`** | `numpy` / `scipy` | Python (C/Fortran) | **BSD-3-Clause** | PocketFFT + SIMD | Ideal for offline algorithm prototyping and golden test-vector generation. |

### 3.2 Camera Ingestion, Homography (`warpPerspective`), & Image Processing

- **Browser 60 FPS Camera Pipeline (Zero-Copy):**
  1. Capture frames via `MediaStreamTrackProcessor` / **WebCodecs `VideoFrame`**.
  2. Ingest into WebGPU using `device.importExternalTexture({ source: videoFrame })` (recreate `GPUBindGroup` per frame; call `videoFrame.close()` after GPU submit).
  3. Sample in WGSL via `texture_external` + `textureSampleBaseClampToEdge()`—hardware handles YUV$\rightarrow$RGB conversion without CPU readback.
  4. Run homography warp, 2D FFT, and soft-demapping directly in WGSL compute shaders (`texture_storage_2d` / `STORAGE` buffers), only reading back compact **LLRs or decoded symbols** to Wasm/CPU.
- **Native Computer Vision & Perspective Warping:**
  - **`OpenCV`** (`opencv/opencv`, **Apache-2.0** since v4.5.0): Battle-tested `cv::warpPerspective` and `cv::dft`. For browser use, compile **`opencv.js`** from source with **Wasm SIMD + Threads** (`SharedArrayBuffer` requiring `COOP`/`COEP` headers) and explicitly call `mat.delete()` to avoid Emscripten heap leaks.
  - **`kornia-rs`** (`kornia/kornia-rs`, **Apache-2.0**): Rust-native 3D/2D computer vision with `warp_perspective`, homography, camera models, CPU NEON SIMD, and CUDA dispatch—eliminates C++/Emscripten overhead in a Rust stack.
  - **`imageproc`** (`image-rs/imageproc`, **MIT**): Lightweight 2D filtering, gradients, and basic transforms in pure Rust.

---

## 4. Cross-Platform Delivery Comparison

MegaCode must run in **Web Browsers**, **iOS**, and **Android**, while supporting rapid **Python** algorithm iteration.

| Dimension | Option A: **Rust + Wasm + `wgpu` + `UniFFI`** *(Recommended)* | Option B: **C++20 + Emscripten + Dawn/Native** | Option C: **Python Prototype $\rightarrow$ Rust Core (`PyO3`/`maturin`)** |
| :--- | :--- | :--- | :--- |
| **Memory & Thread Safety** | Compile-time guaranteed (no data races / UAF in FEC or buffer code). | Manual discipline (ASan/TSan required). | Python R&D $\rightarrow$ safe Rust production core. |
| **Browser (Wasm + GPU)** | First-class `wasm32-unknown-unknown` + `wasm-bindgen`; small binary; `wgpu` maps to WebGPU/WebGL2. | Emscripten adds POSIX/heap emulation bloat; OpenCV.js requires COOP/COEP for threads. | Same as Option A once ported to Rust. |
| **iOS & Android** | **`UniFFI`** auto-generates idiomatic **Swift** and **Kotlin** bindings from one Rust crate. | Manual **JNI** (Android) + **Objective-C++/Swift interop** (iOS) or SWIG boilerplate. | Same as Option A; `UniFFI` handles mobile FFI. |
| **FEC & Vision Ecosystem** | `raptorq`, `reed-solomon-simd`, `ldpc-toolbox`, `RustFFT`, `kornia-rs`, `wgpu`. | `AFF3CT`, `wirehair`, `VkFFT`, `OpenCV` (strongest legacy C++ DSP/CV). | `NumPy`/`scipy.fft`/`OpenCV` for R&D; `PyO3` + `maturin` exposes Rust core to Python. |
| **Build & Packaging** | Unified `Cargo.toml` workspace. | Fragmented CMake + vcpkg/Conan + NDK + Emscripten SDK. | `maturin publish` for Python wheels + `cargo` for Wasm/mobile. |

---

## 5. Recommended MegaCode Production Architecture

Adopt **Option C $\rightarrow$ Option A** (**Python Prototype $\rightarrow$ Unified Rust Core**):

1. **R&D & Golden Vectors (Python):** Prototype channel models, 2D OFDM pilot structures, and soft-demapping in `NumPy` / `scipy.fft` / `OpenCV`.
2. **Unified Core (`megacode-core` in Rust):**
   - **Outer Rateless FEC:** `cberner/raptorq` (Apache-2.0) for RFC 6330 compliance (or `reed-solomon-simd` for fixed-block $\text{GF}(2^{16})$ erasure coding).
   - **Inner Soft-Decision FEC:** `daniestevez/ldpc-toolbox` (MIT/Apache-2.0) for LLR Belief Propagation / Min-Sum (or `quiet/libcorrect` via C FFI if convolutional + RS error correction is needed).
   - **2D FFT & GPU Pipeline:** `wgpu` compute shaders (WGSL Stockham 2D FFT + perspective rectification) for Browser/iOS/Android; `RustFFT` + `realfft` + `ndrustfft` (compiled with `+simd128` on Wasm) as CPU fallback and for unit tests.
   - **Homography / CV:** `kornia-rs` (CPU/CUDA) or custom WGSL perspective-warp shader fed by `importExternalTexture` (`VideoFrame`) on Web, `AVFoundation`/Metal on iOS, and `CameraX`/Vulkan on Android.
3. **Multi-Target Packaging:**
   - **Python Testbed:** `PyO3` + `maturin` so Python test suites validate the exact Rust codec bit-for-bit.
   - **Browser:** `wasm-bindgen` + `wasm32-unknown-unknown` (`+simd128`) + WebGPU.
   - **iOS & Android:** Mozilla `UniFFI` generating Swift & Kotlin bindings.
