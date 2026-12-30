# Sử dụng HaizFlow

[Trang chính](../README.vi.md) · [Cài đặt](install.vi.md) · [English](user-guide.md)

## Video đầu tiên

1. Chọn **Dự án mới → Thủ công**, đặt tên và nhập video từ tệp.
2. Trong công cụ **Nhận dạng & dịch**, chọn model nhận dạng, model dịch và ngôn ngữ đích, rồi chạy.
3. Xem lại nội dung phụ đề, chỉnh câu chữ và tên riêng trước khi tạo giọng.
4. Nếu cần, dùng **Hình ảnh** để tìm và che phụ đề gốc; dùng **Giọng đọc** để tạo giọng.
5. Phát xem trước, kiểm tra âm lượng và thời gian. Chọn **Xuất**, chọn nơi lưu và xác nhận.

Bạn không phải chạy đủ các công cụ. Chỉ chỉnh phụ đề hoặc nhạc nền cũng có thể xuất video.

## Định dạng tệp nguồn

- **Video:** MP4, MOV, MKV, WebM, M4V, AVI, MPEG/MPG, TS/MTS/M2TS và WMV.
- **Âm thanh:** M4A, MP3, WAV, FLAC, AAC, OGG, Opus và WMA.

Bạn có thể chọn, kéo thả hoặc thay nguồn bằng các tệp này. Với tệp chỉ có âm thanh, HaizFlow tạo bản làm việc có nền đen và giữ nguyên tệp gốc. Trong **Thủ công**, bạn có thể nhận dạng, dịch và **Xuất SRT** mà không cần xuất video.

## Chọn cách làm việc

- **Thủ công:** chỉnh từng công cụ độc lập; phù hợp khi bạn cần kiểm tra và sửa chi tiết.
- **Tự động:** đặt ngôn ngữ, model, giọng, hình ảnh và âm thanh trước khi chạy một video.
- **Hàng loạt:** thêm nhiều video vào hàng đợi và dùng thiết lập chung. Theo dõi tiến trình và kết quả của từng video.
- **Tải xuống:** nhập video, kênh hoặc âm thanh từ liên kết công khai được hỗ trợ.
- **Đăng mạng xã hội:** chuẩn bị bài đăng và gửi qua tài khoản Zernio của bạn.

Dùng Quay lại/Tiến tới để chuyển trang. Hoàn tác/Làm lại trong trình sửa dành cho các thay đổi chỉnh sửa, không phải lịch sử trang.

Ở **Trang chủ**, bấm **Chọn** để đánh dấu nhiều dự án, hoặc **Chọn tất cả** để đánh dấu các dự án đang hiển thị. Bấm **Xong** để thoát chế độ chọn.

Trong **Tự động**, nhập video rồi mở nhóm cần chỉnh: **Dịch & giọng**, **Phụ đề & hình ảnh** hoặc **Âm thanh**. Bật **Duyệt phụ đề trước khi tạo giọng** trong nhóm **Dịch & giọng** nếu muốn kiểm tra bản dịch trước khi lồng tiếng. Bấm **Xử lý** để chọn nơi lưu; sau khi hoàn tất, bấm **Xem kết quả** hoặc chuyển giữa **Nguồn** và **Kết quả** ngay trong ô xem. Muốn chạy lại một video đã hoàn tất, mở menu **… → Xử lý lại**.

**Xuất SRT** lưu phụ đề gốc, bản dịch hoặc cả hai. Khi video kết quả đã sẵn sàng, SRT bản kết quả khớp tốc độ xuất; nếu chưa có bản kết quả khớp, bản dịch dùng thời gian của video nguồn.

## Tải từ Douyin

Cài **Trình duyệt Douyin (Chromium)** tại **Cài đặt → Gói tài nguyên**, rồi bấm **Tạo phiên Douyin** trong trang Tải xuống. Nếu Douyin yêu cầu xác minh, hãy thao tác trong cửa sổ vừa mở. Trình duyệt tự đóng khi phiên đã sẵn sàng; phiên dùng chung cho Video, Kênh và Âm thanh.

Bạn không cần đăng nhập hoặc dùng dữ liệu trình duyệt cá nhân. Khi chưa cài gói, app thông báo và không tự tải. Chỉ bấm **Làm mới phiên** khi cần tạo lại phiên.

## Nhận dạng và dịch

Chọn model nhận dạng, model dịch và ngôn ngữ đích trong **Nhận dạng & dịch**.

Whisper nhận dạng lời nói. Bạn có thể dịch trên máy với HY-MT2 hoặc chọn Gemini, OpenAI, DeepSeek, OpenRouter, API tương thích tùy chỉnh. Chọn key sử dụng tại **Cài đặt → API Key**; chọn nhà cung cấp và model trong từng dự án. Xem [hướng dẫn API](translation-api.vi.md).

Các ngôn ngữ đích gồm tiếng Việt, Anh, Trung, Nhật, Hàn và Tây Ban Nha. Chọn thêm model giọng đọc phù hợp với ngôn ngữ đích.

Mở **Văn phong & hướng dẫn** để đặt cách dịch, bối cảnh, tên nhân vật và xưng hô. **Mức/Suy luận** được chọn riêng khi model hỗ trợ; đổi văn phong không tự tăng suy luận. Nhãn model miễn phí không bảo đảm còn hạn mức hoặc máy chủ luôn sẵn sàng.

Nếu đã tách giọng, xem dòng nguồn nhận dạng để biết công cụ đang dùng track giọng hay âm thanh nguồn. Video có tiếng ồn, tiếng nhạc lớn hoặc lời nói chồng nhau cần được kiểm tra kỹ hơn.

## Chỉnh phụ đề

Chọn đoạn trên timeline để sửa nội dung, thời gian và kiểu chữ. Mở cửa sổ chỉnh nội dung để xem các đoạn trước/sau. **Lưu** chỉ khả dụng khi có thay đổi; **Bỏ thay đổi** trả lại nội dung đã lưu.

Bạn có thể đổi kích thước, màu, viền, bóng và vùng hiển thị. Kéo vùng phụ đề trong preview để điều chỉnh bố cục. Phụ đề karaoke tô theo thời gian từng từ.

Mở danh sách font để xem mẫu trước khi chọn. Bangers là mặc định cho chữ Latin; tiếng Trung, Nhật, Hàn có font phù hợp và font dự phòng khi cần. Bạn không phải cài thêm font.

Nhập hoặc xuất SRT gốc/bản dịch từ trình sửa. Sau khi nhập, kiểm tra lại nội dung và thời gian, nhất là tệp lẫn nhiều ngôn ngữ. Nhập SRT không tự dịch nội dung trong tệp.

Xem lại bản dịch và tên riêng. Khi đổi nội dung sau khi đã tạo giọng, tạo lại những đoạn cần thiết để lời và phụ đề khớp nhau.

Sửa phụ đề không tự tạo lại giọng. Dùng phạm vi tạo giọng để cập nhật đúng các câu đã sửa.

## Hình ảnh và phụ đề gốc

Mở bộ chọn **Khung hình đầu ra** để so sánh **Tỷ lệ gốc**, **9:16 Nền mờ** và **9:16 Đầy khung** trên cùng một video ngang mẫu. Trong **Tự động**, bộ chọn nằm ở **Phụ đề & hình ảnh**; trong **Thủ công**, nó nằm ở thanh công cụ trên. Ảnh trong menu là minh họa, không phải khung hình của dự án đang mở.

Trong **Tự động → Phụ đề & hình ảnh**, mục **Che phụ đề gốc** dùng chung một cảnh mẫu để so sánh **Giữ nguyên**, **Làm mờ** và **Vá nền**. Hình mẫu không phải kết quả của video đang mở. Bấm **Chỉnh vùng che** để xem nguồn thật; nếu cần, tắt **Tự động nhận diện**, khoanh vùng và bấm **Lưu**. Chọn cách che hay chỉnh vùng không tự chạy xử lý.

Bạn có thể đổi phông, đậm/nghiêng, màu chữ và viền ngay cả khi bật **Tự căn vị trí phụ đề theo vùng che**. Kéo trực tiếp phụ đề nếu muốn chuyển sang đặt vị trí bằng tay.

OCR tìm vùng chữ để che phụ đề gốc. Tua qua vài thời điểm để kiểm tra vùng che; trong Tự động, xem phần che đã xử lý ở ô **Kết quả**.

Trong **Thủ công → Che phụ đề**, bộ ảnh mẫu minh họa cách xử lý của vùng đang chọn. Chọn cách che, rồi dùng khung xem để so sánh trên video thật. Kéo khung để di chuyển hoặc kéo cạnh/góc để đổi kích thước.

Watermark có thể là chữ, ảnh hoặc video. **Di chuyển** được bật mặc định; bỏ tick để giữ vị trí cố định. Kéo và xem trước vị trí, kích thước, độ trong suốt. Khi kéo phụ đề bằng tay, app bỏ tự căn vào vùng che để không đưa chữ về vị trí cũ. Chỉ thêm tài sản bạn có quyền sử dụng.

## Giọng đọc

Chọn giọng trước khi bấm **Tạo giọng**. Có thể nghe mẫu trước khi chạy cả video.

Trong Thủ công, chọn phạm vi **Toàn bộ**, **Câu này** hoặc chọn một số câu trên timeline. **Câu này** theo câu đang chọn/vị trí đang xem; kiểm tra câu được đánh dấu trước khi chạy. Chỉ các câu trong phạm vi đó được tạo lại, những đoạn giọng còn hợp lệ khác được giữ nguyên.

Nếu đã sửa lời của một câu từng có giọng, **Chọn câu đã sửa** trong cửa sổ Tạo giọng sẽ chọn sẵn các câu cần cập nhật. Có thể bỏ chọn từng câu rồi mới bấm **Tạo giọng**. Di chuyển thời gian của câu mà không đổi lời không đưa câu đó vào danh sách này.

VieNeu dành cho tiếng Việt. Nếu câu còn ký tự không được hỗ trợ, chẳng hạn chữ Hán sót trong SRT nhập vào, hãy sửa phụ đề hoặc chọn model giọng khác phù hợp. Chỉ đổi nhãn ngôn ngữ không làm thay đổi nội dung câu.

- **Giọng dựng sẵn:** dùng cùng một giọng cho các câu đã chọn.
- **Nhận diện nhiều người nói:** phân nhóm người nói từ âm thanh nguồn và gán giọng đọc nhất quán. Không tự nhân bản giọng nguồn.
- **Mẫu giọng/nhân bản giọng:** dùng mẫu bạn lựa chọn và có quyền sử dụng; mẫu rõ lời, ít nhạc và một người nói thường dễ xử lý hơn.

Nhận diện người nói chạy trên CPU và được tích hợp trong ứng dụng. Nghe lại hội thoại và điều chỉnh giọng của từng nhóm theo nhân vật trong video. Với mẫu giọng, ưu tiên đoạn chỉ có một người nói rõ lời.

Checkpoint OmniVoice hiện tại **giới hạn phi thương mại**. Không mặc định dùng cho quảng cáo, video kiếm tiền hoặc khách hàng. Quyền của người có giọng trong mẫu cũng phải được bảo đảm.

## Xử lý hàng loạt

1. Tạo dự án **Hàng loạt** và thêm video.
2. Mở **Cài đặt hàng loạt**, chọn dịch, giọng, phụ đề, watermark rồi áp dụng.
3. Kiểm tra nhãn **Cài đặt riêng**. Xem lại những video đó trước khi thay bằng cài đặt chung.
4. Bấm **Xử lý/Xử lý lại**, chọn toàn bộ hoặc các video cần chạy. Muốn giữ kết quả đã thành công, chỉ chọn các video chưa xong hoặc bị lỗi.
5. Theo dõi từng thẻ và hàng trạng thái dưới cùng. Bấm **Chi tiết** để xem kết quả xuất; dùng nút xóa trên thẻ để bỏ video không cần khi đang rảnh.

Bật **Duyệt phụ đề trước khi tạo giọng** trong **Cài đặt hàng loạt** hoặc trong cài đặt riêng của một video. Video chờ duyệt không chặn các video khác. Mở thẻ cần duyệt rồi bấm **Duyệt phụ đề** để tiếp tục lồng tiếng. Đổi cài đặt chung hoặc chạy lại cả lô không ghi đè bản đang chờ duyệt. Trong từng video, dùng **Nguồn / Kết quả** để xem lại và **Xuất SRT** để lưu phụ đề gốc, bản dịch hoặc cả hai.

![Hàng đợi batch với kết quả từng video và nhãn cài đặt riêng](images/screenshots/batch-processing.png)

Bạn có thể đưa dự án khác được hỗ trợ vào hàng đợi khi một dự án đang xử lý. Vào hàng đợi không có nghĩa các bước nặng chạy đồng thời.

Trong Tự động và Hàng loạt, chọn **Chỉ xử lý phần thay đổi** để dùng lại kết quả còn khớp với nguồn và cài đặt. Ví dụ, nếu chỉ sửa watermark, app có thể giữ bản dịch và giọng đọc. Chọn **Chạy lại từ đầu** nếu muốn làm lại mọi bước.

## Âm thanh và nhạc nền

### Thư viện dùng chung

Mở **Thư viện** ở thanh bên, chọn **Thêm tệp** để thêm ảnh, video hoặc âm thanh từ máy. Tìm theo tên, lọc theo loại và chọn một mục để xem ảnh, phát video hoặc nghe nhạc. Video và âm thanh không tự phát khi bạn chọn mục.

Với ảnh và video, dùng nút phóng to/thu nhỏ hoặc cuộn chuột trong khung xem. Khi đã phóng to, kéo để xem vùng khác; bấm số phần trăm để trở về vừa khung. Nút toàn màn hình mở rộng khung xem mà không đổi vị trí phát. Bấm **Esc** để thoát.

Trong dự án, chọn **Thư viện** ở phần nhập nguồn, watermark ảnh/video hoặc nhạc nền. Bộ chọn chỉ hiện những tệp phù hợp. Mỗi dự án giữ bản sao của tài nguyên đã nhập; xóa một mục khỏi Thư viện không xóa tệp gốc hoặc bản đã nhập vào dự án.

Trong **Tự động** và **Cài đặt chung của Hàng loạt**, phần **Âm thanh → Thêm nhạc → Thư viện** cho phép chọn cả tệp âm thanh lẫn video. Với video, HaizFlow lấy riêng phần tiếng. Hủy thao tác hoặc chọn video không có tiếng sẽ không thay nhạc nền hiện tại. Trong Hàng loạt, nhạc mới chỉ được dùng sau khi bấm **Áp dụng**.

**Tách giọng** dùng Demucs theo chế độ CPU/GPU của ứng dụng. Cài gói tương ứng trước khi chạy.

Trong timeline, kiểm tra track âm thanh nguồn, giọng đọc và nhạc nền. Chỉnh âm lượng và tắt tiếng theo nhu cầu để tránh nghe đồng thời lời gốc và lời mới.

Nhập nhạc từ tệp hoặc liên kết được hỗ trợ. Bật **Lặp nhạc nền** nếu muốn nhạc phủ video, và **Tự giảm nhạc khi có lời** để lời dễ nghe hơn. Các lựa chọn này cũng có trong thiết lập Tự động.

## Tạm dừng, tiếp tục và chạy lại

**Tạm dừng** dừng công việc tại điểm có thể lưu. Những phần hoàn tất, còn hợp lệ được giữ để **Tiếp tục** không phải làm lại từ đầu.

**Tiếp tục** dùng thiết lập của lượt đang tạm dừng. Khi muốn đổi thiết lập, chọn **Chạy lại** để bắt đầu một lượt mới. Kiểm tra thông báo xác nhận trước khi thay kết quả hiện tại.

Tiến trình video hiển thị trên thanh trạng thái của ứng dụng. Tiến trình tải/cài gói hiển thị trong Gói tài nguyên, không dùng chung thanh trạng thái video.

## Xem trước và xuất

Các khung phát video trong Thủ công, Tự động, Hàng loạt, Thư viện và Duyệt phụ đề dùng chung thao tác tua 15 hoặc 30 giây, đổi tốc độ xem, thu phóng và mở toàn màn hình. Khi khung hẹp, mở **…** để tìm các nút phụ. Tốc độ xem và thu phóng không làm thay đổi video xuất.

### Thêm phụ đề và lớp ảnh

Nút **+** nằm trên thanh công cụ phía trên khung xem.

- **Phụ đề:** Đặt con trỏ vào một khoảng trống trên timeline, bấm **+ → Thêm phụ đề**, rồi nhập lời thoại. Kéo hai mép để chỉnh thời lượng. Trong phần nội dung phụ đề, menu **…** có lệnh tách/gộp; nếu chỉ cần giọng cho câu mới, chọn câu đó rồi dùng phạm vi **Câu này**.
- **Ảnh:** Bấm **+ → Thêm ảnh**, rồi chọn **Từ tệp** hoặc **Từ Thư viện**. Mỗi ảnh có một hàng riêng và không thay thế watermark. Kéo ảnh trên khung xem để đổi vị trí, kéo đoạn ảnh hoặc hai mép trên timeline để đổi thời điểm xuất hiện. Chọn đoạn ảnh để chỉnh kích thước, độ trong suốt và thứ tự trước/sau.
- **Video chèn:** Chọn video từ máy hoặc Thư viện trong menu **+**. Video hiện nhỏ ở góc và mặc định tắt tiếng. Kéo trực tiếp trên khung xem để đổi vị trí; kéo hai mép trên timeline để cắt. Panel bên phải có kích thước, độ trong suốt, thứ tự lớp và tùy chọn bật tiếng.
- **Âm thanh theo đoạn:** Chọn nhạc hoặc hiệu ứng từ máy hay Thư viện trong menu **+**. Kéo và cắt từng đoạn trên timeline, chỉnh riêng âm lượng, tăng dần và giảm dần ở panel bên phải. Các đoạn được trộn vào cả video lẫn WAV khi xuất.

Kéo tên lớp hoặc tay nắm chấm rồi thả vào bất kỳ chỗ nào trên hàng đích trong cùng nhóm. Vạch chèn cho biết lớp sẽ nằm ở đâu; nhấn **Esc** để hủy. Với hình và lớp che, hàng ở trên nằm trước khi xem và khi xuất. Thao tác không đổi thời điểm, thời lượng hay âm lượng, cũng không dịch chuyển hàng đã khóa.

Bấm **ảnh hoặc video chèn** trên khung xem để hiện khung biến đổi. Kéo thân để di chuyển, kéo một góc để đổi kích thước và giữ góc đối diện cố định, hoặc kéo tay nắm tròn phía trên để xoay. Giữ **Alt** khi bắt đầu kéo góc nếu muốn đổi kích thước quanh tâm. Mục **Biến đổi** bên phải vẫn dùng được khi cần nhập số chính xác hoặc chỉnh độ trong suốt.

Để tạo chuyển động cho ảnh, video chèn hoặc chữ, tua tới mốc đầu rồi bấm nút hình thoi **Đặt điểm chuyển động**. Khi chỉnh lớp ở mốc khác, app tự thêm điểm và tạo chuyển động giữa các điểm. Bấm hình thoi để tua tới điểm, hoặc kéo sang trái/phải để đổi thời điểm mà không làm dịch clip hay đổi thông số tại điểm. Nhấn **Esc** để hủy khi đang kéo. Để xóa, nhấp phải vào điểm, nhấn **Delete** khi điểm đang được chọn bằng bàn phím, hoặc bấm nút hình thoi có dấu trừ trên thanh công cụ. Có thể **Hoàn tác** sau khi di chuyển hoặc xóa điểm.

### Chữ trên video

Trong **Thủ công**, bấm **+ → Thêm chữ**. Ở **Mẫu mở đầu**, chọn kiểu như **Thẻ chương**, **Điện ảnh** hoặc **Vé phim**. Sửa nội dung (ví dụ **Phần 2**), xem thử rồi bấm **Thêm vào timeline**. Các nhãn đơn giản vẫn nằm trong **Mẫu cơ bản**. Nếu đã đánh dấu bằng **I** và **O**, chữ hiện trong vùng đó; nếu chưa, chữ hiện tối đa 3 giây từ đầu phát. Bấm đoạn trên hàng **Chữ** để chỉnh lại. Chữ xuất cùng hình, độc lập với phụ đề và watermark.

### Một video nguồn mỗi dự án

Trong **Thủ công**, vào **Nguồn** để nhập hoặc thay video. Dự án từng ghép nhiều clip vẫn mở được bằng video đã ghép sẵn. HaizFlow không xóa tư liệu gốc hay dữ liệu dự án.

Mở **… → Chất lượng xem trước…** nếu cần phát nhẹ hơn. Nhận dạng và xuất vẫn dùng video nguồn đầy đủ chất lượng.

Timeline hiển thị video nguồn, phụ đề, giọng đọc và các lớp bổ sung. Bấm **Che phụ đề** để đến hàng tương ứng. Dùng **Vào / Ra** hoặc phím **I / O** để đánh dấu vùng. Bấm nút phát lặp hoặc mở menu **…** cạnh đó để xóa dấu, xuất vùng hay bỏ vùng khi xuất. Bấm thời gian bên phải để đi tới mốc cụ thể, hoặc bấm phần trăm zoom để thu vừa timeline.

Nếu thiếu tệp ảnh, video chèn hoặc âm thanh, nhấp phải vào đoạn đó trên timeline rồi chọn **Tìm lại tệp…**.

- **Mốc ghi chú:** Nhấn **M** hoặc bấm biểu tượng cờ để đặt tên cho mốc. Bấm cờ để tua tới đó, nhấp phải để sửa/xóa. Cờ không phải điểm chuyển động và không hiện trong video xuất.
- **Tách tiếng video nguồn:** Với dự án một nguồn, nhấp phải video trên timeline → **Tách âm thanh**. Hàng mới giữ tiếng đang dùng ở đoạn đó và chỉnh được độc lập; đoạn hình không phát lại tiếng nhúng. Dữ liệu nhận dạng, phụ đề và giọng lồng không đổi. Lệnh không dùng được nếu hàng Âm thanh nguồn bị khóa, có fade hoặc không phủ hết đoạn chọn.
- **Âm thanh thêm:** Trong **Thủ công → Âm thanh**, bấm **+** để thêm từ tệp, Thư viện hoặc liên kết tại đầu phát. Nếu chọn video từ tệp hoặc Thư viện, app chỉ chèn phần tiếng. Rê chuột lên loa đầu hàng để mở thanh âm lượng nếu có; bấm loa để tắt tiếng hàng. Muốn chỉnh riêng một đoạn, nhấp phải đoạn đó. Loa trên thanh công cụ timeline chỉ tắt tiếng xem trước.
- **Che phụ đề** gom vùng nhận diện tự động và các vùng bạn thêm. Chọn **Giữ nguyên** cho vùng tự động nếu không muốn che hình. Để thêm vùng, chọn **+ → Thêm vùng phụ đề → Làm mờ** hoặc **Vá nền**; kéo mép trên timeline để chỉnh thời gian áp dụng. Với **Làm mờ**, kéo thanh **Độ mờ**; 100% là mức cũ. Thanh kéo đưa khung xem tới hiệu ứng ở **Kết quả** và tự lưu khi thả. Hiệu ứng xem trực tiếp cập nhật trong lúc kéo; nếu cần dựng lại preview, app cập nhật sau khi thả. Với **Vá nền**, đặt khung rồi bấm **Áp dụng**.
- **Điểm âm lượng và điểm vùng che:** Chọn đoạn âm thanh chèn, bấm hình thoi, tua sang mốc khác trong đoạn rồi chỉnh âm lượng ở bảng **Âm thanh** hoặc thanh chỉnh nhanh của đoạn. Với lớp che thêm, đặt điểm đầu rồi tua sang mốc khác và kéo hoặc đổi kích thước khung. Làm mờ lưu điểm khi thả; với Vá nền, bấm **Áp dụng** để lưu điểm tại mốc đang chỉnh. Bấm **So sánh trước / sau** để xem Nguồn và Kết quả tại cùng mốc. Kéo hình thoi để đổi mốc hoặc nhấp phải để xóa.

Nếu chỉ cần âm thanh, chọn **Bản phối âm thanh · WAV** trong cửa sổ Xuất của dự án Thủ công. Tệp dùng phạm vi xuất, âm lượng và tốc độ đã chọn, không cần dựng video.

Chọn **Bỏ vùng khi xuất** để bỏ phần đó khỏi track **Kết quả**. Khi xuất, app ưu tiên nối các đoạn còn giữ thành một video. Chọn **Toàn bộ video** nếu muốn xuất cả phần đã đánh dấu bỏ. Thao tác này không sửa tệp gốc hay đổi thời điểm của phụ đề và giọng đọc trên timeline; có thể **Hoàn tác**.

Dùng **Kết quả**, **Nguồn** hoặc **So sánh** ở trên khung xem để đổi chế độ. **Tốc độ xem** bên dưới không thay đổi **Tốc độ đầu ra** trên thanh dự án. Dùng menu **Tệp phụ đề** ở panel trái để nhập, xuất hoặc xóa SRT.

Dùng nút kính lúp hoặc con lăn chuột để phóng to/thu nhỏ. Khi phóng to, kéo chuột trái trên nền để dịch chuyển hình; kéo trên khung OCR, phụ đề hoặc watermark để chỉnh đối tượng. Mỗi dự án nhớ bước chỉnh gần nhất khi mở lại.

Nghe và xem ít nhất vài đoạn: câu đầu, lúc chuyển người nói, chỗ có nhạc và cuối video. Kiểm tra font, vùng phụ đề, watermark và âm lượng.

Chọn **Xuất**, chọn chất lượng và nơi lưu. Nếu tệp đã có, ứng dụng yêu cầu xác nhận ghi đè. Lưu bản xuất ngoài các thư mục dữ liệu dự án do HaizFlow quản lý để giữ bản sao độc lập. Xuất không tự chạy thêm các công cụ AI bạn chưa chọn.

## Đăng mạng xã hội

Thêm và kiểm tra Zernio key trong **Cài đặt → API Key**, rồi chọn **Sử dụng** ở key muốn dùng. Kiểm tra thành công không bảo đảm lượt đăng sau luôn đáp ứng mọi giới hạn của nền tảng.

Tạo dự án đăng bài, chọn tài khoản và nội dung, rồi thêm video cục bộ hoặc dùng **Thêm video → Từ dự án** để chọn video đã xuất hoặc cả dự án Hàng loạt. Trong hàng đợi, bấm **Chọn**, đánh dấu các bài muốn đăng rồi bấm **Đăng mục đã chọn…**. Kiểm tra nơi đăng và danh sách bài trong hộp xác nhận trước khi đăng. Sau khi đăng, dùng **Mở bài đăng** để xem trên nền tảng.

Nền tảng và dịch vụ Zernio có hạn mức, chi phí và quy định riêng. Hãy bảo đảm quyền sử dụng nội dung trước khi đăng.

## Kết nối AI agent

Mở **Cài đặt → MCP** để kết nối agent tương thích và giữ HaizFlow mở. Xem lại quyền trước khi yêu cầu xử lý, xóa hoặc đăng bài. Xem [hướng dẫn MCP có ảnh](mcp.vi.md).

## Thông báo lỗi và log kỹ thuật

Thông báo lỗi tóm tắt nguyên nhân. **Chi tiết** mở log kỹ thuật; **Xác nhận** hoặc nút đóng sẽ bỏ thông báo. Bạn cũng có thể mở log từ menu dự án. Không gửi key, cookie hoặc media riêng tư khi báo lỗi.

## Tài liệu liên quan

Xem [hướng dẫn cài đặt](install.vi.md) để chọn gói, API key, vị trí lưu dữ liệu và cập nhật. Trang [Trợ giúp](support.vi.md) hướng dẫn quản lý tài nguyên và liên hệ hỗ trợ. Không gửi API key hoặc dữ liệu riêng tư khi liên hệ.
