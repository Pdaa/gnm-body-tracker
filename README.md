# GNM Body Tracker

Live full-body tracking in the browser with Google's
[GNM Body](https://github.com/google/gnm) model — the full-body companion to
the [GNM Face Tracker](https://pdaa.github.io/gnm-face-tracker/).

**Open it:** https://pdaa.github.io/gnm-body-tracker/

- 33 body points in 3D per frame from Google's MediaPipe Pose Landmarker
  (Full or Lite model; on the GPU with WebGL when available), plus — with
  **Fingers** — 21 points per hand from the MediaPipe Hand Landmarker
- Turned into the joint rotations of GNM Body (64 joints: hips, spine, neck,
  head, shoulders, arms, elbows, hands, all fingers, legs, knees, feet),
  skinned on the GPU with GNM Body's 88-joint swing-twist rig so forearms and
  legs don't twist like candy wrappers
- The posed GNM body drawn in 3D next to the video (on a floor grid), or on
  top of you in the video (**Mesh on body**). Drag to rotate, scroll/pinch to
  zoom, right-drag or Shift-drag to pan, double-click to reset; keys: arrows,
  Shift+arrows, + / −, F front, S side, B back, T turntable, 0 or R reset
- **Lock legs** keeps the legs straight when they're out of view (e.g. sitting
  at a desk). Limbs the camera can't see fall back to the rest pose.
- Everything runs locally in your browser; no video is uploaded. Use your
  webcam or **Open video…** to track a video file.
- **Manipulate the body** panel:
  - *Pose*: 33 sliders (hips, spine, neck & head, each arm/elbow/hand, make a
    fist, each leg/knee/foot) in degrees. **Tracked**, **Add** (sliders on top
    of the tracking) or **Override** (sliders on the rest pose).
  - *Body*: GNM Body shape — 8 correlated proportion modes (the first is
    mostly height) and 12 build modes, plus **Random**.
  - *Effects*: Exaggerate (×0–2), Smoothing, Mirror left ↔ right, Freeze pose,
    Walk around (the 3D body moves on the floor as you move).
  The manipulated body is what's drawn, exported and sent to other apps.
- **STL ▾ export for 3D printing:** the body exactly as shown as ONE closed
  solid (boolean union with [Manifold](https://github.com/elalish/manifold)),
  standing on a round base, upright (Z up), scaled to the height you choose in
  mm. Eyeballs merged in or closed sockets. Tip: tick *Freeze pose* first.
- **Send to apps:** VMC protocol, OSC or JSON over UDP through the small relay
  in `relay/gnm_body_relay.py`

The first visit downloads about 30 MB (MediaPipe + models); your browser caches it.

## Sending to other apps (VMC / OSC / UDP)

Browsers can't send OSC/UDP, so run the relay on your computer (Python 3, no
installs). It uses its own port, so it can run next to the face tracker's relay:

```
python3 relay/gnm_body_relay.py                     # VMC to :39539 + body OSC to :8340
python3 relay/gnm_body_relay.py --udp 127.0.0.1:9001   # also JSON over UDP
```

Then tick **Send to apps**. The **Outputs ▾** menu switches each output on/off
and sets hosts, ports and what's sent; the relay applies changes live.

**VMC protocol** (`127.0.0.1:39539`): `/VMC/Ext/Bone/Pos` for the Unity
humanoid bones (Hips, Spine, Chest, UpperChest, Neck, Head, Shoulders, arms,
hands, all finger bones, legs, feet, toes) as local rotations relative to a
T-pose in Unity axes, plus `/VMC/Ext/Root/Pos` (optional root motion), `/VMC/Ext/OK`
and `/VMC/Ext/T`. For VMC receivers: Unity (EVMC4U), Unreal Engine (VMC4UE
plugin), Blender VMC add-ons, Warudo, VSeeFace, VNyan…

**Body OSC** (`127.0.0.1:8340`, prefix `/body`):

| address | values |
|---|---|
| `/body/found` | 1 tracked, 0 lost |
| `/body/joint/<joint>` | local rotation quaternion w x y z |
| `/body/euler/<joint>` | local rotation in degrees (x bend, y turn, z tilt) |
| `/body/pos/<joint>` | joint position in metres, floor at y = 0 |
| `/body/landmark/<name>` | MediaPipe landmark x y z (metres) + visibility |
| `/body/root` | position on the floor relative to the start |

Axes are GNM's: x = the person's left, y = up, z = forward. Joint names:
`hips spine_1 spine_2 spine_3 neck head left_eye right_eye left_shoulder
left_arm left_elbow left_hand left_hand_thumb_1…4 left_hand_index_1…4 …
left_leg left_knee left_foot left_toe_base` and the `right_…` ones (64).
Max/MSP: `[udpreceive 8340] → [route /body/joint/left_elbow]`.

**JSON over UDP**: everything in one packet per frame (`names`, `rot`, `euler`,
`pos`, `landmarks`, `root`, `vmc`, `conf`).

## How it works

1. MediaPipe Pose Landmarker (VIDEO mode) gives 33 landmarks in metres around
   the hips, in camera axes; these are mapped to GNM axes and smoothed with a
   one-euro filter.
2. `retarget.js` builds joint rotations: the hips from the hip line and torso,
   the spine (spread over 3 joints) from the shoulder line, neck and head from
   the ears and nose, each arm and leg from its two bones and its bend plane
   (falling back to the foot direction or the parent when straight), the
   hands from the wrist/index/pinky points or the hand model, fingers bone by
   bone. Checked on synthetic poses against GNM's forward pass.
3. `kin.js` runs forward kinematics and GNM Body's swing-twist rig (matches
   GNM's own `gnm(…)` to 0.004 mm); the GPU skins the 37,105 vertices.
4. The camera position over the video is solved from the posed joints and the
   2D landmarks, for the mesh overlay and Walk around.

## Files

- `index.html`, `app.js` — the app; `kin.js` — kinematics + rig; `retarget.js` — landmarks → rotations
- `models/` — GNM Body (template, triangles, 8-influence rig weights, 20
  identity components as 8-bit), MediaPipe `.task` models
- `lib/mediapipe/` — MediaPipe Tasks Vision; `lib/manifold/` — Manifold (STL union)
- `relay/gnm_body_relay.py` — WebSocket → VMC / OSC / UDP relay

GNM, MediaPipe and the models are © Google, Apache 2.0. See NOTICE.md.
