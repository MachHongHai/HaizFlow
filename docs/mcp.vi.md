# Kết nối HaizFlow với AI agent

[Trang chính](../README.vi.md) · [Sử dụng](user-guide.vi.md) · [English](mcp.md)

MCP cho phép agent tương thích làm việc với dự án, phụ đề, xử lý video, tải xuống và đăng bài trong HaizFlow. Giữ HaizFlow mở trong lúc dùng kết nối.

![Cài đặt MCP với nút kết nối và hướng dẫn thiết lập agent](images/screenshots/mcp-settings.png)

## Kết nối trong bốn bước

1. Mở **Cài đặt → MCP**, bật kết nối và xem lại các quyền.
2. Trong **Hướng dẫn kết nối**, chọn agent: Codex, Claude Code, Claude Desktop, Antigravity hoặc ứng dụng tương thích khác.
3. Làm theo hướng dẫn đang hiển thị. Sao chép **Command** và từng **Argument** vào các ô riêng, hoặc dùng yêu cầu thiết lập/cấu hình mà app tạo cho agent đó. Giữ nguyên các máy chủ khác đã có.
4. Lưu và kết nối lại máy chủ trong agent. Bấm **Sao chép câu lệnh thử** trong HaizFlow, rồi gửi sang agent để kiểm tra.

Dùng thông tin được tạo trên máy của bạn, không chép đường dẫn trong ảnh minh họa. Nếu agent hỏi loại kết nối, chọn **STDIO**, không nhập địa chỉ web.

| Agent | Dùng phần nào trong hướng dẫn HaizFlow? |
| --- | --- |
| Codex | Command và từng Argument riêng biệt. |
| Claude Code | Yêu cầu thiết lập được tạo sẵn; duyệt thay đổi nếu agent hỏi. |
| Claude Desktop | Cấu hình có sẵn và hướng dẫn mở cài đặt MCP cục bộ. |
| Antigravity IDE/App | Chọn đúng phiên bản bạn dùng rồi sao chép cấu hình. |
| Agent tương thích khác | Máy chủ stdio cục bộ với đúng Command và từng Argument. |

Cấu hình có thể trỏ tới tệp Core theo phiên bản. Sau khi cập nhật hoặc chuyển vị trí HaizFlow, sao chép lại thông tin hiện tại nếu lệnh cũ không còn chạy. Không đổi Command thành lệnh mở giao diện thông thường hoặc thêm shortcut tự khởi động.

## Quyền thao tác

Bật MCP sẽ cấp quyền điều khiển, dùng dịch vụ trực tuyến, xóa và đăng bài cho lần mở app hiện tại. Tắt từng quyền bạn không muốn cấp. Nếu tắt quyền điều khiển, agent chỉ còn xem thông tin. Thoát HaizFlow sẽ đặt lại MCP và các quyền.

Khi đã có quyền phù hợp, các yêu cầu xử lý, xóa hoặc đăng bài không cần xác nhận thêm trong trang MCP của HaizFlow. Agent vẫn có thể hỏi theo chính sách riêng. Hãy chỉ rõ dự án, video và tài khoản cần dùng; dịch vụ trực tuyến có thể tính phí.

## Kiểm tra kết nối

**Kiểm tra HaizFlow** kiểm tra phía app. Kết quả thành công chưa có nghĩa agent đã được cài đúng; cần gửi câu lệnh thử ngay trong agent nữa.

Nếu chưa kết nối được:

- Kiểm tra HaizFlow đang mở và MCP đã bật.
- Sao chép lại thông tin hiện tại, mỗi Argument vào một ô riêng.
- Lưu và kết nối lại máy chủ trong agent.
- Bấm **Kiểm tra HaizFlow**, rồi thử lại từ agent.

## Dùng gọn, tiết kiệm lượt trao đổi

Yêu cầu đúng dự án và phần cần làm, thay vì đọc toàn bộ dữ liệu. Ví dụ: “Mở dự án X, xem ba câu phụ đề này và đề xuất sửa xưng hô.” Xem đề xuất trước khi yêu cầu áp dụng hoặc đăng bài.

Cấu hình MCP gọn mặc định giúp giảm thông tin lặp lại, không bảo đảm tiết kiệm một mức quota cố định. Các lệnh và ví dụ chuyên sâu nằm trong phần mở rộng của [tài liệu tiếng Anh](mcp.md).

## Thư viện, lớp và xuất theo phạm vi

- Agent có thể tìm tư liệu trong **Thư viện**, nhập nguồn vào dự án Tự động/Thủ công còn trống, thêm vào Hàng loạt hoặc thêm lớp trên timeline. Chọn một video trong Thư viện để lấy tiếng làm lớp âm thanh hoặc nhạc nền. Agent dùng ID tư liệu, không nhận đường dẫn lưu nội bộ.
- Trong nhóm `library`, dùng `library_add_files` để thêm tệp cục bộ; dùng `library_downloads` và `library_add_downloads` để chép video hoặc âm thanh từ dự án Tải xuống theo ID. Tệp gốc vẫn được giữ.
- Với liên kết bạn có quyền sử dụng, gọi `library_link_inspect`, chờ trạng thái sẵn sàng trong `library_status`, rồi gọi `library_link_start` với đúng URL và chọn video hoặc chỉ âm thanh. Kiểm tra và tải cần quyền Online. `library_remove` cần quyền Xóa và chỉ xóa bản sao trong Thư viện.
- `editor_layers` trả nhóm lớp và vị trí từ trên xuống (`stack_group`, `stack_index`). Dùng `layer_order` để đổi thứ tự trong cùng nhóm; Watermark và phụ đề dịch (`subtitle_track`) thuộc nhóm Hình & chữ; vùng nhận diện nguồn thuộc nhóm Che phụ đề. Dùng `layer_effects` để chỉnh hiệu ứng vào/ra cho chữ, ảnh và video chèn mà không đổi các thuộc tính khác.
- Agent có thể thêm phụ đề, đặt chữ mở đầu theo mẫu, thêm và chỉnh vùng làm mờ/vá nền, xếp lớp và chỉnh điểm chuyển động hoặc âm lượng. Các thao tác dùng đúng dự án đang mở và từ chối lớp khóa hay bản dựng đã thay đổi. Vá nền vẫn cần áp dụng vùng; đổi độ mờ không tự chạy OCR.
- Có thể xuất **MP4/WAV** toàn bản hoặc theo khoảng thời gian, và xử lý/xuất **Hàng loạt** theo các video đã chọn hay chỉ video chưa hoàn tất. Không tự ghi đè. Một yêu cầu được nhận không có nghĩa đã chạy xong; hãy kiểm tra tiến độ.
- Quản trị danh sách TikTok Shop, khóa API, đăng nhập và các tính năng dựng đa nguồn đã gỡ không nằm trong MCP.
