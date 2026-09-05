# SỔ TAY VẬN HÀNH SẢN XUẤT & KHÔI PHỤC THẢM HỌA (PRODUCTION OPS RUNBOOK & DR)

- **Hệ thống:** VietLaw EdTech Enterprise (`v1.0.0`)
- **Workspace:** `d:\Development\DUT\ventures\VietLaw_EdTech_Enterprise`
- **Phạm vi:** Triển khai Container Sản xuất, Bảo mật Trước giờ G, Giám sát OpenTelemetry, Xử lý Sự cố & Sao lưu/Phục hồi PostgreSQL `pgvector`.

---

## 1. KIẾN TRÚC TRIỂN KHAI SẢN XUẤT

```mermaid
flowchart LR
    Client["Trình duyệt / Client"] -->|"HTTPS + X-Request-ID"| Nginx["Frontend Nginx 1.27 (:8080 -> :5173)\nStatic Gzip + Security Headers\nSSE Proxy (gzip off, buffering off)"]
    Nginx -->|"/api/* (X-Real-IP, X-Forwarded-For, X-Request-ID)"| API["FastAPI Uvicorn Workers (:8010)\nOpenTelemetry + JSON Logs + Lua Rate Limit"]
    API -->|"asyncpg pool"| PG["PostgreSQL 16/18 (pgvector HNSW + tsvector GIN)"]
    API -->|"Allowlist + Lua Token Bucket"| Redis["Redis 7 (AOF + requirepass)"]
    API -->|"Shared httpx Pool + Think FSM"| LLM["Pluggable LLM Gateway (Gemini/OpenAI/vLLM) or Deterministic Fallback"]
    API -.->|"OTLP/HTTP (OTEL_ENABLED=true)"| OTel["OTel Collector / Observability Backend"]
```

Thành phần cấu hình chính:
- Orchestration: [docker-compose.yml](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/docker-compose.yml)
- Backend Image & Entrypoint: [Dockerfile](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/Dockerfile) và [backend_entrypoint.sh](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/infra/docker/backend_entrypoint.sh)
- Frontend Nginx Reverse Proxy: [Dockerfile](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/frontend/Dockerfile) và [nginx.conf](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/frontend/nginx.conf)
- Biến môi trường mẫu: [.env.example](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/.env.example)

---

## 2. DANH MỤC KIỂM TRA BẢO MẬT TRƯỚC GIỜ G (PRE-FLIGHT GO-LIVE CHECKLIST)

Mọi triển khai sản xuất bắt buộc xác nhận 100% các mục sau trước khi mở lưu lượng người dùng:

1. **Xoay khóa bí mật (Zero Fallback Secrets):**
   - `POSTGRES_PASSWORD`: tối thiểu `24` ký tự ngẫu nhiên mật mã (`openssl rand -base64 24`). Docker Compose từ chối khởi chạy nếu thiếu biến này.
   - `REDIS_PASSWORD`: tối thiểu `24` ký tự ngẫu nhiên mật mã, không trùng `POSTGRES_PASSWORD`.
   - `JWT_SECRET_KEY`: tối thiểu `32` ký tự ngẫu nhiên mật mã (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). Khi xoay `JWT_SECRET_KEY`, mọi access/refresh token cũ tự động mất hiệu lực.
   - Không tái sử dụng `SEED_DEFAULT_PASSWORD` của môi trường phát triển trên hệ thống thật; đổi mật khẩu hoặc tạo mới tài khoản `ADMIN` riêng.
2. **Mạng, Proxy & CORS:**
   - `APP_ENV=production` và `LOG_FORMAT=json` (log JSON 1 dòng kèm `request_id`, `trace_id`, `span_id`).
   - `CORS_ALLOWED_ORIGINS`: chỉ liệt kê chính xác domain sản xuất (ví dụ `https://vietlaw.example.edu.vn`), cấm dùng `*`.
   - `TRUSTED_PROXY_IPS`: chỉ điền IP hoặc dải CIDR của Nginx/Load Balancer nội bộ đáng tin cậy (khớp với `--forwarded-allow-ips` trong `backend_entrypoint.sh`) để chống giả mạo header `X-Forwarded-For` vượt rate limit.
3. **Cổng LLM & Tải tệp:**
   - `LLM_PROVIDER` và `LLM_API_KEY` (hoặc giữ `auto` + để trống khóa nếu vận hành ở chế độ tất định ngoại tuyến).
   - `MAX_UPLOAD_MEGABYTES=10` đồng bộ với `client_max_body_size 12m;` trong [nginx.conf](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/frontend/nginx.conf).
4. **Giám sát (Observability):**
   - Bật `OTEL_ENABLED=true`, `OTEL_SERVICE_NAME=vietlaw-edtech-api`, `OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318/v1/traces` (hệ thống cũng tự chuẩn hóa đường dẫn `/v1/traces` nếu chỉ khai báo `http://otel-collector:4318`) khi có Collector nội bộ; giữ `OTEL_ENABLED=false` khi không có Collector để tránh lỗi kết nối xuất span vô ích.

---

## 3. QUY TRÌNH VẬN HÀNH CHUẨN (STANDARD OPERATING PROCEDURES)

### 3.1. Triển khai Bản mới (Low-Downtime Deployment)
1. Kiểm tra file `.env` sản xuất đầy đủ biến bắt buộc và kiểm tra cú pháp Compose:
   ```sh
   docker compose config --quiet
   ```
2. Sao lưu cơ sở dữ liệu trước khi nâng cấp:
   ```sh
   sh infra/ops/backup_postgres.sh
   ```
3. Build image mới và khởi chạy tuần tự (entrypoint mặc định chạy `alembic upgrade head` khi `RUN_MIGRATIONS_ON_START=true`):
   ```sh
   docker compose build --pull
   docker compose up -d --remove-orphans
   ```
4. Xác nhận trạng thái sẵn sàng qua endpoint:
   - `GET /api/v1/health/live` -> `{"status": "alive", "version": "1.0.0"}`
   - `GET /api/v1/health/ready` -> `HTTP 200`, `postgres: true`, `pgvector: true`, `redis: true`, `seeded_documents >= 17`.
   - Nếu chạy container mới với CSDL trống hoàn toàn, bật `SEED_CORPUS_ON_EMPTY=true` ở lần khởi chạy đầu tiên (tự động bỏ qua khi `legal_documents > 0`).

### 3.2. Migration Alembic & Rollback An toàn
- Kiểm tra phiên bản schema hiện hành:
  ```sh
  cd backend && alembic current
  ```
- Nâng cấp lên đầu nhánh:
  ```sh
  cd backend && alembic upgrade head
  ```
- Quay lui 1 phiên bản nếu phát hiện sự cố schema sau khi đã sao lưu:
  ```sh
  cd backend && alembic downgrade -1
  ```
- Lưu ý: Với rollback mất cột/bảng, ưu tiên khôi phục bản `.dump` trước migration vào DB sạch theo Quy trình DR Mục 5 thay vì downgrade trực tiếp trên dữ liệu đang ghi.

### 3.3. Nạp Văn bản Luật mới & Đánh dấu Hết hiệu lực (`SUPERSEDED`)
- Truy cập giao diện `/admin` (vai trò `LECTURER` hoặc `ADMIN`) hoặc gọi API trực tiếp:
  - **Nạp văn bản mới:** `POST /api/v1/admin/corpus/documents` (tự động bóc tách `Điều -> Khoản -> Điểm`, sinh `tsvector`, nhúng vector và vô hiệu hóa cache `CorpusCitationIndex`).
  - **Đánh dấu văn bản hết hiệu lực:** `PATCH /api/v1/admin/corpus/documents/{code}/supersede` với `superseded_by_code` và `effective_to` (mọi kết quả tra cứu và Guardrail `< 10ms` lập tức hiển thị cảnh báo chuyển tiếp sang văn bản mới).

### 3.4. Giám sát Hệ thống (`X-Request-ID`, OTel & Telemetry Endpoint)
- Mọi request qua Nginx và FastAPI mang header `X-Request-ID` (tối đa 64 ký tự `[A-Za-z0-9._-]`; chuỗi không hợp lệ tự động bị thay bằng UUIDv4 để chống log injection).
- Tra cứu nhật ký theo `request_id` hoặc `trace_id` trong log JSON một dòng từ container `vietlaw_edtech_api`.
- Endpoint chẩn đoán nội bộ **chỉ dành cho `ADMIN`** (`Cache-Control: no-store`):
  - `GET /api/v1/admin/telemetry/status`: trả về `otel_enabled`, `otlp_configured`, `service_name`, `uptime_seconds`, `requests_total`, `status_2xx`, `status_4xx`, `status_429`, `status_5xx`, `symbolic_solves_total`, `guardrail_audits_total`, `guardrail_repairs_total`, `recent_latency_p95_ms`, `recent_guardrail_p95_ms`.
  - `GET /api/v1/admin/llm/status` (`LECTURER`/`ADMIN`): kiểm tra khả năng kết nối thực tế tới LLM Provider hoặc xác nhận đang vận hành ở chế độ `offline` tất định.

---

## 4. XỬ LÝ SỰ CỐ THƯỜNG GẶP (INCIDENT TROUBLESHOOTING)

| Triệu chứng | Nguyên nhân Khả dĩ | Kiểm tra & Khắc phục Nhanh |
| :--- | :--- | :--- |
| **API trả `502` / `503` trên `/study/chat`** | LLM Upstream quá tải, timeout hoặc sai API key. | 1. Kiểm tra `GET /api/v1/admin/llm/status`.<br>2. Lọc log theo `X-Request-ID` để xem mã lỗi `LLM_HTTP_*` / `LLM_UNREACHABLE`.<br>3. Nếu upstream sập kéo dài, tạm đặt `LLM_PROVIDER=offline` và restart `backend` để hệ thống phục vụ hoàn toàn bằng RAG Hybrid + Symbolic v3 tất định. |
| **Tăng đột biến `HTTP 429`** (`status_429` tăng nhanh) | Quét tự động hoặc lưu lượng tập trung sau reverse proxy chưa cấu hình `TRUSTED_PROXY_IPS`. | 1. Xác nhận `TRUSTED_PROXY_IPS` khớp IP container Nginx/LB (nếu thiếu, mọi client dùng chung bucket IP của Nginx).<br>2. Kiểm tra các khóa `rl:*` trong Redis (`TTL` luôn `> 0` nhờ script Lua nguyên tử).<br>3. Điều chỉnh `RATE_LIMIT_AUTH_RPM`, `RATE_LIMIT_SEARCH_RPM`, `RATE_LIMIT_STUDY_RPM` nếu cần. |
| **`/api/v1/health/ready` trả `503` (`postgres: false`)** | PostgreSQL quá tải kết nối hoặc container DB khởi động chậm. | 1. Kiểm tra `docker compose ps` và log `vietlaw_edtech_postgres`.<br>2. Kiểm tra số kết nối active (`SELECT count(*) FROM pg_stat_activity WHERE datname='vietlaw_edtech';`).<br>3. Giảm `UVICORN_WORKERS` nếu tổng `workers * (pool_size + max_overflow)` vượt `max_connections` của PostgreSQL. |
| **SSE stream bị ngắt giữa chừng trên trình duyệt** | Reverse proxy ngoài bật buffering hoặc timeout ngắn hơn `300s`. | Đảm bảo Nginx giữ `proxy_buffering off;`, `gzip off;`, `proxy_read_timeout 300s;` trong khối `location /api/`. |

---

## 5. QUY TRÌNH SAO LƯU & PHỤC HỒI THẢM HỌA (BACKUP / RESTORE DR)

Hệ thống kịch bản vận hành nằm tại `infra/ops/` (tuân thủ nguyên tắc không chứa câu lệnh phá hủy `DROP` / `TRUNCATE`):

1. **Sao lưu Tự động Có Kiểm chứng (`infra/ops/backup_postgres.sh`):**
   - Xuất bản sao lưu định dạng `pg_dump --format=custom --no-owner --no-privileges --compress=6`.
   - Sinh kèm tệp `.sha256` và `.manifest.json` ghi nhận `postgres_version`, `alembic_version`, số lượng bản ghi các bảng cốt lõi.
   - Tự động dọn bản sao lưu quá hạn (`RETENTION_DAYS`, mặc định `14` ngày) chỉ trong thư mục `BACKUP_DIR`.
   - Cấu hình xác thực trước qua `~/.pgpass` hoặc biến môi trường `PGPASSWORD` (trên WSL2/Ubuntu không dùng superuser cho `vietlaw_app`, thêm `PG_ADMIN_USE_LOCAL_SUDO=true` ở bước kiểm định/phục hồi để `su - postgres` tạo DB sạch và chuyển quyền sở hữu toàn bộ bảng/sequence/ENUM sang `vietlaw_app`).
   ```sh
   PGPASSWORD="<db_password>" PGHOST=127.0.0.1 PGPORT=5433 PGUSER=vietlaw_app PGDATABASE=vietlaw_edtech \
     BACKUP_DIR=/var/backups/vietlaw sh infra/ops/backup_postgres.sh
   ```

2. **Diễn tập Kiểm định Bản sao lưu Định kỳ (`infra/ops/verify_backup_restore.sh`):**
   - Chuẩn hóa đường dẫn tuyệt đối cho tệp `.dump` -> kiểm tra mã băm SHA-256 -> kiểm tra mục lục nhị phân `pg_restore --list` (đủ 9 bảng + extension `vector` + chỉ mục HNSW/GIN) -> nạp lọc TOC bỏ qua mục `EXTENSION`/`COMMENT - EXTENSION` sau khi khởi tạo 4 extension chuẩn -> phục hồi vào cơ sở dữ liệu kiểm định biệt lập (`vietlaw_edtech_dr_verify` hoặc hậu tố timestamp nếu đã tồn tại), chuyển quyền sở hữu bảng/sequence/ENUM về `vietlaw_app` -> kiểm tra `alembic_version`, số lượng bản ghi chuẩn và chạy truy vấn `pgvector` `<=>`.
   ```sh
   PGPASSWORD="<db_password>" PG_ADMIN_USE_LOCAL_SUDO=true \
     sh infra/ops/verify_backup_restore.sh /var/backups/vietlaw/vietlaw_vietlaw_edtech_YYYYMMDDTHHMMSSZ.dump
   ```

3. **Phục hồi Thảm họa Có Khóa An toàn (`infra/ops/restore_postgres.sh` — Blue/Green Non-Destructive Cutover):**
   - Bắt buộc khai báo biến `CONFIRM_RESTORE_TARGET_DB` khớp chính xác tên DB đích.
   - Nếu DB đích đã tồn tại và có dữ liệu (`tables > 0`), kịch bản tự động chụp một bản pre-restore snapshot vào `${BACKUP_DIR}/pre_restore` và từ chối ghi đè trực tiếp (`exit 1`); vận hành viên phục hồi vào DB sạch mới (ví dụ `vietlaw_edtech_restored_YYYYMMDD`), chạy kiểm tra `/api/v1/health/ready`, sau đó chuyển `DATABASE_URL` trỏ sang DB mới để đạt khôi phục không mất dữ liệu đang chạy.
   ```sh
   PGPASSWORD="<db_password>" PG_ADMIN_USE_LOCAL_SUDO=true CONFIRM_RESTORE_TARGET_DB=vietlaw_edtech_restored \
     sh infra/ops/restore_postgres.sh /var/backups/vietlaw/<dump_file>.dump vietlaw_edtech_restored
   ```

4. **Chỉ tiêu RPO / RTO Thực nghiệm (Đo trên WSL2 PostgreSQL 18.6, `:5433`):**
   - **RPO mục tiêu:** `<= 24 giờ` với lịch cron sao lưu hằng ngày (hoặc `<= 1 giờ` nếu kích hoạt cron mỗi giờ cho môi trường cao điểm thi cử).
   - **RTO đo được trong diễn tập thật (`verify_backup_restore.sh` & `restore_postgres.sh`):** **`1 giây`** (khôi phục toàn bộ `1,743,070 bytes` `.dump` nén + kiểm tra SHA-256 + kiểm tra TOC + chuyển sở hữu `0` bảng/`0` sequence/`0` ENUM lệch chủ + đối chiếu `17` văn bản / `263` điều / `998` khoản / `71` đơn vị giáo trình + truy vấn cosine `<=>` thành công `exit code: 0`).
