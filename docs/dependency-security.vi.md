# Chính sách an toàn dependency và model

[Tài liệu](README.vi.md) · [Sẵn sàng phát hành](release-readiness.vi.md) · [English](dependency-security.md)

Rà soát gần nhất: **2026-12-25**
Rà soát tiếp theo: **trước mọi release**

Tài liệu xác định trust boundary cho Python package, native tool và model artifact. Ngoại lệ được liệt kê chỉ có hiệu lực tạm thời và không cho phép bỏ qua advisory mới.

## Audit bắt buộc

### Rà soát các mô-đun tùy chọn cho 1.0.8 (25/12/2026)

[CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) ảnh hưởng tới mô-đun tùy chọn ImageMath. HaizFlow không dùng mô-đun này. Các gói CPU 20, CUDA 22 và Vision 10 đã được xác minh mã băm và không chứa ImageMath hoặc phần mở rộng của nó. Core chủ động loại cả hai khi đóng gói và kiểm tra lại tệp thực tế. Rà soát này chỉ áp dụng cho các gói nêu trên đến **31/01/2027**, không áp dụng cho môi trường Python phát triển hay các cảnh báo bảo mật khác.

[CVE-2026-145808](https://nvd.nist.gov/vuln/detail/CVE-2026-145808) liên quan đến máy chủ của Transformers. Các gói đã kiểm tra không chứa máy chủ này; HaizFlow chạy model qua tiến trình xử lý riêng. Việc rà soát áp dụng cùng mã băm và thời hạn, không ảnh hưởng tới các cảnh báo Transformers khác.

### Cập nhật an toàn 1.0.5 (2026-11-15)

Audit chặn lock CPU/CUDA cũ do các lỗi mới được công bố trong NLTK và
OpenTelemetry. Nâng NLTK lên 3.10.4, OpenTelemetry API lên 1.45.2 và các gói
SDK liên quan theo ràng buộc tương thích; xóa ngoại lệ NLTK cũ. Build lại hai
engine từ lock SHA-256 mới và kiểm thử EXE thực tế. Không thêm ngoại lệ mới.

Nguồn upstream: [NLTK 3.10.4](https://github.com/nltk/nltk/releases/tag/v3.10.4),
[OpenTelemetry 1.45.2](https://github.com/open-telemetry/opentelemetry-python/releases/tag/v1.45.2).

```powershell
.\scripts\audit-dependencies.ps1
```

Script audit lock của Core và từng engine phát hành riêng bằng `pip-audit` đã pin. Advisory mới làm release gate thất bại nếu chưa có định danh, threat model, biện pháp giảm thiểu, thời hạn và ghi nhận tại đây. Core phải khớp `pyproject.toml`, `requirements-lock-py313-win64.txt` có SHA-256 và `dependency-lock-manifest.json`; engine phải khớp `engine-dependency-lock-manifest.json`.

## Kiểm soát nền

- Mọi lock Windows cố định version và SHA-256. Core chỉ resolve từ PyPI. Lock CPU/CUDA engine khai báo index PyTorch hoặc llama.cpp cần thiết và được verify độc lập trước khi đóng gói.
- Repository, revision bất biến, filename, size và full SHA-256 của model được khóa trong bootstrap manifest.
- Download được staging và chỉ promote atomic sau khi verify.
- HY-MT2 dùng `local_files_only=True`, `use_safetensors=True`, `trust_remote_code=False`.
- Loader nhận đường local đã verify và không fallback sang model download không pin.
- Release artifact không được nhúng nhầm model.
- Checkpoint tùy ý của người dùng không được coi là production model đáng tin.

## Ngoại lệ có kiểm soát

### Transformers 4.57.6

Ngoại lệ tạm: [PYSEC-2025-217](https://osv.dev/vulnerability/PYSEC-2025-217), [PYSEC-2026-2288](https://osv.dev/vulnerability/PYSEC-2026-2288), [PYSEC-2026-2289](https://osv.dev/vulnerability/PYSEC-2026-2289), [PYSEC-2026-2290](https://osv.dev/vulnerability/PYSEC-2026-2290), [CVE-2026-9856](https://github.com/advisories/GHSA-xrqw-3rrv-vx5w).

Các lỗi nằm ở đường nạp checkpoint/config không tin cậy, Trainer/conversion hoặc ghi `chat_template` do caller kiểm soát qua `save_pretrained()`. Ứng dụng chỉ nạp HY-MT2 cố định đã verify, bắt buộc safetensors, chặn remote code và không gọi `save_pretrained()` của tokenizer/processor. Chỉ nâng Transformers 5 sau khi cách diễn giải cấu hình RoPE của HY-MT2 qua compatibility và translation-quality gate.

### Mã sinh văn bản tùy chỉnh của Transformers: CVE-2026-80047

Ngoại lệ tạm đã rà soát: [PYSEC-2026-4174](https://osv.dev/vulnerability/PYSEC-2026-4174).
Phiên bản bị ảnh hưởng tải mã Python trước khi kiểm tra sự đồng ý. Worker HY-MT2
và OmniVoice chặn `load_custom_generate` trước khi nạp model, không gọi hàm gốc
và không tải tệp. Lỗi `OSError` giữ đường sinh văn bản chuẩn khi `from_pretrained`
thăm dò; yêu cầu sinh tùy chỉnh bị từ chối. Test kiểm tra các giá trị đồng ý, tính
lặp an toàn và hàm sinh chuẩn không bị thay đổi. Ứng dụng chỉ nhận checkpoint
cục bộ đã khóa, không nhận repository sinh tùy chỉnh của người dùng. Rà soát lại
trước mọi bản phát hành và chậm nhất **2026-10-08**; xóa ngoại lệ khi bản vá upstream
qua kiểm thử tương thích model. [Bản vá upstream](https://github.com/huggingface/transformers/commit/cbc1651a032b923da7f4b44b3d0e6f68e6ba6b55).

### Accelerate 1.14.0

Ngoại lệ tạm: [CVE-2026-69112](https://github.com/advisories/GHSA-4j2p-28q2-5m79).

Các hàm bị ảnh hưởng tin cậy đường dẫn shard trong `weight_map` của checkpoint. HaizFlow không nhận repository model tùy ý từ người dùng: HY-MT2 và OmniVoice chỉ dùng gói tài nguyên cục bộ, bất biến và đã đối chiếu SHA-256. Ngoài ra, `validate_checkpoint_weight_maps()` chạy ngay trước khi hai provider nạp model; hàm từ chối đường dẫn tuyệt đối, path traversal, symlink, shard bị thiếu và index hoặc shard không phải tệp thường. Xóa ngoại lệ khi Accelerate có bản vá tương thích.

### DiskCache 5.6.3

Ngoại lệ tạm: [PYSEC-2026-2447](https://osv.dev/vulnerability/PYSEC-2026-2447). Đây là dependency gián tiếp của `llama-cpp-python`; HaizFlow không dùng DiskCache để lấy model hoặc gọi `Llama.from_pretrained`. CPU path chỉ mở GGUF đã verify size/SHA-256.

### Lightning 2.6.5

Ngoại lệ tạm: [PYSEC-2026-3624 / CVE-2026-58659](https://osv.dev/vulnerability/PYSEC-2026-3624). Trong khi chờ bản tương thích đã sửa, `haizflow.core.dependency_security` chặn `_instantiator` ngoài CLI path chính thức ở cả hai namespace. Guard có regression test và tự tắt sau khi phát hiện bản upstream đã sửa.

### Torch 2.8.0+cu128

Do `pip-audit` không ánh xạ trực tiếp hậu tố CUDA, gate quét thêm version canonical. Ngoại lệ tạm: [PYSEC-2025-203](https://osv.dev/vulnerability/PYSEC-2025-203), [PYSEC-2025-204](https://osv.dev/vulnerability/PYSEC-2025-204), [PYSEC-2025-206](https://osv.dev/vulnerability/PYSEC-2025-206), [PYSEC-2026-139](https://osv.dev/vulnerability/PYSEC-2026-139), [PYSEC-2026-2286](https://osv.dev/vulnerability/PYSEC-2026-2286), [PYSEC-2025-194](https://osv.dev/vulnerability/PYSEC-2025-194), [CVE-2025-2999](https://osv.dev/vulnerability/CVE-2025-2999), [CVE-2025-3001](https://osv.dev/vulnerability/CVE-2025-3001).

WhisperX 3.8.6 khóa compatibility family Torch 2.8. HaizFlow không nhận checkpoint Torch của user hoặc expose PT2/JIT/Trainer. HY-MT2 dùng safetensors, Whisper dùng CTranslate2. Chỉ năm alignment asset `en/fr/de/es/it` đã pin được phép; VAD được khóa commit/size/checksum.

### Checkpoint Demucs

HaizFlow khóa host/URL/size/full SHA-256 của `htdemucs` và không cho resolve repository tùy ý. Chỉ subprocess Demucs nhận `TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1` sau verify; main process và worker khác không nhận override này.

## Mạng và dữ liệu

CPU/CUDA khóa `multidict==6.9.1` để nhận bản sửa rò rỉ tham chiếu
[GHSA-54p9-h82j-f925](https://github.com/aio-libs/multidict/security/advisories/GHSA-54p9-h82j-f925).
Đây là nâng cấp bản vá, không thêm ngoại lệ vào vulnerability gate. Hai môi
trường engine phải qua kiểm phiên bản, phép toán items-view và frozen smoke.

| Tính năng | Dữ liệu ra khỏi máy |
| --- | --- |
| Tải model | Request file cố định và transport metadata |
| Nhập URL/kênh | URL công khai, cookie đã cấu hình và provider response |
| Dịch bằng Gemini API | Nội dung phụ đề cần dịch, chỉ khi người dùng chọn |
| Đăng mạng xã hội | Media/nội dung đã chọn và credential provider |
| Xuất chẩn đoán | Log giới hạn và redact; không có media/metadata dự án |

WhisperX, HY-MT2, OmniVoice, Demucs, OCR, FFmpeg và project storage chạy local khi đủ asset.

## Yêu cầu thay đổi

Đổi package, model, host, deserializer, binary hoặc provider cần bằng chứng tương thích, review license, audit vulnerability, integrity metadata bất biến, test failure/corrupt/cancel và cập nhật threat model. Ngoại lệ hết hiệu lực khi mitigation không còn khớp implementation hoặc đã có bản sửa tương thích.
