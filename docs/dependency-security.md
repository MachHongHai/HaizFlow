# Dependency and model security policy

[Documentation](README.md) · [Release readiness](release-readiness.md) · [Tiếng Việt](dependency-security.vi.md)

Last reviewed: **2026-12-25**
Next review: **before every release**

This policy defines the trust boundary for Python packages, native tools, and model artifacts used by HaizFlow. A listed exception is temporary and does not waive future advisories.

## Mandatory audit

### 1.0.8 optional component review (2026-12-25)

[CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) affects the optional Pillow ImageMath module. HaizFlow does not use it. The reviewed CPU 20, CUDA 22 and Vision 10 archives have matching SHA-256 digests and do not contain ImageMath or its native extension, including in the embedded Python archive. Core explicitly excludes both and verifies the final build inventory. The audit accepts this one advisory only while the pinned resource artifacts still match, through **2027-01-31**. Re-review for every release and switch to a compatible patched Pillow release when available. This is not a waiver for development Python environments or other Pillow advisories.

[CVE-2026-145808](https://nvd.nist.gov/vuln/detail/CVE-2026-145808) concerns the optional Transformers serving CLI. The same immutable engine archives do not contain that CLI or its serving modules. HaizFlow runs inference over its own worker interface; it does not start a Transformers HTTP server. The same pin and review deadline apply, and other Transformers advisories remain subject to the normal audit.

### 1.0.5 security refresh (2026-11-15)

The release audit blocked the previous CPU/CUDA locks on newly reported NLTK
and OpenTelemetry findings. Upgrade NLTK to 3.10.4 and OpenTelemetry API to
1.45.2, including its matching SDK/exporter family where required. Remove the
older NLTK exception rather than suppressing the new findings. Rebuild both
engines from the regenerated SHA-256 locks and rerun frozen import smoke tests.
No new advisory exception is added.

Upstream fixes: [NLTK 3.10.4](https://github.com/nltk/nltk/releases/tag/v3.10.4),
[OpenTelemetry 1.45.2](https://github.com/open-telemetry/opentelemetry-python/releases/tag/v1.45.2).

### 1.0.4 security refresh (2026-10-25)

The release audit identified new advisories in the previous locks. Fixed pins:
Pillow 13.0.0, certifi 2026.10.19 and setuptools 84.1.0 in Core/build tooling;
Pillow/certifi in every engine; filelock 4.2.1 and opentelemetry-api 1.45.1 in
CPU/CUDA engines, with its required OpenTelemetry SDK/exporter family updated
together to 1.45.1 / 0.66b1 (including exporter common/HTTP transport packages).
No new advisory exception was added. Unrelated locked package versions and
model artifacts are unchanged. Edge TTS's GitHub archive URL now
has a `.tar.gz` extension for resolver compatibility; its commit and verified
archive SHA-256 are unchanged. Complete wheel license texts remain mandatory.

Upstream evidence: [Pillow](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html),
[certifi](https://github.com/certifi/python-certifi/security/advisories/GHSA-6q48-6c7w-9gw2),
[setuptools](https://github.com/pypa/setuptools/security/advisories/GHSA-xmj3-9gf7-h52w),
[filelock](https://github.com/tox-dev/filelock/releases/tag/4.2.1),
[OpenTelemetry](https://github.com/open-telemetry/opentelemetry-python/security/advisories/GHSA-xcq7-p3pf-p88h).

Every release candidate must run:

```powershell
.\scripts\audit-dependencies.ps1
```

The script audits the Core lock and every separately shipped engine lock with a pinned `pip-audit`. A new advisory fails the gate unless it is identified, threat-modeled, mitigated, time-bounded, and recorded here. Core must match `pyproject.toml`, the SHA-256-locked `requirements-lock-py313-win64.txt`, and `dependency-lock-manifest.json`; engine artifacts must match `engine-dependency-lock-manifest.json`.

## Baseline controls

- Every Windows lock fixes exact versions and SHA-256 hashes. Core resolves only from PyPI. Dedicated CPU/CUDA engine locks declare their required PyTorch or llama.cpp index and are verified independently before packaging.
- Model repository, immutable revision, filename, expected size, and full SHA-256 are fixed in the bootstrap manifest.
- Downloads are staged and atomically promoted only after integrity verification.
- HY-MT2 uses `local_files_only=True`, `use_safetensors=True`, and `trust_remote_code=False`.
- Runtime loaders receive verified local paths and do not silently fall back to unpinned model downloads.
- Release artifacts must not accidentally contain model payloads.
- User-provided checkpoints are not accepted as trusted production models.

## Controlled exceptions

### Transformers 4.57.6

Temporarily accepted: [PYSEC-2025-217](https://osv.dev/vulnerability/PYSEC-2025-217), [PYSEC-2026-2288](https://osv.dev/vulnerability/PYSEC-2026-2288), [PYSEC-2026-2289](https://osv.dev/vulnerability/PYSEC-2026-2289), [PYSEC-2026-2290](https://osv.dev/vulnerability/PYSEC-2026-2290), and [CVE-2026-9856](https://github.com/advisories/GHSA-xrqw-3rrv-vx5w).

The affected paths load untrusted checkpoints/configuration, expose Trainer/conversion surfaces, or write caller-controlled `chat_template` keys through `save_pretrained()`. HaizFlow loads a fixed, checksum-verified HY-MT2 artifact, refuses remote code, requires safetensors, and never calls tokenizer or processor `save_pretrained()`. Transformers 5 is not substituted until its interpretation of the HY-MT2 RoPE configuration passes compatibility and translation-quality gates.

### Transformers custom generation: CVE-2026-80047

Reviewed temporary exception: [PYSEC-2026-4174](https://osv.dev/vulnerability/PYSEC-2026-4174).
Affected versions download custom generation Python before checking consent.
HY-MT2 and OmniVoice install a process-local denial of `load_custom_generate`
before loading weights. The guard raises `OSError` without calling the original:
normal `from_pretrained` retains standard generation, and explicit custom
generation requests fail before downloading files. Tests cover consent values,
idempotence and unchanged standard generation. HaizFlow accepts only pinned local
checkpoints, not caller-selected generation repositories. Re-review before every
release and by **2026-10-08**; remove the exception after a patched dependency
passes model compatibility tests. [Upstream fix](https://github.com/huggingface/transformers/commit/cbc1651a032b923da7f4b44b3d0e6f68e6ba6b55).

### Accelerate 1.14.0

Temporarily accepted: [CVE-2026-69112](https://github.com/advisories/GHSA-4j2p-28q2-5m79).

The affected Accelerate functions trust shard paths from a checkpoint `weight_map`. HaizFlow does not accept user model repositories: HY-MT2 and OmniVoice use immutable, SHA-256-verified local resource packs. In addition, `validate_checkpoint_weight_maps()` runs immediately before either provider loads a model. It rejects absolute paths, traversal, symlinks, missing shards, and any non-regular index or shard. Remove this exception when a compatible patched Accelerate release is published.

### DiskCache 5.6.3

Temporarily accepted: [PYSEC-2026-2447](https://osv.dev/vulnerability/PYSEC-2026-2447).

DiskCache is transitive through `llama-cpp-python`. HaizFlow neither uses DiskCache for model acquisition nor calls `Llama.from_pretrained`; the CPU path opens a fixed GGUF file verified by size and SHA-256. Remove this exception when upstream provides a compatible fixed dependency path.

### Lightning 2.6.5

Temporarily accepted: [PYSEC-2026-3624 / CVE-2026-58659](https://osv.dev/vulnerability/PYSEC-2026-3624).

`pyannote-audio` requires Lightning. Until a compatible fixed release is available, `haizflow.core.dependency_security` rejects checkpoint-requested `_instantiator` imports outside the official CLI paths in both Lightning namespaces. The guard is regression-tested and disables itself after a fixed upstream version is detected.

### Torch 2.8.0+cu128 family

Because `pip-audit` cannot directly map the CUDA local-version suffix, the release gate also audits canonical Torch, TorchAudio, and TorchVision versions. Temporarily accepted advisories are [PYSEC-2025-203](https://osv.dev/vulnerability/PYSEC-2025-203), [PYSEC-2025-204](https://osv.dev/vulnerability/PYSEC-2025-204), [PYSEC-2025-206](https://osv.dev/vulnerability/PYSEC-2025-206), [PYSEC-2026-139](https://osv.dev/vulnerability/PYSEC-2026-139), [PYSEC-2026-2286](https://osv.dev/vulnerability/PYSEC-2026-2286), [PYSEC-2025-194](https://osv.dev/vulnerability/PYSEC-2025-194), [CVE-2025-2999](https://osv.dev/vulnerability/CVE-2025-2999), and [CVE-2025-3001](https://osv.dev/vulnerability/CVE-2025-3001).

WhisperX 3.8.6 declares the Torch 2.8 compatibility family. HaizFlow does not accept user Torch checkpoints or expose PT2, JIT, Trainer, or the affected operator paths. HY-MT2 uses pinned safetensors; Whisper uses a pinned CTranslate2 model. Only five checksum-pinned torchaudio alignment assets (`en`, `fr`, `de`, `es`, `it`) are allowed. Other languages retain Whisper timing and use internal segmentation. VAD is commit-, size-, and checksum-pinned.

### Demucs checkpoint format

Demucs 4.0.1 loads an upstream model class through `torch.load`. HaizFlow fixes the `htdemucs` host, URL, size, and full SHA-256 and prevents arbitrary repository resolution. Only the isolated Demucs subprocess receives `TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1`, after verification. The main process and other workers never receive that override.

## Network and data exposure

### aiohttp engine transport patch (2026-10-20)

The 1.0.3 audit newly reported CPU/CUDA's aiohttp 3.14.3 for
[GHSA-2g87-pp6c-29x5](https://github.com/aio-libs/aiohttp/security/advisories/GHSA-2g87-pp6c-29x5),
[CVE-2026-111063](https://github.com/aio-libs/aiohttp/security/advisories/GHSA-494j-54xm-rwp3)
and [CVE-2026-111064](https://github.com/aio-libs/aiohttp/security/advisories/GHSA-5wr8-gcqf-gqf3).
Upstream fixes are in 3.14.4. Both engines now pin 3.14.5 plus its required
yarl 1.25.1, matching the existing Core lock. All other engine package
versions remain unchanged. This is an upgrade, not an audit exception.
Regenerate exact hashes/notices and rebuild the shipping engines; the
earlier private draft artifacts must not be published.

CPU/CUDA pin `multidict==6.9.1`, containing the reference-leak fix for
[GHSA-54p9-h82j-f925](https://github.com/aio-libs/multidict/security/advisories/GHSA-54p9-h82j-f925).
This is a patch upgrade, not a new audit exception. Both engine environments
must pass version/items-view checks and frozen smoke.

| Feature | Data crossing the local boundary |
| --- | --- |
| Model bootstrap | Requests for fixed model files and transport metadata |
| URL/channel import | Submitted public URL, configured platform cookies, provider response |
| Gemini API translation | Subtitle text required for translation, only when selected |
| Social publishing | Explicitly selected media, post content, provider credentials |
| Diagnostic export | Bounded redacted application/model logs; no project media or metadata |

WhisperX, HY-MT2, OmniVoice, Demucs, OCR, FFmpeg, and project storage remain local after verified assets are present.

## Review requirements


A package, model, download host, deserializer, native binary, or provider change requires compatibility evidence, license review, vulnerability audit output, immutable integrity metadata where applicable, failure/corruption/cancellation tests, and an updated threat model. An exception expires when its mitigation no longer matches the implementation or a compatible fixed release becomes available.
