/* tslint:disable */
/* eslint-disable */

/**
 * WebAssembly wrapper around `megacode_core::stream::StreamDecoder`.
 */
export class MegaCodeWasmDecoder {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the canonical square frame dimension in pixels (`cfg.frame_size()`).
     */
    frame_size(): number;
    /**
     * Return JSON-serialized decode diagnostics (`frames_total`, `frames_localized`, etc.).
     */
    get_stats_json(): string;
    /**
     * Construct a new streaming MegaCode decoder from transfer parameters and JSON `OfdmConfig`.
     */
    constructor(transfer_length: number, mtu: number, compressed: boolean, cfg_json: string);
    /**
     * Push a captured RGBA frame `(width x height x 4)` into the decoder.
     *
     * Returns `Some(payload)` as soon as RaptorQ fountain recovery (and optional
     * zstd decompression) completes, or `None` if more frames are needed.
     */
    push_rgba_frame(rgba: Uint8Array | number[], width: number, height: number): Uint8Array | undefined;
}

/**
 * WebAssembly wrapper around `megacode_core::static_code::StaticDecoder`.
 */
export class StaticWasmDecoder {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the filename from the most recently decoded static frame.
     */
    filename(): string;
    /**
     * Return the canonical square frame dimension in pixels (`cfg.frame_size()`).
     */
    frame_size(): number;
    /**
     * Construct a new Static MegaCode decoder with the given `grid_size`, `cell_px`, `num_colors` (`4` or `8`), `alignment_step` (`0` to disable), and optional `ecc_rate` (`"high"`, `"balanced"`, `"rugged"`).
     */
    constructor(grid_size: number, cell_px: number, num_colors: number, alignment_step: number, ecc_rate?: string | null);
    /**
     * Decode a single captured RGBA frame `(width x height x 4)`.
     *
     * Returns `Some(data)` on success and records `filename()`, or `None` if decoding failed.
     */
    push_rgba(rgba: Uint8Array | number[], width: number, height: number): Uint8Array | undefined;
    /**
     * Return JSON-serialized decode diagnostics (`frames_total`, `frames_localized`, `frames_decoded`, `crc_failures`).
     */
    stats_json(): string;
}

export type InitInput = RequestInfo | URL | Response | BufferSource | WebAssembly.Module;

export interface InitOutput {
    readonly memory: WebAssembly.Memory;
    readonly __wbg_megacodewasmdecoder_free: (a: number, b: number) => void;
    readonly __wbg_staticwasmdecoder_free: (a: number, b: number) => void;
    readonly megacodewasmdecoder_frame_size: (a: number) => number;
    readonly megacodewasmdecoder_get_stats_json: (a: number) => [number, number];
    readonly megacodewasmdecoder_new: (a: number, b: number, c: number, d: number, e: number) => [number, number, number];
    readonly megacodewasmdecoder_push_rgba_frame: (a: number, b: number, c: number, d: number, e: number) => [number, number];
    readonly staticwasmdecoder_filename: (a: number) => [number, number];
    readonly staticwasmdecoder_frame_size: (a: number) => number;
    readonly staticwasmdecoder_new: (a: number, b: number, c: number, d: number, e: number, f: number) => number;
    readonly staticwasmdecoder_push_rgba: (a: number, b: number, c: number, d: number, e: number) => [number, number];
    readonly staticwasmdecoder_stats_json: (a: number) => [number, number];
    readonly __wbindgen_externrefs: WebAssembly.Table;
    readonly __wbindgen_free: (a: number, b: number, c: number) => void;
    readonly __wbindgen_malloc: (a: number, b: number) => number;
    readonly __wbindgen_realloc: (a: number, b: number, c: number, d: number) => number;
    readonly __externref_table_dealloc: (a: number) => void;
    readonly __wbindgen_start: () => void;
}

export type SyncInitInput = BufferSource | WebAssembly.Module;

/**
 * Instantiates the given `module`, which can either be bytes or
 * a precompiled `WebAssembly.Module`.
 *
 * @param {{ module: SyncInitInput }} module - Passing `SyncInitInput` directly is deprecated.
 *
 * @returns {InitOutput}
 */
export function initSync(module: { module: SyncInitInput } | SyncInitInput): InitOutput;

/**
 * If `module_or_path` is {RequestInfo} or {URL}, makes a request and
 * for everything else, calls `WebAssembly.instantiate` directly.
 *
 * @param {{ module_or_path: InitInput | Promise<InitInput> }} module_or_path - Passing `InitInput` directly is deprecated.
 *
 * @returns {Promise<InitOutput>}
 */
export default function __wbg_init (module_or_path?: { module_or_path: InitInput | Promise<InitInput> } | InitInput | Promise<InitInput>): Promise<InitOutput>;
