# HaizFlow 1.0.8 — scoped technical packaging review

The owner requested this desktop release and in-app updates from 1.0.2.
The application changes the editor, library, provider and download flows,
MCP capabilities, and the optional product viewer. The product viewer
ships without the private Affiliate admin service, credentials, local
sample files, draft products, or draft media. Product publication is separate.

No new bundled third-party assets, libraries, models, or engine builds are
introduced relative to 1.0.7. Preserve the existing license notices and
clearance evidence, complete corresponding-source release, and pinned
CPU 20, NVIDIA CUDA 22, and OCR 10 resources. This is a technical packaging
review, not independent legal certification or a change in rights.

The reviewed resource packs do not ship the optional Pillow ImageMath
or Transformers serving components. Core must explicitly exclude ImageMath
and pass the frozen inventory check. See `docs/dependency-security.md`.

Build Core and both bootstrap layouts from the same clean commit. Require
the full source, legal, dependency and QML gates, frozen and installer
acceptance, verified Full Core compatibility with 1.0.2, and update/launcher
acceptance on isolated copies. Verify public release asset digests and leave
earlier release tags and assets unchanged. Preserve the unsigned caveat.
