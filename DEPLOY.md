# Deploy thử lên Render

Render chạy Flask bằng Gunicorn và có thể tự deploy mỗi khi bạn đẩy commit mới lên GitHub.

## Đưa mã nguồn lên GitHub

Tạo repository mới trên GitHub, rồi trong PowerShell tại thư mục dự án chạy:

```powershell
git init
git add app.py requirements.txt templates static render.yaml .gitignore DEPLOY.md
git commit -m "Prepare Flask app for deployment"
git branch -M main
git remote add origin https://github.com/<ten-tai-khoan>/<ten-repository>.git
git push -u origin main
```

Không thêm `users.db`, `instance/secret_key`, `.venv`, tệp cookie/token thử nghiệm hoặc log vào repository. `.gitignore` đã loại các tệp đó.

## Tạo dịch vụ

1. Đăng nhập Render bằng GitHub và chọn **New > Blueprint**.
2. Chọn repository vừa tạo có `render.yaml`.
3. Tạo Web Service và chờ deploy hoàn tất.
4. Mở URL `onrender.com` của dịch vụ trên điện thoại hoặc máy tính.

`render.yaml` đặt lệnh chạy Gunicorn, sinh `SECRET_KEY` riêng và bật cờ cookie an toàn cho HTTPS.

## Lưu dữ liệu SQLite

Render mặc định dùng hệ thống tệp tạm thời; `users.db` có thể bị mất sau khi dịch vụ khởi động lại hoặc deploy lại. Để giữ dữ liệu, gắn Persistent Disk tại `/var/data` trong cài đặt dịch vụ và đặt biến môi trường `DATABASE_PATH` thành `/var/data/users.db`. Persistent Disk hiện chỉ dùng được trên dịch vụ trả phí của Render. Không đưa cơ sở dữ liệu thật lên GitHub.

## Xem thử trực tiếp bằng GitHub Codespaces

Repository có `.devcontainer/devcontainer.json` để cài dependencies và chuyển tiếp cổng 5000.

1. Tạo Codespace cho repository.
2. Mở Terminal trong Codespace và chạy `python app.py`.
3. Mở tab **Ports**, tìm cổng 5000 và mở URL được cấp.
4. Để mở URL trên điện thoại mà không cần đăng nhập GitHub, đổi port visibility sang **Public** rồi gửi URL đó cho điện thoại.

Codespace chỉ phục vụ khi đang chạy; đây là bản preview để thử trên điện thoại, không phải dịch vụ luôn bật. Port Public cho phép người có URL truy cập ứng dụng trong lúc Codespace hoạt động.
