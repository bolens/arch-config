# AliceVision optional SYCL recipe repair

The AUR `alice-vision 3.3.7-3` recipe unconditionally edits generated SYCL compiler/link files after configuration. With its default `ALICEVISION_USE_SYCL=AUTO` and no AdaptiveCpp installation, CMake disables that optional backend and generates neither file. The recipe then aborts before compilation.

Local revision `3.3.7-3.1` edits each file only when present. CUDA and SYCL detection remain automatic; the upstream source patches, checksums, runtime dependencies and license declarations are retained. Packaging comes from AUR commit `4d1c290b7b09aefec718bb8e2241415a6995cdd6`. No package hold is added; newer upstream versions can update normally.

On Bamboo, the repaired package built with system Python/toolchain and six build workers, retaining CUDA and CUDA-backed ONNX support. It installed through `omarchy-update-pacman`; a subsequent AUR update and native boot check succeeded. Pacman reported no database errors. The installed hardware-resource tool starts, a linked GPU probe detects the RTX 3080 Ti (compute capability 8.6), and the Python bindings import and construct SfMData with the jemalloc preload already used by `/usr/bin/meshroom`. A complete photogrammetry reconstruction was not run.

Build and installation evidence is in `/home/panda/dev/checkouts/alice-vision-update-fix-20261204/evidence/repair-session.log`; the archive remains beside its task recipe outside this repository. The full system transaction and repair have native Snapper pre/post recovery points. Preserve source checksums and repeat package/runtime checks when changing this recipe.
