# Animated / Screen-to-Camera High-Capacity Visual Data Transmission: Academic Literature Survey

This survey covers seven foundational academic papers on **screen-to-camera (S2C) visual communication**—transmitting high-throughput data from a display screen to a commodity camera via time-multiplexed 2D codes.

---

## 1. PixNet (ACM MobiCom 2010)

* **Title:** *PixNet: Interference-Free Wireless Links Using LCD-Camera Pairs*
* **Authors:** Samuel David Perli, Nabeel Ahmed, Dina Katabi (MIT)
* **Venue / Year:** ACM MobiCom 2010
* **Reference:** [ACM SIGMOBILE / MIT](https://dl.acm.org/doi/10.1145/1859995.1860012)

### How It Solves It
* **Frame Encoding & Modulation:** Generalizes RF Orthogonal Frequency Division Multiplexing (OFDM) / Discrete Multi-Tone (DMT) into the **2D spatial frequency domain** of LCD frames. Instead of encoding bits directly into spatial pixels (which suffer from inter-symbol interference under blur), data is modulated onto 2D spatial frequencies.
* **Perspective, Blur & Sync Mitigation:** Introduces a **2D cyclic prefix** across the rows and columns of the transmitted LCD frame to absorb spatial dispersion, optical blur, and misalignment, converting linear spatial convolution into circular convolution. Also explicitly models and corrects perspective distortion (irregular spatial sampling from off-axis viewing angles) and blur-adaptive coding.
* **ECC:** Relies on frequency-domain 2D modulation paired with forward error correction (FEC) and blur-adaptive coding across frequency subcarriers.

### What It Achieved
* **Throughput:** Demonstrated up to **12 Mbps** on a single LCD-camera link under favorable conditions; typical throughput scales from **hundreds of kbps up to several Mbps** depending on distance, viewing angle, and camera frame rate.
* **Distance & Angle Tested:** Tested up to **10 meters** and wide viewing angles up to **120°**.

### Key Lessons for MegaCode
* Spatial-domain pixel grids fail gracefully only up to a point; **2D frequency-domain modulation (2D OFDM)** with a cyclic prefix is mathematically resilient to optical blur and moderate misalignment.
* However, 2D OFDM requires significant per-frame FFT/IFFT and perspective-rectification compute on the receiver, which can bottleneck real-time mobile/browser decoding compared to spatial block codes.

---

## 2. COBRA (ACM MobiSys 2012)

* **Title:** *COBRA: Color Barcode Streaming for Smartphone Systems*
* **Authors:** Tian Hao, Ruogu Zhou, Guoliang Xing
* **Venue / Year:** ACM MobiSys 2012
* **Reference:** [ACM SIGMOBILE](https://dl.acm.org/doi/10.1145/2307636.2307645)

### How It Solves It
* **Frame Encoding & Color Modulation:** Encodes data into **2D color barcodes** streamed sequentially across smartphone screens, expanding channel capacity per module beyond monochrome black-and-white QR codes by multiplexing bits across multiple colors.
* **Blur & Distortion Mitigation:** Dynamically adapts **code block size and layout** to combat hand trembling, motion blur, and out-of-focus blur. Uses **fast corner detection and tracking** with dedicated structural finder/corner blocks to locate, segment, and perspective-correct frames in real time on smartphones.
* **Frame Sync:** Uses structural timing/finder elements to track frame boundaries across unsynchronized screen refresh and camera capture clocks.

### What It Achieved
* **Throughput:** Achieved practical smartphone-to-smartphone streaming rates ranging from **dozens/hundreds of bps up to low kbps** (establishing the foundational mobile S2C baseline; exact rate depends on block density, color palette, distance, and motion).
* **Constraints:** Throughput was constrained by smartphone camera capture rates, motion blur sensitivity at high block densities, and frame synchronization overhead between independent screen/camera clocks.

### Key Lessons for MegaCode
* **Corner tracking + adaptive block sizing** is essential for handheld cameras; static ultra-dense grids fail under minor hand tremor.
* **Color multiplexing** increases bits-per-module, but cross-channel color interference under varying ambient lighting and white-balance shifts requires careful calibration or conservative palettes.

---

## 3. LightSync (ACM MobiCom 2013)

* **Title:** *LightSync: Unsynchronized Visual Communication over Screen-Camera Links*
* **Authors:** Wenjun Hu, Hao Gu, Qifan Pu
* **Venue / Year:** ACM MobiCom 2013
* **Reference:** [arXiv / ACM MobiCom 2013](https://arxiv.org/abs/1307.1856)

### How It Solves It
* **Core Problem Addressed:** Screen refresh rates and camera capture rates are unsynchronized and often mismatched, causing **frame mixing** (rolling shutter capturing two consecutive display frames in one image) and dropped frames.
* **Frame Sync & Tracking:** Introduces **in-frame color tracking** to detect and separate mixed/unsynchronized frames without requiring tight clock locking or low-FPS bottlenecks.
* **ECC:** Uses **inter-frame linear erasure coding** across the video stream so that partially mixed or dropped frames do not stall decoding and arbitrary TX/RX frame-rate combinations work smoothly.

### What It Achieved
* **Throughput:** Evaluated across multiple smartphones (Nokia Lumia 920, HTC One X, Huawei Ascend C8812E) at ~15–30 fps; **nearly doubled (2×) effective throughput** compared to naive or strictly rate-locked screen-camera baselines.

### Key Lessons for MegaCode
* **Never assume 1:1 TX/RX frame lock.** Even at 30 fps TX / 30 fps RX, clock drift and rolling shutter will cause frame-mixing boundaries.
* Pairing **in-frame transition markers** with **inter-frame erasure coding** eliminates the need to slow down the transmitter FPS to Nyquist-safe margins.

---

## 4. Strata (ACM MobiCom 2014)

* **Title:** *Strata: Layered Coding for Scalable Visual Communication*
* **Authors:** Wenjun Hu, Jingshu Mao, Zihui Huang, Yiqing Xue, Junfeng She, Kaigui Bian, Guobin Shen (Yale, Peking University, Microsoft Research)
* **Venue / Year:** ACM MobiCom 2014
* **Reference:** [ACM SIGMOBILE](https://dl.acm.org/doi/10.1145/2639108.2639137)

### How It Solves It
* **Frame Encoding (Layered Coding):** Inspired by scalable video coding, Strata replaces "all-or-nothing" QR-style decoding with a **hierarchical multi-layer visual code** inside a single black-and-white pixel grid:
  * **Base Layer:** Coarse pixel aggregates decodable even from long distances, poor focus, or high blur.
  * **Enhancement Layers:** Finer-grained pixel details embedded within the same grid that resolve when the camera is closer or conditions are sharper.
* **ECC:** Applies **independent systematic forward error correction** per layer—high-redundancy ECC protects the base layer, while lighter ECC protects enhancement layers so partial recovery degrades gracefully rather than failing completely.

### What It Achieved
* **Throughput & Resilience:** Dynamically scales effective **kbps** with link quality (distance/angle/blur). Preserves connectivity at ranges/angles where single-layer codes yield zero bits, while maximizing aggregate throughput at close range.

### Key Lessons for MegaCode
* **Graceful degradation beats all-or-nothing.** If MegaCode supports variable distances or cameras of varying quality, hierarchical/layered modulation or unequal error protection (UEP) lets the receiver recover metadata/headers reliably even when high-density payload blocks suffer errors.

---

## 5. RDCode (ACM MobiCom 2014)

* **Title:** *Enhancing Reliability to Boost the Throughput over Screen-Camera Links*
* **Authors:** Anran Wang, Shuai Ma, Chun-Ming Hu, Jinpeng Huai, Chun-Yi Peng, Guobin Shen
* **Venue / Year:** ACM MobiCom 2014
* **Reference:** [ACM SIGMOBILE](https://dl.acm.org/doi/10.1145/2639108.2639129)

### How It Solves It
* **Frame Encoding:** Introduces a **packet-frame-block** spatial-temporal layout designed specifically to handle partial frame availability, localized glare, and motion blur.
* **ECC (Three-Level Hierarchical ECC):**
  1. **Intra-block ECC:** Protects individual blocks against localized pixel corruption or glare.
  2. **Inter-block ECC:** Recovers missing or corrupted blocks within a single frame.
  3. **Inter-frame ECC:** Reconstructs completely dropped or unreadable frames across the temporal stream.

### What It Achieved
* **Throughput & Resilience:** Reduced frame/packet error rates down to **~10%** under harsh mobile conditions and **doubled (≥ 2×) effective transmission throughput** relative to legacy dynamic barcode baselines (e.g., COBRA).

### Key Lessons for MegaCode
* **Hierarchical ECC (intra-block + inter-block + inter-frame)** is a practical sweet spot for spatial-temporal codes: localized glare or partial rolling-shutter tearing only invalidates a few blocks rather than discarding an entire frame.

---

## 6. RainBar (IEEE ICDCS 2015)

* **Title:** *Rain Bar: Robust Application-Driven Visual Communication Using Color Barcodes*
* **Authors:** Qian Wang, Man Zhou, Kui Ren, Tao Lei, Jikun Li, Zhibo Wang
* **Venue / Year:** IEEE ICDCS 2015 (pp. 537–546)
* **Reference:** [IEEE / ResearchGate](https://ieeexplore.ieee.org/document/7164938)

### How It Solves It
* **Frame Encoding & Color Modulation:** High-capacity **color barcode** layout multiplexing multiple color channels to maximize bits per frame on commodity smartphone screens and cameras.
* **Localization & Blur/Rolling Shutter Mitigation:** Uses a **progressive code locator detection/localization** scheme paired with a **robust color recognition** mechanism to cope with varying ambient lighting, motion blur, perspective distortion, and rolling shutter artifacts.
* **ECC & Sync:** Embeds **Reed-Solomon (RS)** forward error correction into the data pipeline alongside frame synchronization markers to recover burst pixel classification errors at high refresh rates.

### What It Achieved
* **Throughput:** Achieved up to **~958 kbps** in optimized screen-to-camera environments.

### Key Lessons for MegaCode
* **Progressive localization + robust color classification** enables near-Mbps throughput using purely spatial color barcodes (without 2D FFTs), provided Reed-Solomon ECC is sized to absorb color misclassification bursts.

---

## 7. SoftLight (IEEE INFOCOM 2016)

* **Title:** *SoftLight: Adaptive Visible Light Communication over Screen-Camera Links*
* **Authors:** Wan Du, Jansen Christian Liando, Mo Li
* **Venue / Year:** IEEE INFOCOM 2016
* **Reference:** [IEEE INFOCOM 2016 / HKUST](https://ieeexplore.ieee.org/document/7524451)

### How It Solves It
* **Channel Coding & Soft Hints:** Orthogonal to specific visual layouts, SoftLight treats the screen-camera link as a **bit-level erasure channel**. Instead of making hard binary/color decisions per pixel, the demodulator outputs a **"soft hint"** (confidence score) for each demodulated bit.
* **ECC (Rateless Coding):** Employs a **low-complexity, bit-level rateless coding** scheme that tolerates false positives in soft hints and **automatically adapts the effective data rate** to changing ambient light, distance, and camera blur without transmitter feedback.

### What It Achieved
* **Throughput:** Achieved **~317 kbps** raw goodput in practical smartphone-to-smartphone evaluations (reliably transferring a 22 KB photo in ~0.6 seconds), representing a **~2.2× average goodput improvement** over baseline screen-camera VLC schemes.

### Key Lessons for MegaCode
* **Soft-decision / confidence-weighted demodulation + rateless (fountain) codes** avoids the classic fixed-rate cliff: a unidirectional screen-to-camera link has no backchannel, so rateless coding lets the receiver accumulate just enough confident bits/symbols across frames to decode regardless of channel quality.

---

## Cross-Paper Synthesis for MegaCode

| Paper | Year / Venue | Domain | Sync / Rolling Shutter | ECC Strategy | Reported Throughput |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PixNet** | 2010 MobiCom | 2D Spatial OFDM | 2D Cyclic Prefix + perspective rectification | Frequency-domain FEC / blur-adaptive coding | Up to **12 Mbps** (10 m, 120°); hundreds of kbps–Mbps |
| **COBRA** | 2012 MobiSys | Spatial Color Grid | Fast corner tracking + adaptive block size | Block-level ECC | **bps to low kbps** (early smartphone baseline) |
| **LightSync** | 2013 MobiCom | Framing / Sync Layer | In-frame color tracking for mixed frames | Inter-frame linear erasure coding | **~2×** over rate-locked baselines (15–30 fps) |
| **Strata** | 2014 MobiCom | Layered Spatial Grid | Multi-resolution pixel hierarchy | Per-layer systematic FEC (UEP) | **Scalable kbps** (graceful degradation) |
| **RDCode** | 2014 MobiCom | Packet-Frame-Block | Spatial-temporal block framing | 3-tier: intra-block + inter-block + inter-frame | **≥ 2×** over COBRA (~10% error in harsh motion) |
| **RainBar** | 2015 ICDCS | High-Density Color | Progressive code locator + color calibration | Reed-Solomon (RS) FEC | Up to **~958 kbps** |
| **SoftLight** | 2016 INFOCOM | Channel / Link Layer | Layout-orthogonal; soft confidence hints | Bit-level rateless coding | **~317 kbps** goodput (**~2.2×** baseline) |
