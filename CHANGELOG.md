# Changelog

Every version links to its commit: the files exactly as they were, and what changed.

## v1.3.0 — 2026-12-28 · [f6b81b3](https://github.com/Pdaa/gnm-body-tracker/commit/f6b81b37763faec5d6c8da5f77d54098a3cd33c3)
Smoothing off by default (no lag behind fast movements); a 'Smoothing on' switch in Effects, ?smooth=1 or OSC /body/effects/smoothing_on turns it on

## v1.2.0 — 2026-12-28 · [6d846bf](https://github.com/Pdaa/gnm-body-tracker/commit/6d846bf0e08c46218662d56568e30c1757ddea46)
OSC in: every parameter can be set over OSC through the relay (port 9991), with a downloadable OSC map (.json) in the Outputs menu

## v1.1.0 — 2026-12-28 · [dae20b2](https://github.com/Pdaa/gnm-body-tracker/commit/dae20b27badfb449b852a3aec1d8d9289a837ddd)
version badge, update notice and changelog

## v1.0.3 — 2026-12-28 · [f49ae68](https://github.com/Pdaa/gnm-body-tracker/commit/f49ae6885499a6bd715c095b567cf7ff10aa76e3)
blend part colours across triangles (no sawtooth teeth)

## v1.0.2 — 2026-12-27 · [c6b71e8](https://github.com/Pdaa/gnm-body-tracker/commit/c6b71e84ae6fce41649ff27cdef80f0d1c9f95d6)
draw teeth, gums and tongue (they follow the jaw/tongue)

## v1.0.1 — 2026-12-27 · [5f0eda9](https://github.com/Pdaa/gnm-body-tracker/commit/5f0eda9cc12b41687abf055b32f7dd368ff46cf4)
coloured eyes (whites, irises, pupils), 3D view redraws while the video is paused

## v1.0.0 — 2026-12-27 · [9c83c2e](https://github.com/Pdaa/gnm-body-tracker/commit/9c83c2e2946cf9fa65d0add6afe307f0a545b671)
MediaPipe pose + hands -> GNM Body, panel, STL, VMC/OSC relay
