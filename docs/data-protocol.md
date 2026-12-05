# Wrist Tracking & Movement Measurement Data Protocol (`Phase 6`)

## 1. Anatomical Scope & Clinical Boundaries

- Initial tracking support is restricted to **`wrist_flexion_extension`** (active wrist flexion and extension).
- Movement metrics measure **wrist function only** (range of motion, cycle cadence, tracking quality). They **never** measure bone union, fracture healing percentages, or clearance to return to activity.
- Preview mirroring (selfie CSS horizontal flip) changes only the patient's visual display. **Anatomical side (`left` vs `right`) is selected from the clinician-confirmed case or explicit patient selection and is never inferred from screen orientation or preview mirroring.**

## 2. Coordinate Systems & Why World Coordinates Are Not Combined

MediaPipe Tasks Vision runs two separate models:
1. **Pose Landmarker** (`pose_landmarker_lite.task`): provides upper-limb proximal landmarks (`LEFT_ELBOW = 13`, `LEFT_WRIST = 15`, `RIGHT_ELBOW = 14`, `RIGHT_WRIST = 16`) with per-landmark `visibility`.
2. **Hand Landmarker** (`hand_landmarker.task`): provides wrist (`0`) and metacarpophalangeal (`INDEX_MCP = 5`, `MIDDLE_MCP = 9`, `RING_MCP = 13`, `PINKY_MCP = 17`) landmarks.

**Rule (`AGENTS.md` Compliance):** `PoseLandmarkerResult.worldLandmarks` and `HandLandmarkerResult.worldLandmarks` use independent 3D origins and model-specific depth scales. We **never** subtract or combine 3D world coordinates across the two models.

Instead, all frame geometry is computed strictly in **shared isotropic normalized image coordinates**:
- Let raw video frame dimensions be $(W, H)$ with aspect ratio $a = W / H$ ($a > 0$).
- For any normalized image landmark $(x, y) \in [0, 1]^2$, convert to isotropic aspect-corrected space:
  $$\mathbf{p} = (a \cdot x,\ y)$$
- Because each direction vector is formed **within a single model** before normalizing to a unit vector, scale differences vanish cleanly.

## 3. Side-On Sagittal Angle Definition

In a side-on (sagittal) camera placement where the forearm and wrist flex/extend perpendicular to the optical axis:
- **Forearm axis vector (Pose Landmarker only):**
  $$\vec{f} = \mathbf{p}_{\text{pose\_wrist}} - \mathbf{p}_{\text{pose\_elbow}}$$
- **Hand metacarpal axis vector (Hand Landmarker only):**
  $$\mathbf{m}_{\text{mcp}} = \frac{1}{3}\left(\mathbf{p}_5 + \mathbf{p}_9 + \mathbf{p}_{13}\right), \qquad \vec{h} = \mathbf{m}_{\text{mcp}} - \mathbf{p}_{\text{hand\_wrist}(0)}$$
- Normalize both vectors: $\hat{f} = \vec{f} / \|\vec{f}\|$, $\hat{h} = \vec{h} / \|\vec{h}\|$.
- **Signed flexion/extension angle in degrees** $\theta_{\text{raw}} \in [-180^\circ, 180^\circ]$:
  $$\theta_{\text{raw}} = s_{\text{mirror}} \cdot \operatorname{atan2}\!\left(\hat{f}_x \hat{h}_y - \hat{f}_y \hat{h}_x,\; \hat{f}_x \hat{h}_x + \hat{f}_y \hat{h}_y\right) \cdot \frac{180}{\pi}$$
  where $s_{\text{mirror}} = -1$ only when the **underlying video pixel feed itself** is horizontally mirrored (`inputMirrored = true`), and $s_{\text{mirror}} = +1$ for standard unmirrored camera streams (even when CSS preview mirroring is toggled visually).

### Known Projection Limitations
- Because 2D sagittal projection measures the angle in the image plane, **out-of-plane forearm rotation (camera angled front-on or oblique > ~25–30°)** foreshortens $\vec{f}$ or $\vec{h}$ and distorts the measured angle.
- Pronation/supination twists during movement can shift apparent 2D angles; camera-positioning gates reject severely foreshortened frames rather than fabricating measurements.

## 4. Camera-Positioning & Tracking-Quality Gates

Every frame must pass all gates before feeding calibration or repetition counting:
1. **Pose visibility & bounds:** Selected anatomical elbow and wrist landmarks must be within normalized bounds $[-0.05, 1.05]$ and have `visibility >= 0.50`.
2. **Side-on forearm length gate:** $\|\vec{f}\| \ge 0.08$ (rejects views where the forearm points directly toward the lens).
3. **Hand detection & metacarpal length gate:** At least one Hand detection with $\|\vec{h}\| \ge 0.04$.
4. **Cross-model wrist correspondence gate:** Select the Hand detection whose wrist landmark (`0`) is closest to the selected Pose wrist landmark; require isotropic distance $\|\mathbf{p}_{\text{hand\_wrist}(0)} - \mathbf{p}_{\text{pose\_wrist}}\| \le 0.16$. This prevents tracking the contralateral hand or a bystander.

## 5. Calibration, Smoothing, Hysteresis, Debounce & Dropout Rules

1. **Neutral Calibration:**
   - Collects `25` valid frames in a resting neutral wrist position (`~0.8–1.5 s`).
   - Computes mean neutral baseline $\theta_0$ and standard deviation $\sigma_0$ (plus span $\max - \min$).
   - **Noise rejection:** Rejects calibration (`calibration_rejected`) if $\sigma_0 > 4.0^\circ$ or span $> 14.0^\circ$ so unstable holds are never amplified into false rep triggers.
   - **Clinician restriction enforcement:** Active thresholds must fit inside the active plan's `permitted_rom_min_deg` / `permitted_rom_max_deg` when specified; never prescribes universal ROM limits.
2. **Time-Aware EMA Smoothing:**
   - $\alpha = 1 - \exp(-\Delta t / \tau)$ with $\tau = 0.07\text{ s}$ (clamped $\alpha \in [0.1, 0.85]$), giving frame-rate-consistent smoothing across 15–60 FPS.
   - Calibrated excursion angle: $\Delta\theta_t = \operatorname{wrap}_{[-180,180]}(\tilde{\theta}_t - \theta_0)$.
3. **Calibrated Thresholds, Hysteresis & Debounce:**
   - Noise floor threshold $T_{\text{noise}} = \max(6.0^\circ, 3.5\,\sigma_0 + 3.0^\circ)$.
   - Default target excursion $T = 10.0^\circ$ (accommodates limited post-fracture ROM while staying cleanly above $T_{\text{noise}}$), clamped within clinician `permitted_rom_min_deg`/`permitted_rom_max_deg` when tighter restrictions apply (with warning if clinician restriction permits `< T_noise` motion).
   - Neutral return hysteresis band $B_{\text{neutral}} = 0.45 \cdot T$ (e.g., $\pm 4.5^\circ$ for $T=10^\circ$).
   - Dwell debounce: peaks must remain past $\pm T$ for at least `2` frames (`>= 40 ms`); complete repetitions enforce minimum cycle duration `>= 350 ms`.
4. **Complete-Cycle Repetition Counting:**
   - **Bidirectional mode (default for `wrist_flexion_extension`):** requires visiting both opposite peak directions (`+T` and `-T` in either order) and returning to the neutral band to commit `rep_count += 1`. Partial half-cycles and stationary holds never increment `rep_count`.
   - **Single-direction mode (used when clinician limits motion to one side of neutral, e.g., flexion-only):** requires neutral -> peak past threshold -> return inside neutral hysteresis band.
5. **Dropout & Safe Reacquisition:**
   - More than `2` consecutive invalid frames (`> 120 ms`) transition the tracker to `paused_dropout`, preserving completed `rep_count` while discarding any interrupted half-cycle so long gaps are never interpolated to invent repetitions.
   - Resuming requires `5` consecutive valid frames (`reacquireFrames`) to re-seed the EMA before resuming counting in `ready_neutral`.
