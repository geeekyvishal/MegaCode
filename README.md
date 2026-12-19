# MegaCode

**High-capacity optical data transfer for screen-to-camera links — zero app install.**

MegaCode combines two open-source visual coding modes under one Python + Rust/WebAssembly architecture:

1. **Static Color Barcode** — Single-frame **4-color CMYK** (2 bits/cell) and **8-color RGB cube** (3 bits/cell) matrices up to `256×256` cells (**13.1 KB** / **19.8 KB** raw binary + automatic `zstd` compression), protected by systematic **PEG LDPC** error correction and decoded live on a phone camera via **Rust → WebAssembly**.
2. **Animated 2D-OFDM Stream** — High-throughput **2D Spatial DCO-OFDM** video frames with optional Cb/Cr chroma OFDM, adaptive 64/16/4-QAM bit-loading, and **RaptorQ fountain codes** for multi-megabyte screen-to-camera transfers.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)
[![Rust](https://img.shields.io/badge/rust-stable-orange.svg)](https://www.rust-lang.org/)
[![WebAssembly](https://img.shields.io/badge/wasm-browser--native-654ff0.svg)](https://webassembly.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](#license)

---

## Sample

<p align="center">
  <img src="sample/A_Auction.cpp.megacode.png" alt="Static MegaCode sample encoding A_Auction.cpp" width="380" />
</p>

<p align="center">
  <em><code>A_Auction.cpp</code> (3,952 bytes) encoded in a single <code>128×128</code> 4-Color CMYK MegaCode (<code>ecc_rate=rugged</code>, 4-side calibration bars, <code>zstd</code> compressed).</em>
</p>

Decode it yourself with the CLI:

```bash
megacode decode-static sample/A_Auction.cpp.megacode.png --out A_Auction.cpp \
  --grid-size 128 --num-colors 4 --ecc-rate rugged
```

---

## Key Features

### Static Color Barcode (`megacode/static_code.py` + `megacode-core`)
* **High Single-Symbol Density:** Up to **13,104 B** (4-color CMYK) or **19,760 B** (8-color RGB) raw binary in a single `900×900 px` frame — **4.4× to 6.7×** a standard QR code (`V40-L`, 2,953 B).
* **Self-Contained Packet:** Automatic `zstd` (level 3) compression with uncompressed fallback, magic header (`MGCS`), UTF-8 filename, payload length, and CRC-32 verification.
* **Configurable LDPC Error Correction:** 4-cycle-free systematic PEG LDPC (`n = 2048`) with 2D bit interleaving and soft-decision Normalized Min-Sum Belief Propagation across 3 rate profiles:
  * `high` (`k = 1664`, rate **0.8125**) — max capacity for clean screens
  * `balanced` (`k = 1360`, rate **~0.664**) — recommended for real-world phone scans
  * `rugged` (`k = 1024`, rate **0.50**) — maximum resilience for print / distance / glare
* **Real-World Optical Resilience:**
  * **4-side calibration bars** (top, bottom, left, right) with per-cell linear gradient interpolation to survive shadows and uneven directional lighting.
  * **Per-shot noise variance estimation** from calibration patch cores for properly scaled soft LLRs.
  * **4-neighbor CMI deconvolution fallback** (`k = 0.25`) to reduce cross-module camera color bleed (cut real phone-capture bit errors in half during testing).
  * Optional **internal 5×5 alignment markers** (`alignment_step`) with subpixel bilinear deskewing for dense `256×256` grids.

### Animated 2D-OFDM Stream (`megacode/ofdm.py` + `megacode/stream.py`)
* **2D Spatial DCO-OFDM** with 2D cyclic prefix padding and scattered pilot subcarriers.
* **Optional Cb/Cr chroma OFDM** and **adaptive 64/16/4-QAM bit-loading** by radial frequency band.
* **RaptorQ fountain codes** + `zstd` compression + SHA-256 verification.
* Exports standalone HTML5 players, `meta.json`, and optional `.mp4` videos.

### Browser-Native Scanning (`rust/` → `web/pkg/`)
* Pure-Rust decoder core (`megacode-core`) compiled to WebAssembly (`megacode-wasm`).
* Scans live from any smartphone camera via `web/scanner.html` over HTTPS with **no native app install**.

---

## Architecture

```mermaid
flowchart LR
    subgraph Static["Static Color Mode (Single Image)"]
        A["Input File"] --> B["zstd + MGCS Header + CRC-32"]
        B --> C["PEG LDPC (high / balanced / rugged)"]
        C --> D["2D Bit Interleaver"]
        D --> E["4-Color CMYK / 8-Color RGB Grid + 4-Side Calibration"]
        E -->|"Phone Camera"| F["Rust WASM Decoder"]
        F --> G["Subpixel Homography + Gradient Calibration + Variance LLR"]
        G --> H["Min-Sum BP LDPC (CMI Deconv Fallback)"]
        H --> I["Recovered File"]
    end

    subgraph Stream["Animated Stream Mode (Video / 60 Hz)"]
        S1["Input File"] --> S2["zstd + RaptorQ Fountain"]
        S2 --> S3["2D DCO-OFDM + Pilots + Cyclic Prefix"]
        S3 --> S4["HTML5 Player / MP4"]
        S4 --> S5["Frame Sync + 2D-FFT + RaptorQ + SHA-256"]
    end
```

---

## Capacity Comparison

### MegaCode Static Presets (Exact Usable Bytes Before `zstd`)

| Preset | Image Size | `high` *(rate 0.81)* | `balanced` *(rate 0.66)* | `rugged` *(rate 0.50)* |
| :--- | :---: | :---: | :---: | :---: |
| **128×128 4-Color CMYK** | 644×644 px | **3,328 B** | **2,720 B** | **2,048 B** |
| **160×160 4-Color CMYK** | 772×772 px | **5,200 B** | **4,250 B** | **3,200 B** |
| **192×192 4-Color CMYK** | 900×900 px | **7,488 B** | **6,120 B** | **4,608 B** |
| **256×256 4-Color CMYK (Aligned)** | 900×900 px | **13,104 B** | **10,710 B** | **8,064 B** |
| **128×128 8-Color RGB** | 644×644 px | **4,992 B** | **4,080 B** | **3,072 B** |
| **160×160 8-Color RGB** | 772×772 px | **7,696 B** | **6,290 B** | **4,736 B** |
| **256×256 8-Color RGB (Aligned)** | 900×900 px | **19,760 B** | **16,150 B** | **12,160 B** |

*(Subtract 14 bytes + UTF-8 filename length for the `MGCS` packet header. On compressible text/code/JSON, `zstd` typically increases effective capacity by ~3–5×.)*

### Single Static Symbol vs. Other Formats

| Format | Typical Symbol | Usable Raw Binary | vs. QR V40-L | Compression |
| :--- | :---: | :---: | :---: | :---: |
| **Standard QR** *(V40-L, 7% ECC)* | 177×177 modules | **2,953 B** | **1.0×** | No |
| **Standard QR** *(V40-Q, 25% ECC)* | 177×177 modules | **1,663 B** | — | No |
| **JAB Code (4-color)** *(single V32)* | 145×145 modules | ~3–5 KB | ~1.5–2× | No |
| **Cimbar (4-color, 16 shapes)** | 1024×1024 px | ~7,500 B | ~2.5× | Yes (`zstd`) |
| **HiQ / RGB 3-Layer QR** *(V40-L)* | 177×177 modules | ~8,859 B | ~3.0× | Varies |
| **MegaCode 4-Color** *(256×256 aligned)* | 900×900 px | **13,104 B** (`high`) | **4.4×** | Yes (`zstd`) |
| **MegaCode 8-Color** *(256×256 aligned)* | 900×900 px | **19,760 B** (`high`) | **6.7×** | Yes (`zstd`) |

---

## Quick Start

### 1. Install (Python 3.11+)

```bash
git clone <your-repo-url>
cd Mega-Code

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Run the Web Generator & Live Phone Scanner

Start the local HTTP server (for generating codes on your computer):

```bash
python -m megacode.web_server
# -> http://localhost:8080/player.html
```

For mobile camera access (browsers require HTTPS on non-localhost origins), start with `--https`:

```bash
python -m megacode.web_server --https
# -> https://<your-lan-ip>:8443/scanner.html
```

1. Open `player.html`, upload any file, pick a grid preset and **ECC Rate** (`Balanced` or `Rugged` recommended for phone cameras).
2. Open `scanner.html` on your phone, match the same preset and **ECC Rate**, and tap **Start Camera**.

### 3. CLI Usage

**Static Color Barcode:**

```bash
# Encode
megacode encode-static input.bin --out code.png \
  --grid-size 128 --num-colors 4 --ecc-rate balanced

# Decode
megacode decode-static code.png --out recovered.bin \
  --grid-size 128 --num-colors 4 --ecc-rate balanced
```

For dense `256×256` grids with internal alignment markers:

```bash
megacode encode-static input.bin --out code256.png \
  --grid-size 256 --cell-px 3 --num-colors 4 --alignment-step 64 --ecc-rate balanced
```

**Animated 2D-OFDM Stream:**

```bash
# Encode a 1 MB demo payload into an HTML5 player + optional MP4
megacode encode --demo-1mb --out ./out_stream --fps 25 --mp4

# Decode a recorded video
megacode decode recorded.mp4 --meta ./out_stream/meta.json --out recovered.bin
```

### 4. Rebuild the Rust WebAssembly Decoder (Optional)

Requires Rust with the `wasm32-unknown-unknown` target and `wasm-bindgen-cli`:

```bash
cd rust
cargo build -p megacode-wasm --target wasm32-unknown-unknown --release
wasm-bindgen --target web --out-dir ../web/pkg \
  target/wasm32-unknown-unknown/release/megacode_wasm.wasm
```

---

## Testing

```bash
# Python tests (static codec, optical channel, OFDM, streaming, CLI e2e)
pytest -v

# Rust core tests
cd rust && cargo test -p megacode-core
```

---

## Project Structure

```text
Mega-Code/
├── megacode/               # Python encoder, decoder, CLI, and web server
│   ├── static_code.py      # Static CMYK/RGB8 codec + 4-side calibration + CMI deconv
│   ├── fec.py              # Systematic PEG LDPC codec (high/balanced/rugged) + 2D interleaver
│   ├── ofdm.py             # 2D Spatial DCO-OFDM modulation/demodulation
│   ├── framing.py          # Corner finders, homography, frame sync
│   ├── stream.py           # RaptorQ fountain-coded stream layer
│   ├── config.py           # Configuration dataclasses
│   ├── cli.py              # `megacode` CLI entry point
│   └── web_server.py       # Local HTTP/HTTPS server for generator & scanner
├── rust/                   # Pure-Rust decoder core + WebAssembly bindings
│   └── crates/
│       ├── megacode-core/  # Rust static, OFDM, LDPC, framing, and stream decoders
│       └── megacode-wasm/  # wasm-bindgen wrapper
├── web/                    # Browser UI (zero-install generator & phone scanner)
│   ├── player.html         # Static MegaCode generator UI
│   ├── scanner.html        # Live camera WASM scanner UI
│   └── pkg/                # Built WASM bundle and JS bindings
├── sim/                    # Synthetic optical channel simulator (tilt, blur, AWGN, YUV420)
├── tests/                  # Pytest unit and end-to-end tests
├── benchmarks/             # Performance benchmarks
└── research/               # Surveys on JAB Code, HiQ, HCC2D, 2D-OFDM, and ECC
```

---

## Prior Art & Acknowledgments

MegaCode builds on well-established ideas from the barcode and optical communications communities:
* **JAB Code** (ISO/IEC 23634, Fraunhofer SIT) — Polychrome LDPC matrices and palette calibration.
* **HiQ** (CUHK Mobitec) — Cross-module color interference (CMI) modeling for high-density color QR codes.
* **Cimbar** (`sz3/libcimbar`) — `zstd` + fountain-coded browser-native optical transfers.
* **2D-OFDM optical links** — Spatial frequency-domain screen-to-camera modulation techniques.

See [`research/`](research/) for the full technical surveys.

---

## License

MIT License. See `rust/Cargo.toml` for workspace metadata.
