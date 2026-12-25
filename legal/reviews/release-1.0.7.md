# HaizFlow 1.0.7 — scoped technical packaging review

This owner-authorized release is a hotfix based on the published 1.0.6
source. It accepts a PyTorch CDN redirect only for the already pinned
Torchaudio alignment paths. It also updates filelock from 4.2.1 to 4.7.0
in separately distributed CPU and CUDA engines to address new advisories.
The exact wheel/sdist hashes come from the upstream PyPI release; the
dependency remains MIT-licensed. Use PyAV 18.1.1 in the same engines because
PyAV withdrew 18.1.0 for an audio-decoding bug. Validate the new binding
against the unchanged corresponding LGPL media backend and regenerate the
engine notices. Rebuild and pin new engine archives without
changing older assets, model weights, engine protocol, or the Vision pack.
Keep the complete corresponding-source release. This is not independent
legal certification or a new rights clearance.

The public package must pass the complete source and QML gates, dependency
and existing legal/resource checks, and frozen Core, bootstrap and installer
acceptance. Verify full and delta updates for supported legacy versions,
including the 1.0.6 upgrade, and check the published asset sizes and digests.
Keep the existing unsigned Windows-policy caveat.
