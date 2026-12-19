<div align="center">

# MegaCode

**High-capacity optical data transfer for screen-to-camera links — zero app install.**

Encode files into dense **4-color CMYK / 8-color RGB barcodes** (up to **6.7× QR** raw binary + `zstd`) or **animated 2D-OFDM video streams**, and decode them live on any smartphone camera via **Rust → WebAssembly**.

<br />

[![Live Generator](https://img.shields.io/badge/Live_Demo-Generator-2563EB?style=for-the-badge&logo=render&logoColor=white)](https://megacode-290h.onrender.com/player.html)
[![Live Scanner](https://img.shields.io/badge/Live_Demo-Phone_Scanner-10B981?style=for-the-badge&logo=googlechrome&logoColor=white)](https://megacode-290h.onrender.com/scanner.html)
<br />

[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Rust](https://img.shields.io/badge/Rust-Core-000000?style=flat-square&logo=rust&logoColor=white)](https://www.rust-lang.org/)
[![WebAssembly](https://img.shields.io/badge/WebAssembly-Scanner-654FF0?style=flat-square&logo=webassembly&logoColor=white)](https://webassembly.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E?style=flat-square)](LICENSE)

<br />

[Live Demo](https://megacode-290h.onrender.com/player.html) · [Showcase](#showcase) · [Why MegaCode](#why-megacode) · [Capacities](#capacity-comparison) · [Quick Start](#quick-start) · [CLI](#cli-reference)

</div>

---

## Showcase

<table>
  <tr>
    <td align="center" width="50%">
      <img src="sample/A_Auction.cpp.megacode.png" alt="Static CMYK MegaCode sample" width="300" />
      <br /><br />
      <strong>Static Color Mode</strong><br />
      <sub><code>A_Auction.cpp</code> (3,952 B) in a single <code>128×128</code> 4-Color CMYK code<br /><code>ecc_rate=rugged</code> · 4-side calibration · <code>zstd</code> compressed</sub>
    </td>
    <td align="center" width="50%">
      <img src="demo_gif/megacode_preview.gif" alt="Animated 2D-OFDM MegaCode preview" width="300" />
      <br /><br />
      <strong>Animated 2D-OFDM Mode</strong><br />
      <sub>2D Spatial DCO-OFDM frames with scattered pilots,<br />cyclic prefix, and RaptorQ fountain codes</sub>
    </td>
  </tr>
</table>

---

## Why MegaCode

| | What It Does |
| :--- | :--- |
| **Up to 6.7× QR Density** | Single `900×900 px` frame stores **13.1 KB** (4-color CMYK) or **19.8 KB** (8-color RGB) raw binary — **4.4×–6.7×** a max-size standard QR code (`V40-L`), *before* `zstd` compression. |
| **Built for Real Cameras** | 4-side palette calibration bars with local gradient interpolation, per-shot noise variance estimation, and a fast 4-neighbor CMI deconvolution fallback to combat screen-to-camera color bleed. |
| **Selectable LDPC ECC** | Custom 4-cycle-free systematic PEG LDPC (`n = 2048`) with 2D interleaving and soft-decision Normalized Min-Sum BP: `high` (0.81), `balanced` (0.66), or `rugged` (0.50). |
| **Zero-Install Scanner** | Pure-Rust decoder compiled to **WebAssembly** runs live inside mobile browsers over HTTPS — no app store download required. |
| **Dual Mode** | Pairs a self-contained static color barcode (`MGCS` + filename + CRC-32) with an animated 2D-OFDM + RaptorQ streaming codec in one repository. |

---

## Capacity Comparison

> **Single static symbol** (raw binary bytes *before* `zstd` compression — text/code typically expands **3–5×** further):

| Format | Symbol Size | Usable Binary | vs. QR V40-L | Compression |
| :--- | :---: | :---: | :---: | :---: |
| **Standard QR** *(V40-L, 7% ECC)* | 177×177 | 2,953 B | 1.0× | No |
| **Standard QR** *(V40-Q, 25% ECC)* | 177×177 | 1,663 B | — | No |
| **JAB Code (4-color)** *(V32)* | 145×145 | ~3–5 KB | ~1.5–2× | No |
| **Cimbar (4-color, 16 shapes)** | 1024×1024 px | ~7,500 B | ~2.5× | `zstd` |
| **HiQ / 3-Layer RGB QR** *(V40-L)* | 177×177 | ~8,859 B | ~3.0× | Varies |
| **MegaCode 4-Color** *(256×256 aligned)* | 900×900 px | **13,104 B** | **4.4×** | `zstd` |
| **MegaCode 8-Color** *(256×256 aligned)* | 900×900 px | **19,760 B** | **6.7×** | `zstd` |

<details>
<summary><strong>View all MegaCode static presets &amp; ECC rates</strong></summary>
<br />

| Preset | Image Size | `high` *(0.81)* | `balanced` *(0.66)* | `rugged` *(0.50)* |
| :--- | :---: | :---: | :---: | :---: |
| 128×128 4-Color CMYK | 644×644 px | 3,328 B | 2,720 B | 2,048 B |
| 160×160 4-Color CMYK | 772×772 px | 5,200 B | 4,250 B | 3,200 B |
| 192×192 4-Color CMYK | 900×900 px | 7,488 B | 6,120 B | 4,608 B |
| 256×256 4-Color CMYK (Aligned) | 900×900 px | 13,104 B | 10,710 B | 8,064 B |
| 128×128 8-Color RGB | 644×644 px | 4,992 B | 4,080 B | 3,072 B |
| 160×160 8-Color RGB | 772×772 px | 7,696 B | 6,290 B | 4,736 B |
| 256×256 8-Color RGB (Aligned) | 900×900 px | 19,760 B | 16,150 B | 12,160 B |

<sub>Subtract 14 bytes + UTF-8 filename length for the <code>MGCS</code> packet header.</sub>

</details>

---

## Quick Start

### Try It Live (Zero Setup)

* **Generator (`player.html`):** [megacode-290h.onrender.com/player.html](https://megacode-290h.onrender.com/player.html)
* **Phone Scanner (`scanner.html`):** [megacode-290h.onrender.com/scanner.html](https://megacode-290h.onrender.com/scanner.html)

> **Tip:** Open the generator on your laptop, pick a preset + **ECC Rate** (`Balanced` or `Rugged` recommended), and scan straight from your phone camera.

### 1. Clone & Install

```bash
git clone https://github.com/geeekyvishal/MegaCode.git
cd MegaCode

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Run Locally (Generator + Phone Scanner)

```bash
# Generator UI -> http://localhost:8080/player.html
python -m megacode.web_server

# HTTPS for mobile camera access -> https://<your-lan-ip>:8443/scanner.html
python -m megacode.web_server --https
```

> **Tip:** Match the **Grid Preset** and **ECC Rate** in `scanner.html` to `player.html`. Start with **`Balanced`** or **`Rugged`** for handheld phone scans.

### 3. Deploy Your Own Instance

This repository includes a [`Dockerfile`](Dockerfile) and [`render.yaml`](render.yaml) ready for **Render**, **Railway**, or **Fly.io** (with automatic HTTPS):

1. Open [Render](https://render.com) → **New → Blueprint**.
2. Select **`geeekyvishal/MegaCode`** and click **Deploy**.
3. Open `https://<your-app>.onrender.com/player.html` and `/scanner.html`.

---

## Architecture

```mermaid
flowchart LR
    subgraph Static["Static Color Pipeline"]
        direction LR
        A["File"] --> B["zstd + MGCS + CRC-32"]
        B --> C["PEG LDPC + Interleave"]
        C --> D["CMYK / RGB8 + 4-Side Bars"]
        D -->|"Camera"| E["Rust WASM"]
        E --> F["Homography + Gradient Calib"]
        F --> G["Min-Sum BP + CMI Deconv"]
        G --> H["Recovered File"]
    end

    subgraph Stream["Animated 2D-OFDM Pipeline"]
        direction LR
        S1["File"] --> S2["zstd + RaptorQ"]
        S2 --> S3["2D DCO-OFDM + Pilots"]
        S3 --> S4["HTML5 / MP4"]
        S4 --> S5["2D-FFT + RaptorQ + SHA-256"]
    end
```

---

## CLI Reference

```bash
# Decode the included sample
megacode decode-static sample/A_Auction.cpp.megacode.png --out A_Auction.cpp \
  --grid-size 128 --num-colors 4 --ecc-rate rugged

# Encode a static 4-color barcode
megacode encode-static input.bin --out code.png \
  --grid-size 128 --num-colors 4 --ecc-rate balanced

# Encode a dense 256×256 aligned barcode
megacode encode-static input.bin --out code256.png \
  --grid-size 256 --cell-px 3 --num-colors 4 --alignment-step 64 --ecc-rate balanced

# Encode / decode a 1 MB animated 2D-OFDM stream
megacode encode --demo-1mb --out ./out_stream --fps 25 --mp4
megacode decode recorded.mp4 --meta ./out_stream/meta.json --out recovered.bin
```

<details>
<summary><strong>Rebuild Rust WASM &amp; run tests</strong></summary>
<br />

```bash
# Rebuild WebAssembly bundle (requires wasm32-unknown-unknown + wasm-bindgen-cli)
cd rust
cargo build -p megacode-wasm --target wasm32-unknown-unknown --release
wasm-bindgen --target web --out-dir ../web/pkg \
  target/wasm32-unknown-unknown/release/megacode_wasm.wasm

# Rust unit tests
cargo test -p megacode-core

# Python unit & E2E tests
cd .. && pytest -v
```

</details>

<details>
<summary><strong>Project structure</strong></summary>
<br />

```text
MegaCode/
├── megacode/      # Python codecs, CLI, and HTTP/HTTPS web server
├── rust/          # Pure-Rust decoder core (megacode-core) + WASM bindings (megacode-wasm)
├── web/           # Zero-install generator (player.html) & camera scanner (scanner.html)
├── sim/           # Synthetic optical channel simulator (tilt, blur, AWGN, YUV420)
├── sample/        # Sample static MegaCode images
├── demo_gif/      # Animated 2D-OFDM preview assets
├── tests/         # Unit and end-to-end tests
├── benchmarks/    # Performance benchmarks
└── research/      # Technical surveys on JAB Code, HiQ, HCC2D, 2D-OFDM, and ECC
```

</details>

---

## Prior Art

MegaCode builds on foundational work in optical coding and communications:

* **JAB Code** *(ISO/IEC 23634, Fraunhofer SIT)* — Polychrome LDPC matrices and palette calibration
* **HiQ** *(CUHK Mobitec)* — Cross-module color interference (CMI) mitigation
* **Cimbar** *(`sz3/libcimbar`)* — `zstd` + fountain-coded browser-native optical transfer
* **2D-OFDM optical links** — Spatial frequency-domain screen-to-camera modulation

See [`research/`](research/) for the full surveys.

---

<div align="center">

MIT License © 2026 MegaCode Contributors · See [`LICENSE`](LICENSE)

</div>
