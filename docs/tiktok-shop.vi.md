# Danh sách sản phẩm TikTok Shop

Danh sách nằm ở [`catalog/tiktok-shop.json`](../catalog/tiktok-shop.json). Nó được chỉnh riêng với app, không cần build lại để thay sản phẩm.

1. Mở PowerShell trong thư mục mã nguồn và chạy:

   ```powershell
   .\.venv\Scripts\python.exe .\scripts\edit-tiktok-shop.py
   ```

2. Thêm tối đa sáu sản phẩm: nhập tên, mô tả ngắn, dán link tiếp thị TikTok Shop và chọn ảnh nếu muốn. Dùng **Lên / Xuống** để đổi thứ tự.
3. Bật **Hiện cửa sổ sản phẩm khi mở HaizFlow**, bấm **Lưu danh sách**, rồi đưa `catalog/tiktok-shop.json` và các ảnh mới trong `catalog/media/` lên nhánh `main`. Nếu chỉ đổi chữ, link hoặc thứ tự, có thể dùng [trình chỉnh sửa tệp trên GitHub](https://github.com/MachHongHai/HaizFlow/edit/main/catalog/tiktok-shop.json) sau khi tính năng được đưa lên `main`.

Danh sách hiện mặc định **tắt**. Muốn ngừng hiển thị, bỏ dấu chọn rồi cập nhật tệp trên `main`; không cần xóa các sản phẩm. App đọc danh sách khi khởi động, sau khi giao diện đã mở. Khi mạng lỗi, app có thể dùng danh sách hợp lệ đã lưu trong tối đa 24 giờ. Khi không có danh sách hợp lệ, app không hiện cửa sổ.

Chỉ đưa thông tin công khai vào danh sách: tên, mô tả, ảnh có quyền dùng và link chia sẻ sản phẩm. Không dán khóa API, cookie hay link quản trị TikTok. Chỉ người có quyền ghi vào nhánh `main` mới thay được danh sách mà app lấy về.

Để xem thử từ mã nguồn mà không đăng danh sách, đặt một tệp cùng định dạng tại
`build/tiktok-shop-local/tiktok-shop.json` và ảnh tại `build/tiktok-shop-local/media/`, rồi mở lại app.
Đường dẫn này chỉ dùng trong bản dev, không đọc mạng hay mở link khi xem sản phẩm mẫu.
Muốn dev đọc danh sách thật, đổi tên hoặc di chuyển tệp mẫu ra khỏi vị trí đó.
