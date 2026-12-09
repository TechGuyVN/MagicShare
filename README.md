# MagicShare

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

## Chạy bằng giao diện (khuyên dùng)

Nhấp đôi file khởi động trên mỗi máy:

- **Windows:** `start-windows.bat`
- **macOS:** `start-mac.command` (lần đầu tự cài thư viện, cần mạng). Nếu file không chạy được, mở Terminal trong thư mục này và gõ `chmod +x start-mac.command`. Sau đó cấp quyền cho Terminal tại *System Settings > Privacy & Security > Accessibility* và *Input Monitoring*.

Trong cửa sổ MagicShare, nhập cùng một **Shared password** trên cả hai máy rồi bấm **Start**. Không cần chọn vai trò:

- **Vai trò tự động (mặc định):** máy mở trước làm server, máy mở sau tự tìm thấy nó trong mạng LAN và làm client. Nếu hai máy mở cùng lúc và cùng thành server, sau vài giây một máy tự nhường.
- **Nhiều cặp máy trong cùng mạng LAN:** mỗi cặp đặt một mật khẩu riêng. Máy chỉ dò thấy và chỉ trả lời máy dùng cùng mật khẩu, nên các cặp không nhận nhầm nhau. Máy đã ghép cặp thì ngừng trả lời dò tìm và từ chối máy thứ ba, kể cả khi máy đó dùng cùng mật khẩu. Cả hai máy phải chạy bản mới thì mới dò thấy nhau.
- **Other machine IP:** không bắt buộc. Chỉ cần nhập (trên một trong hai máy) nếu mạng chặn dò tìm tự động và hai máy không tìm thấy nhau. IP của mỗi máy hiện ở dòng đầu cửa sổ.
- **Other machine is on the:** mặc định Mac nằm bên phải Windows. Nếu thực tế ngược lại, đổi trên cả hai máy; nếu hai máy lỡ đặt cùng một bên, máy client tự lấy bên ngược lại.

**Ngôn ngữ:** mặc định tiếng Anh. Bấm nút **Language** ở góc trên bên phải cửa sổ để chọn ngôn ngữ khác (English, Tiếng Việt, 中文, 日本語, 한국어, Español, Français, Deutsch, Português, Русский, ไทย, Bahasa Indonesia); đổi xong áp dụng ngay và được lưu lại. Mỗi ngôn ngữ là một file trong `mm/locales/`; thêm ngôn ngữ mới theo hướng dẫn ở đầu `mm/i18n.py`.

Chấm tròn cạnh nút cho biết trạng thái: xám = đã dừng, vàng = đang chạy nhưng chưa kết nối, xanh = đã kết nối, đỏ = dừng do lỗi. Bật/tắt tính năng khi đang chạy sẽ tự khởi động lại kết nối để áp dụng. Thiết lập được lưu vào `config.json`; tick **Start automatically when the app opens** để lần sau mở lên là chạy luôn.

## Chạy bằng dòng lệnh

Cần Python 3.8 trở lên. Windows không cần thư viện ngoài; macOS cần `pip3 install -r requirements.txt`.

```
# Cả hai máy, vai trò tự động (máy chạy trước làm server)
python magicmouse.py --password bimat

# Hoặc ép vai trò và chỉ rõ IP, vị trí
python magicmouse.py server --side right --password bimat
python3 magicmouse.py client 192.168.1.10 --side left --password bimat
```

`--side` là vị trí của **máy kia** so với máy này. Nhấn `Ctrl+C` để thoát. Windows cần cho phép Python nhận kết nối ở cổng 24900 khi tường lửa hỏi.

## Đóng gói thành app (không cần cài Python trên máy dùng)

Phải build trên đúng hệ điều hành đích:

- **Windows:** nhấp đôi `build-windows.bat` → ra `dist\MagicShare.exe` (một file duy nhất, khoảng 10 MB).
- **macOS:** nhấp đôi `build-mac.command` → ra `dist/MagicShare.app`. Kéo app vào thư mục Applications nếu muốn.

Máy build cần Python 3 (kèm tkinter) và mạng để tải PyInstaller; máy dùng app thì không cần gì. Hoặc build bằng tay: `python -m pip install pyinstaller` rồi `python build.py`.

Ghi chú cho bản đóng gói:

- Thiết lập và log nằm ở `%APPDATA%\MagicShare` (Windows) hoặc `~/Library/Application Support/MagicShare` (macOS).
- macOS: lần đầu chạy, app tự hiện hộp thoại xin quyền và mở System Settings; bật **MagicShare** (không phải Terminal) tại *Privacy & Security > Accessibility* và *Input Monitoring*. `build-mac.command` tự tạo một chứng chỉ ký code cục bộ (`mac-signing-cert.sh`, lưu trong login keychain) và ký app bằng nó, nên quyền đã cấp được giữ qua các lần build. Sau khi bật quyền, app tự khởi động lại phần lõi để áp dụng, không cần bấm lại. App không có chữ ký của Apple, nên mỗi máy dùng chứng chỉ riêng và bản build từ máy khác vẫn cần cấp quyền lại; nếu chép app sang máy Mac khác, lần mở đầu phải nhấp chuột phải > **Open**.
- Windows: một số phần mềm diệt virus có thể cảnh báo nhầm file `.exe` tự đóng gói vì nó cài hook chuột/bàn phím.

## Cấu hình

Giao diện tự lưu thiết lập vào `config.json`. Khi chạy bằng dòng lệnh, có thể chép `config.example.json` thành `config.json` thay vì gõ tham số; tham số dòng lệnh ghi đè lên file.

| Khoá | Ý nghĩa | Mặc định |
|---|---|---|
| `mode` | `auto`, `server` hoặc `client` | `auto` |
| `host` | IP của máy kia (không bắt buộc). Riêng `server`: IP để lắng nghe | tự dò tìm |
| `port` | cổng TCP | `24900` |
| `side` | máy kia nằm bên `left` hay `right` | Windows: `right`, Mac: `left` |
| `password` | mật khẩu chung | rỗng (không an toàn) |
| `keyboard` | chia sẻ bàn phím (phím ăn ở máy đang có chuột) | `true` |
| `ctrl_is_cmd` | chỉ có tác dụng trên Mac: Ctrl của Windows = Command của Mac | `true` |
| `clipboard` | đồng bộ clipboard chữ giữa hai máy | `true` |
| `speed` | hệ số tốc độ con trỏ khi máy này bị điều khiển; `"auto"` = theo tỉ lệ chiều cao hai màn hình | `1.0` |
| `lang` | ngôn ngữ của giao diện và log: `en`, `vi`, `zh`, `ja`, `ko`, `es`, `fr`, `de`, `pt`, `ru`, `th`, `id`. Dòng lệnh: `--lang vi` | `en` |

## Cách xử lý độ phân giải

Toạ độ tuyệt đối không được gửi qua mạng, nên hai màn hình khác độ phân giải không ảnh hưởng nhau:

1. Khi bắt tay, hai máy báo cho nhau kích thước màn hình của mình.
2. Khi qua cạnh, máy gửi **tỉ lệ chiều dọc** (0 = trên cùng, 1 = dưới cùng). Máy nhận nhân tỉ lệ đó với chiều cao màn hình của chính nó. Ví dụ chạm cạnh ở giữa màn hình 1080 thì xuất hiện ở giữa màn hình 900.
3. Sau đó chỉ gửi **độ dịch chuyển** (dx, dy). Máy nhận cộng vào vị trí con trỏ, tính bằng đơn vị của chính nó và chặn trong biên màn hình của nó.

Windows dùng pixel thật (app tự bật DPI-aware nên tỉ lệ hiển thị 125%/150% không làm lệch). macOS dùng point, nên màn hình Retina vẫn đúng.

## Giới hạn

- Kết nối có xác thực mật khẩu; nội dung clipboard được mã hoá, còn chuyển động chuột thì **không**. Độ an toàn của clipboard phụ thuộc vào mật khẩu, nên hãy đặt mật khẩu dài, khó đoán và chỉ dùng trong mạng LAN tin cậy.
- Bàn phím: `Ctrl+Alt+Del` và `Win+L` luôn do Windows xử lý tại chỗ. Phím media, phím `Fn`, NumLock, PrintScreen chưa được chuyển tiếp. Trên Mac, khi đang ở ô nhập mật khẩu (Secure Input) hệ thống không cho app đọc bàn phím.
- Windows: khi cửa sổ đang chạy quyền Administrator ở phía trước, app không nhận/bơm được chuột trừ khi MagicShare cũng chạy quyền Administrator.
- Nhiều màn hình trên một máy: cạnh chuyển là cạnh ngoài cùng của toàn bộ vùng hiển thị.
- Nếu mất kết nối khi đang điều khiển máy kia, chuột tự trả về máy này sau tối đa 5 giây.

## Kiểm thử

```
python -m unittest discover -s tests
```
