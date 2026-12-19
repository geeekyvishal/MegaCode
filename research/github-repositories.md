# Open-Source GitHub Repositories Research: High-Capacity Barcodes & Animated Visual Transfer

This document surveys five notable open-source GitHub repositories spanning **high-density color matrix barcodes**, **animated optical file transfer**, **air-gapped structured binary protocols**, and **production 2D decoder pipelines**. Each entry captures verified repository metadata, architectural mechanisms, real-world performance, and concrete design lessons for **MegaCode**.

---

## 1. `sz3/libcimbar` (Color-Icon-Matrix Barcode)

- **Repository URL:** [https://github.com/sz3/libcimbar](https://github.com/sz3/libcimbar)
- **Primary Language:** C++17 (with WebAssembly builds, Python proof-of-concept parent `sz3/cimbar`, Android app `sz3/cfc`, and iOS app `Lumen`)
- **License / Status:** Mozilla Public License 2.0 (`MPL-2.0`); actively maintained reference implementation for high-speed air-gapped screen-to-camera transfer.

### How It Solves It
- **Visual Format & Modulation:** Encodes data in a dense `1024×1024` pixel canvas composed of `8×8` pixel sub-tiles. Rather than relying solely on monochrome modules or raw color values, each tile encodes:
  - **4 shape/icon bits:** Selected from a dictionary of 16 distinct reference sub-tile patterns.
  - **2–3 color bits:** 4-color mode (2 bits) for standard lighting or 8-color mode (3 bits) in dark-mode backlit screen setups—yielding up to **7 bits per tile**.
- **Error Correction & Compression:** Combines **zstd** pre-compression with a two-layer FEC stack:
  - **Inner ECC:** Frame-level **Reed-Solomon** codes plus data interleaving to repair localized blur, glare, and sub-1% symbol error rates within each captured frame.
  - **Outer FEC:** **Wirehair** rateless fountain codes split the compressed file into an endless stream of order-independent packets so dropped frames, out-of-order captures, or partial frame losses do not stall transfer.
- **Decoder Pipeline:**
  1. Capture frame via OpenCV (targeting ≥ `700×700` effective resolution) and convert/threshold.
  2. Locate corner alignment anchors using a symmetric **`1:1:4:1:1`** ratio profile to compute a perspective transform and warp the matrix back to an upright grid.
  3. Slice the normalized grid into tiles; classify each tile's 4 icon bits via **image-hashing / Hamming distance** against the 16-symbol dictionary and its 2–3 color bits via average RGB/color-space bucketing.
  4. Reverse interleaving, run Reed-Solomon decoding, feed valid chunks into Wirehair, and decompress with zstd.

### What It Achieved
- **Throughput:** ~**800–850 kbps (~100–106 KB/s)** sustained optical transfer under good screen-to-smartphone focus.
- **Payload Size & Usability:** Supports files up to **~33 MB** (post-compression), with a practical sweet spot of a few megabytes for handheld camera scanning.

### Key Lessons for MegaCode
- **Hybrid Shape + Color Modulation:** Combining perceptual icon hashing (Hamming distance on sub-tiles) with a small, well-separated color palette (4–8 colors) gives higher bit density than monochrome QR while remaining far more resilient to camera white-balance/color-bleed than 16–32 color palettes.
- **Two-Tier FEC (Inner RS + Outer Fountain):** Inner Reed-Solomon cleans up intra-frame optical noise so frames don't get discarded over a few bad tiles, while outer rateless fountain codes (Wirehair) eliminate retransmission and frame-sync overhead.
- **Pre-Compression Matters:** Compressing payloads with `zstd` before fountain encoding directly multiplies effective optical throughput.

---

## 2. `jabcode/jabcode` (Just Another Bar Code)

- **Repository URL:** [https://github.com/jabcode/jabcode](https://github.com/jabcode/jabcode)
- **Primary Language:** C (C11 reference library + sample reader/writer CLI tools; community ports exist such as Go `srlehn/jabcode`)
- **License / Status:** GNU Lesser General Public License v2.1 (`LGPL-2.1`); official reference implementation of **ISO/IEC 23634:2022**.

### How It Solves It
- **Visual Format & Cascading Geometry:** JAB Code increases static 2D barcode density using polychrome modules (**4, 8, 16, or 32 colors** derived from CMYK/RGB spaces) and modular symbol cascading:
  - **1 Master Symbol:** Contains **four corner finder patterns** for localization, orientation, and perspective correction, plus global metadata.
  - **Up to ~60–61 Slave Symbols:** Docked horizontally or vertically along matching-size edges (forming rectangles, L-shapes, T-shapes, or U-shapes) without needing their own corner finder patterns.
  - **Symbol Versions:** Ranges from Version 1 (`21×21` modules) up to Version 32 (`145×145` modules) per symbol.
- **Error Correction:** Uses **LDPC (Low-Density Parity-Check)** forward error correction with user-configurable redundancy percentages.
- **Color Calibration & Decoder Pipeline:** Embeds reference color calibration modules within the matrix/finder structure so the decoder can dynamically normalize for printer ink variance, ambient lighting shifts, and camera sensor response before quantizing module colors and running LDPC decoding.

### What It Achieved
- **Payload Size & Usability:** Standardized as **ISO/IEC 23634** for high-capacity static documents—capable of storing **thousands of bytes** (e.g., digital certificates, cryptographic signatures, and biometric templates like photos/fingerprints) in a single printable/displayable multi-symbol code without a network lookup.

### Key Lessons for MegaCode
- **In-Band Color Calibration:** Any color-encoded barcode exposed to varied screens, printers, or ambient lighting *must* include known reference color patches inside the frame so the decoder can calibrate color thresholds per frame.
- **LDPC vs. Reed-Solomon:** LDPC provides strong FEC for large block payloads with configurable overhead, though for animated streaming MegaCode may still want lightweight RS per frame + rateless outer codes.
- **Flexible Aspect Ratios:** Master/slave docking shows how to adapt barcode geometry to non-square viewports (e.g., 16:9 widescreen displays), though for screen-to-camera video transfer a single unified widescreen grid with distributed alignment anchors is simpler than docked sub-symbols.

---

## 3. `divan/txqr` (Transfer Data via Animated QR Codes)

- **Repository URL:** [https://github.com/divan/txqr](https://github.com/divan/txqr)
- **Primary Language:** Go (cross-compiled to native Android `.aar` and iOS `.framework` via `gomobile`, plus browser/Wasm simulations via GopherJS & Vecty)
- **License / Status:** MIT License (`MIT`); influential open-source proof-of-concept and Go library for fountain-coded animated QR transfer.

### How It Solves It
- **Core Protocol:** Replaces naive looping of sequential QR chunks (where missing a single frame forces waiting for an entire cycle) with **Luby Transform (LT) fountain codes**.
- **Rateless Streaming:** A payload of $K$ source blocks is encoded into a virtually infinite stream of randomized encoded blocks ("drops"). The receiver only needs to capture slightly more than $K$ distinct blocks ($K + \epsilon$) in **any order** to reconstruct the original data.
- **Visual Format & Transport:** Renders each drop as a standard monochrome **QR code** (supporting up to QR Version 40, with configurable `-split` byte chunk sizes and frame rates such as 5 fps in `txqr-gif`). Standard QR Reed-Solomon ECC protects each individual frame.

### What It Achieved
- **Throughput:** Real-world benchmarks typically achieve **tens of kbps (e.g., ~25 kbps)** for small-to-medium payloads (around ~13 KB in mobile test setups), bounded primarily by display refresh rate, camera autofocus/exposure, and per-frame QR decode latency.
- **Usability:** Eliminates frame-rate synchronization bugs (aliasing between screen FPS and camera FPS) because randomized LT drops avoid periodic lockstep misses.

### Key Lessons for MegaCode
- **Rateless Fountain Codes Are Mandatory for Unidirectional Optical Links:** Without feedback channels (ACK/NACK), LT or Raptor/Wirehair fountain codes are the cleanest way to tolerate camera frame drops and asynchronous start/stop scanning.
- **Monochrome QR Ceiling:** Standard QR codes leave huge visual bandwidth unused (only 1 bit/module, heavy finder/timing overhead, and ~25 kbps practical ceiling). Beating `txqr` by 10–30× requires custom high-density visual modulation (like `libcimbar`'s icon+color tiles or dense multi-level grids).
- **Browser/Mobile Tooling:** Providing a lightweight simulation/benchmarking harness (like `txqr`'s `txqr-gif` and GopherJS tester) makes it easy to tune chunk size, ECC level, and FPS empirically.

---

## 4. `BlockchainCommons/bc-ur` (Uniform Resources / Animated QRs)

- **Repository URL:** [https://github.com/BlockchainCommons/bc-ur](https://github.com/BlockchainCommons/bc-ur)
- **Primary Language:** C++ reference implementation (with ecosystem ports in Swift `URKit`, Rust `bc-ur-rust`, Python `foundation-ur-py`, Java `bc-ur-java`, and TypeScript `bc-ur-ts`)
- **License / Status:** BSD-2-Clause Plus Patent License; production standard (`BCR-2020-005`) widely deployed across air-gapped hardware and software cryptocurrency wallets.

### How It Solves It
- **Structured Serialization (`CBOR` / `dCBOR`):** Binary payloads (such as Partially Signed Bitcoin Transactions, XPUBs, and seeds) are serialized deterministically using **CBOR** (`dCBOR`).
- **Text-Safe Encoding (`Bytewords`):** Encodes CBOR bytes into `Bytewords` (4-letter English words or a compact 2-character-per-byte minimal representation) wrapped in a URI-compatible envelope (`ur:type/...`).
- **Animated QR Fountain Codes:** To overcome QR's ~3 KB binary limit, multi-part URs use **Luby Transform (LT) fountain codes** to split payloads into rateless fragments displayed as animated QR sequences. Receivers can start scanning mid-loop, drop frames, and reconstruct the CBOR object out of order.

### What It Achieved
- **Real-World Adoption:** Became the de facto open standard for air-gapped wallet interoperability (Blockchain Commons' Gordian architecture), proving that animated fountain-coded optical transfer works reliably on low-power embedded hardware cameras and diverse smartphone screens in production.

### Key Lessons for MegaCode
- **Deterministic Framing & Typed Payloads:** Wrapping payloads with a compact typed header/checksum (similar to `ur:type/...` + deterministic binary framing) makes it straightforward to support metadata (filename, MIME type, total size, hash) and verify integrity before writing output.
- **Cross-Platform Simplicity:** Keeping the core codec in portable C++ (or Rust) with clean C-ABI/FFI boundaries enables WebAssembly, mobile, and CLI targets from a single codebase.

---

## 5. `zxing-cpp/zxing-cpp` (Zebra Crossing C++ Barcode Library)

- **Repository URL:** [https://github.com/zxing-cpp/zxing-cpp](https://github.com/zxing-cpp/zxing-cpp)
- **Primary Language:** C++20 (with a C++17-compatible public API)
- **License / Status:** Apache License 2.0 (`Apache-2.0`); actively maintained, high-performance industry-standard 1D/2D barcode reader and writer.

### How It Solves It
- **Multi-Stage Decoder Pipeline (`ReadBarcodes()`):**
  1. **Luminance Extraction:** Converts RGB/RGBA/Grayscale input into a `LuminanceSource` grayscale plane.
  2. **Adaptive Local Binarization:** Uses local block-average / hybrid adaptive thresholding rather than global thresholds to produce a clean `BitMatrix`, surviving uneven screen glare, shadows, and low-contrast captures.
  3. **Localization & Perspective Transform:** Detects symbology-specific finder patterns (e.g., QR's three corner squares, Data Matrix's L-shaped timing borders), computes a **projective homography matrix**, and resamples the warped region onto an orthogonal module grid.
  4. **Demodulation & Algebraic ECC:** Extracts codewords and applies **Galois Field ($\text{GF}(2^8)$) Reed-Solomon** syndrome decoding to locate and correct byte errors and erasures.
- **Symbology Breadth:** Supports QR Code (Model 1/2, Micro QR, rMQR), Data Matrix (ECC200), Aztec, PDF417, MaxiCode, and major 1D retail/logistics formats.

### What It Achieved
- **Performance & Reliability:** Widely adopted in production mobile, desktop, and embedded scanners because its adaptive binarizer and sub-pixel homography grid sampler handle extreme skew, perspective distortion, and poor lighting far better than naive thresholding.

### Key Lessons for MegaCode
- **Adaptive Local Binarization Is Non-Negotiable:** Screen-to-camera capture routinely suffers from hotspots, moiré, and uneven ambient light; global thresholding fails immediately. Using block-adaptive binarization (or local color normalization) is essential.
- **Sub-Pixel Homography & Grid Resampling:** Accurate corner/anchor localization followed by projective transformation and center-of-module sampling is the single biggest lever for clean demodulation at high grid densities.
