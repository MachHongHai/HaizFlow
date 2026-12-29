# HaizFlow 1.0.9 — scoped technical packaging review

The owner requests a new desktop release and supplies the updated documentation
and landing-page screenshots. The application changes playback controls, the
Manual editor, and the Automatic and Batch workflows. The affiliate catalog
remains separate and is not changed by this release.

The dependency locks, third-party notices, license texts and runtime resource
manifests are unchanged from 1.0.8. Retain the existing component clearances
and the exact corresponding-source archive. Keep CPU 20, NVIDIA CUDA 22
and OCR 10 pinned as previously reviewed. This is a technical packaging
review, not legal certification or a change in distribution rights.

Build the installer, Core and launcher/updater from the same clean integration
commit. Require the normal legal, resource, dependency, source, frozen,
installer and in-app update checks. Verify the unchanged 1.0.2 updater can
verify and reconstruct the Full Core when no exact delta exists. Verify public
asset sizes and digests before making the release Latest. Leave previous
release tags and assets unchanged and retain the unsigned Windows caveat.
