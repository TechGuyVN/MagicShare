# MagicMouse

Dùng chung một con chuột cho máy Windows và MacBook qua mạng LAN. Đẩy chuột chạm cạnh trái/phải của màn hình này thì con trỏ nhảy sang màn hình kia; đẩy ngược lại thì quay về. Chuột (hoặc trackpad) của máy nào cũng điều khiển được máy còn lại.

Chuyển tiếp: di chuyển, nút trái/phải/giữa/nút phụ, cuộn.

**Bàn phím dùng chung:** phím gõ ở máy nào cũng ăn ở máy đang có chuột.

- Đẩy chuột sang màn hình kia thì cả hai bàn phím đều gõ vào máy kia; đẩy về thì cả hai gõ vào máy này.
- Nếu bạn dùng chuột/trackpad của chính máy đang không active (di chuyển rõ ràng, nhấp hoặc cuộn), máy đó thành máy active. Rung nhẹ hay chạm nhầm trackpad không tính.
- Ngay sau khi kết nối, trước khi dùng chuột, mỗi bàn phím gõ ở máy của nó.
- Phím được ánh xạ theo vị trí vật lý, nên layout và bộ gõ tiếng Việt của **máy nhận** quyết định ký tự gõ ra.
- Mặc định `Ctrl` của Windows tương ứng `Command` của Mac (và phím Windows tương ứng `Control`), để Ctrl+C/V/Z dùng như nhau trên cả hai máy. Tắt bằng `--no-ctrl-cmd` hoặc `"ctrl_is_cmd": false` **trên máy Mac**.
- Tắt chia sẻ bàn phím bằng `--no-keyboard` hoặc `"keyboard": false`.

**Clipboard dùng chung:** copy chữ ở máy này thì paste được ở máy kia và ngược lại (trong vòng dưới 1 giây). Chỉ đồng bộ chữ, tối đa 1 triệu ký tự; hình ảnh và file không được đồng bộ. Nội dung được mã hoá bằng khoá sinh từ mật khẩu chung. Mục mà trình quản lý mật khẩu đánh dấu là nhạy cảm sẽ không được gửi. Tắt bằng `--no-clipboard` hoặc `"clipboard": false`.

## Cài đặt

Cần Python 3.8 trở lên trên cả hai máy.

- **Windows**: không cần cài thêm thư viện.
- **macOS**: `pip3 install -r requirements.txt`, sau đó cấp quyền cho Terminal (hoặc app bạn dùng để chạy lệnh) tại *System Settings > Privacy & Security > Accessibility* và *Input Monitoring*.

## Chạy

Một máy làm server (chờ kết nối), máy kia làm client. Máy nào làm server cũng được.

Ví dụ: Windows nằm bên trái, MacBook nằm bên phải, IP của Windows là `192.168.1.10`:

```
# Trên Windows
python magicmouse.py server --side right --password bimat

# Trên MacBook
python3 magicmouse.py client 192.168.1.10 --side left --password bimat
```

`--side` là vị trí của **máy kia** so với máy này. Hai máy phải đặt ngược nhau (một bên `left`, một bên `right`) và dùng cùng mật khẩu. Nhấn `Ctrl+C` để thoát.

Windows cần cho phép Python nhận kết nối ở cổng 24900 khi tường lửa hỏi.

## Cấu hình

Thay vì gõ tham số, chép `config.example.json` thành `config.json` rồi chạy `python magicmouse.py`. Tham số dòng lệnh ghi đè lên file.

| Khoá | Ý nghĩa | Mặc định |
|---|---|---|
| `mode` | `server` hoặc `client` | bắt buộc |
| `host` | client: IP của server. server: IP để lắng nghe | server: mọi IP |
| `port` | cổng TCP | `24900` |
| `side` | máy kia nằm bên `left` hay `right` | bắt buộc |
| `password` | mật khẩu chung | rỗng (không an toàn) |
| `keyboard` | chia sẻ bàn phím (phím ăn ở máy đang có chuột) | `true` |
| `ctrl_is_cmd` | chỉ có tác dụng trên Mac: Ctrl của Windows = Command của Mac | `true` |
| `clipboard` | đồng bộ clipboard chữ giữa hai máy | `true` |
| `speed` | hệ số tốc độ con trỏ khi máy này bị điều khiển; `"auto"` = theo tỉ lệ chiều cao hai màn hình | `1.0` |

## Cách xử lý độ phân giải

Toạ độ tuyệt đối không được gửi qua mạng, nên hai màn hình khác độ phân giải không ảnh hưởng nhau:

1. Khi bắt tay, hai máy báo cho nhau kích thước màn hình của mình.
2. Khi qua cạnh, máy gửi **tỉ lệ chiều dọc** (0 = trên cùng, 1 = dưới cùng). Máy nhận nhân tỉ lệ đó với chiều cao màn hình của chính nó. Ví dụ chạm cạnh ở giữa màn hình 1080 thì xuất hiện ở giữa màn hình 900.
3. Sau đó chỉ gửi **độ dịch chuyển** (dx, dy). Máy nhận cộng vào vị trí con trỏ, tính bằng đơn vị của chính nó và chặn trong biên màn hình của nó.

Windows dùng pixel thật (app tự bật DPI-aware nên tỉ lệ hiển thị 125%/150% không làm lệch). macOS dùng point, nên màn hình Retina vẫn đúng.

## Giới hạn

- Kết nối có xác thực mật khẩu; nội dung clipboard được mã hoá, còn chuyển động chuột thì **không**. Độ an toàn của clipboard phụ thuộc vào mật khẩu, nên hãy đặt mật khẩu dài, khó đoán và chỉ dùng trong mạng LAN tin cậy.
- Bàn phím: `Ctrl+Alt+Del` và `Win+L` luôn do Windows xử lý tại chỗ. Phím media, phím `Fn`, NumLock, PrintScreen chưa được chuyển tiếp. Trên Mac, khi đang ở ô nhập mật khẩu (Secure Input) hệ thống không cho app đọc bàn phím.
- Windows: khi cửa sổ đang chạy quyền Administrator ở phía trước, app không nhận/bơm được chuột trừ khi MagicMouse cũng chạy quyền Administrator.
- Nhiều màn hình trên một máy: cạnh chuyển là cạnh ngoài cùng của toàn bộ vùng hiển thị.
- Nếu mất kết nối khi đang điều khiển máy kia, chuột tự trả về máy này sau tối đa 5 giây.

## Kiểm thử

```
python -m unittest discover -s tests
```
