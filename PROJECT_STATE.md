# AERO project state

Updated: 2026-12-07

## Repository and evidence

- Repository: `main`, synchronized with `origin/main` at `7910131` before this work.
- History available in this checkout: one commit; no tags or additional project docs.
- No `resultados/`, model weights, prior captures, or test reports are present in this checkout.
- `AERO-STUDIO.md` records earlier tests on Windows with T6 JPEG captures and saved
  Studio evidence, but those source files are ignored and unavailable here. Treat those
  as documented history, not independently reproduced evidence from this Linux session.
- The current machine has Ethernet and no Wi-Fi adapter; no direct drone or physical
  validation was possible or attempted.

## Existing implementation

- `aero.py`: receive-only UDP capture, PCAP/PCAPNG parsing, JPEG extraction, event and
  stream summaries.
- `aero_bancada.py`, `aero_dinamica.py`, `inventario_aero.py`: offline traffic auditing,
  capture stability statistics, and unit inventory.
- `simulador_aero.py`: synthetic UDP video/profile traffic and fragment-loss scenario.
- `studio_visao.py`, `aero_studio.py`: OpenCV image stabilization, YOLOX ONNX detection
  and simple overlap tracking, video recording, and Windows Tk UI. Local ONNX/labels are
  intentionally untracked and absent here.
- PowerShell tools provide Windows capture, Studio startup, and reversible network
  configuration. No network changes were run in this session.
- Existing protocol handling is for video/camera commands only. There is no real flight
  control implementation in the documented Studio flow.

## New in this session

- `aero_voo.py`: deterministic point-mass XYZ waypoint simulation with bounded altitude
  and horizontal route inputs, constant wind acceleration, feedback correction, and
  JSON trajectory output. A small complementary estimator fuses supplied barometer and
  vision altitude values. This is a synthetic educational model, not validated flight
  physics or an onboard state estimator.
- `aero_recon.py`: experimental stereo triangulation from matched image coordinates and
  supplied calibrated projection matrices, with reprojection-error and behind-camera
  checks. Synthetic projections are validated; actual camera calibration and matching
  are not implemented.
- Linux compatibility fix: UDP fixture uses Windows exclusive bind where available and
  retains Linux's default exclusive bind behavior.
- Tests cover windy 3D route completion, route altitude bounds, synthetic altitude
  fusion, stereo triangulation, optical stabilization under a known image translation,
  and absence of a motor actuation API. Automated tests do not establish physical safety
  or field performance.

## Pending work

- 3D interactive visualization and richer aerodynamic model; calibrate only against
  measured data when field data becomes available.
- Optical position/altitude estimation from real camera sequences and uncertainty
  reporting. Current altitude fusion accepts supplied estimates; it does not derive
  pose from pixels.
- Synthetic video fixtures and tests for OpenCV stabilization, detector categories,
  and tracking. The current environment lacks local YOLO model assets.
- Experimental 3D reconstruction and evaluation against known synthetic geometry.
- Cross-platform control-station UI; current Studio and live capture launcher target
  Windows and need a separate Linux usability pass.
- Windows network scripts still need execution on the Windows laptop. The scripts are
  present and include snapshot/restore behavior, but this checkout does not prove their
  safety on the target machine.
- Hardware, camera-lens, live streaming, and all physical performance validation require
  later field testing. Do not enable motor actuation as part of offline work.

## Test evidence from this session

- `./.aero-venv/bin/python -m unittest -v`: 16 tests passed, including the prior PCAP,
  UDP fixture, and statistics tests. Dependencies were installed only in ignored
  `.aero-venv/` from `requirements.txt`.
- `simulador_aero.py scenario` ran on Linux: 23 synthetic frames, 21 reconstructed,
  with the expected two deliberately omitted fragments/frames; median synthetic receive
  latency measured 1.90 ms for this local run. These are loopback measurements only.
- `aero_voo.py` completed its synthetic route in 7.2 s of simulated time with 0.123 m
  final error under configured wind acceleration.
- OpenCV optical stabilization was exercised on synthetic translated frames; no drone
  footage was available here.
- Windows-only PowerShell checks cannot be executed on this Linux host.
