# AERO development rules

- Continue from the current repository state; inspect local changes and history before editing.
- Make technical progress in each session; do not invent calendar schedules or stop after planning.
- Prefer offline simulation, synthetic data, and public data with verified licenses when hardware is unavailable.
- Keep simulation, recorded-media analysis, and physical operation clearly separated in code and UI.
- No physical motor actuation or automatic connection to the drone. Communications used by new modules must default to loopback or in-process transports.
- Preserve the R$ 0 budget; do not buy services, hardware, or data.
- Do not change host network configuration. Windows network tools must be explicitly invoked, back up prior state, and provide restoration.
- Add tests before implementation for new behavior, run relevant and full test suites, correct failures, and report platform-only checks that could not run.
- Measure CPU/RAM and capture actual UI screenshots when the display environment permits; label synthetic measurements accurately.
- Update `PROJECT_STATE.md` with evidence, limitations, and a prioritized pending queue. Commit and push validated work unless a real technical or authorization block prevents it.
- Parallelize independent read-only audits or isolated changes when useful; coordinate shared-file edits.
