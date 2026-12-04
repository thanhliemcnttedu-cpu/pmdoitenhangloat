## Có gì mới ở 1.4.2

Nâng cấp trang **Chỉnh màu ảnh**, kèm toàn bộ phần sửa lỗi của 1.4.1.

**Mở ảnh**
- Nút «Chọn một hoặc nhiều ảnh…» để mở thẳng ảnh cần chỉnh, không bắt buộc chọn cả thư mục.
- Kéo ảnh hoặc thư mục thả vào trang.

**Xuất một ảnh**
- Nút «Xuất ảnh đang xem»: lưu chỉnh sửa và xuất đúng ảnh đó, kể cả khi đang mở thư mục nhiều ảnh.

**Tinh chỉnh bằng tay**
- Thanh trượt «Sáng vùng sáng».
- Chỉnh riêng từng màu: đỏ, vàng, xanh lá, xanh dương (độ đậm, độ sáng) và trắng (lạnh – ấm, độ sáng).
  Các mục này cũng có ở trang Cắt ảnh.

## Sửa lỗi từ 1.4.1

**Đổi tên và hoàn tác**
- Đổi tên tại chỗ không còn để file kẹt ở dạng file tạm ẩn khi bị hủy, khi có file bị bỏ chọn hoặc đang được mở.
- Đổi tên ngay trong thư mục đích khi đang chọn «Sao chép»: phần mềm cảnh báo rõ là sẽ đổi tên trực tiếp.
- Nút «Đổi tên» bị khóa cho tới khi bảng xem trước cập nhật xong, tránh chạy theo kế hoạch cũ.
- Hoàn tác được các lần đổi hoa/thường, dịch số, hoán đổi tên; lần hoàn tác bị vướng có thể làm lại.
- Hoàn tác chỉ xóa bản sao khi nội dung còn giống hệt file gốc.
- Không ghi được nhật ký thì dừng trước khi đổi file.

**Xử lý ảnh**
- Không cho xuất đè lên ảnh gốc đang chọn; hỏi lại trước khi ghi đè file đã có; chặn hậu tố chứa ký tự cấm.
- Cắt ảnh: ảnh không có vùng riêng được cắt giữa, đúng như bản xem trước (không còn lấy vùng của ảnh đang chọn).
- Báo lỗi khi file logo không còn đọc được.
- Một ảnh lỗi không còn làm treo cả loạt.
- Ảnh WebP xuất ở chất lượng cao nhất; chỉnh màu giữ nguyên hồ sơ màu của ảnh.

**Khác**
- Đóng cửa sổ khi đang xử lý: hỏi lại và dừng an toàn, không còn bị sập.
- Trang chủ cuộn được trên màn hình thấp, các thẻ không còn chồng lên nhau.
- File cấu hình hỏng được giữ bản `.bak`; đọc được file có BOM.
- Trình cài đặt chỉ dọn thư mục `_internal` khi đó là bản cài của chính phần mềm.

## Giới hạn đã biết
- Ảnh xuất ra không giữ thông tin EXIF (ngày chụp, máy ảnh).
- Trang «Đóng dấu ảnh» chưa có phần chỉnh sáng kèm theo.

## Cài đặt
Tải file `Setup-DoiTenVaCatAnh-1.4.2.exe` bên dưới và chạy. Cài đè lên bản cũ được, thiết lập và nhật ký được giữ lại.

SHA-256: `f4552c085c066219d7d90a8806c42fcb7c3c53609ae19d8fdaac6fce08dcb39f`
