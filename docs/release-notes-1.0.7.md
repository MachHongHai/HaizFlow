# HaizFlow 1.0.7

- Sửa lỗi cài Whisper Small và Whisper Turbo: trình tải chấp nhận địa chỉ mới của PyTorch cho các tệp căn thời gian phụ đề đã được xác minh. ([#7](https://github.com/MachHongHai/HaizFlow/issues/7))
- Cập nhật bảo mật cho gói xử lý CPU và NVIDIA. Nếu ứng dụng báo có gói mới, hãy cập nhật trong **Gói tài nguyên**; không cần tải lại mô hình đã có.
- Từ HaizFlow 1.0.2 trở lên, mở **Phiên bản mới** trong ứng dụng để cập nhật, rồi vào **Cài đặt → Gói tài nguyên** và bấm **Thử lại**. Dự án và các tệp mô hình đã tải hợp lệ được giữ nguyên.

---

- Fixed installation of Whisper Small and Whisper Turbo when PyTorch redirects the pinned subtitle-alignment files to its CDN.
- Updated the CPU and NVIDIA processing packs with a security fix. Update the packs in **Resource Packs** when prompted; existing models can be reused.
- From HaizFlow 1.0.2 or later, update in the app, then go to **Settings → Resource Packs** and select **Retry**.

For a fresh installation, use `HaizFlow-1.0.7-Setup.exe`. The Windows installer is unsigned; Windows policy may warn about or block it.
