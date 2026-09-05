# MASTER BLUEPRINT & KẾ HOẠCH QUẢN TRỊ CHẤT LƯỢNG (VIETLAW EDTECH ENTERPRISE)

- **Workspace Độc lập:** `d:\Development\DUT\ventures\VietLaw_EdTech_Enterprise`
- **Phạm vi Sản phẩm:** Nền tảng EdTech Luật Việt Nam Thương mại (Ôn thi Pháp luật Đại cương, Cử nhân Luật, Công chức).
- **Nguyên tắc Kiến trúc Bất di bất dịch:**
  1. **0% SQLite, 0% MLOps trong Runtime:** Loại bỏ hoàn toàn SQLite và các kịch bản huấn luyện Kaggle.
  2. **Bắt buộc Đăng nhập & Phân quyền RBAC:** Mọi API nghiệp vụ yêu cầu JWT Access + Redis Refresh Rotation (`STUDENT`, `LECTURER`, `ADMIN`).
  3. **Dữ liệu Hợp pháp 2025-2026 cấp Khoản/Điểm:** Trường hiệu lực thời gian (`ACTIVE`, `SUPERSEDED`, `REPEALED`) và nạp liệu động qua API.

---

## 1. SƠ ĐỒ KIẾN TRÚC MỤC TIÊU (TARGET ARCHITECTURE)

```mermaid
flowchart TD
    UI["React 18 + Router + Radix UI (Dual-Theme WCAG AA)"] -->|"JWT Bearer + OpenAPI Types"| API["Async FastAPI Gateway (Stateless, Rate-Limited)"]
    API -->|"Auth / Refresh Allowlist / Token Bucket"| REDIS["Redis 7 (Sessions Allowlist + Rate Limit)"]
    API -->|"Async SQLAlchemy 2.0"| PG["PostgreSQL 16 (pgvector HNSW + tsvector GIN)"]
    API -->|"Wave 2: Structured Slot Extract + Streaming"| GW["Pluggable LLM Gateway (Gemini / OpenAI / vLLM / llama.cpp)"]
    API -->|"Wave 2: Deterministic Math"| SYM["Symbolic Verifiers (Fraction Inheritance + Art. 12/417 Age)"]
    GW -->|"Real-time SSE + <10ms Clause Guardrail"| UI
```

---

## 2. HỆ THỐNG 5 CỔNG KIỂM SOÁT CHẤT LƯỢNG (QUALITY MANAGEMENT GATES)

Là Quản lý Chất lượng (QA Lead), mỗi Wave chỉ được ký nghiệm thu (`[x] PASS`) khi vượt qua đầy đủ 5 cổng định lượng sau:

| Cổng QA | Tên Cổng | Công cụ Thực thi Bắt buộc | Tiêu chí Đạt chuẩn (Hard Threshold) |
| :---: | :--- | :--- | :--- |
| **G1** | **Static, AST & Contract Parity** | `verify_ast.py`, `ruff check`, `mypy --strict`, `tsc --noEmit`, `openapi-typescript` | `0` lỗi AST, `0` lỗi Ruff/Mypy/TSC, `0` emoji trang trí, `0` SQLite import, `100%` khớp kiểu OpenAPI giữa Backend và Frontend. |
| **G2** | **Database & Legal Temporal Integrity** | `alembic upgrade -> downgrade -> upgrade`, Kiểm toán CSDL PostgreSQL | Migration đảo ngược sạch 100%; `0` điều luật cắt cụt `...`; `0` điều BLHS tự chế; 100% luật hết hiệu lực 2024-2025 (`ND1442021`, `VBQPPL2015`, `LDD2013`) gắn cờ `SUPERSEDED` trỏ sang văn bản thay thế. |
| **G3** | **Backend Integration & Security** | `pytest` chạy trên **PostgreSQL + Redis thật** (0 mock DB/Redis) | `100%` Pass; `401` khi thiếu JWT; `403` khi `STUDENT` gọi `/admin/*`; `422` khi trùng constraint/chuỗi rỗng; `429` Token Bucket hoạt động; Constant-time login; Teardown cô lập sạch sẽ. |
| **G4** | **UI/UX, WCAG 2.1 AA & E2E Flow** | `Playwright` + `@axe-core/playwright` (`1440x900` & `390x844`, Light & Dark) | `0` console errors; `0` vi phạm WCAG AA (`>= 4.5:1`); đủ 4 trạng thái biên (Skeleton/Empty/Error/Overflow) trên 100% trang; chạy trơn tru E2E từ Login -> Chat/Upload -> Citations -> Rename/Delete Session. |
| **G5** | **AI Reasoning & Anti-Hallucination** | Bộ Holdout độc lập do con người biên soạn + Entailment Audit (Wave 2 & 4) | `100%` đúng toán học Thừa kế/Tuổi TNHS qua Pydantic Extraction; `0%` trích dẫn điều luật không tồn tại hoặc hết hiệu lực mà không có cảnh báo; p95 TTFT streaming `< 2.5s` (Cloud API). |

---

## 3. KẾ HOẠCH CHUYỂN ĐỔI CHI TIẾT 5 WAVE (EXECUTION ROADMAP)

### Wave 1: Nền tảng Lõi, Bảo mật RBAC & CSDL Luật 2025-2026 [TRIỂN KHAI TRONG PHIÊN NÀY]
- **Mục tiêu:** Thay thế hoàn toàn SQLite và kiến trúc không xác thực bằng hạ tầng PostgreSQL `pgvector` + Redis + JWT RBAC + CSDL Luật hợp pháp 2025-2026 cấp `Điều -> Khoản -> Điểm`.
- **Thành phần:** Docker Compose (`pgvector/pgvector:pg16` cổng `5433`, `redis:7-alpine` cổng `6379`) và kịch bản WSL2 dự phòng, Alembic `0001_initial_edtech_core`, Auth (`register`, `login`, `refresh`, `logout`, `users/me`) + RBAC (`STUDENT`, `LECTURER`, `ADMIN`), Redis Token Bucket, Seed CSDL sạch 2026 (bỏ 15 điều tự chế, phục hồi 15 điều cắt cụt, cập nhật Luật `86/2025/QH15`, `64/2025/QH15`, `31/2024/QH15`, `36/2024/QH15`, `NĐ 168/2024`, `NĐ 282/2025`, `Luật TCTAND 2024/2025`), Clause Splitter, Hybrid Search (`Exact + tsvector GIN + pgvector HNSW` với lọc thời gian `as_of_date`), và Admin Dynamic Ingestion API (`POST /api/v1/admin/corpus/documents`, `PATCH .../supersede`).

### Wave 2: Cổng LLM Đa nhà cung cấp, Neuro-Symbolic Thế hệ mới & Guardrail Thời gian thực
- **Mục tiêu:** Gỡ bỏ lock-in Qwen/vLLM và bộ parser Regex mong manh, đồng bộ hoàn toàn lịch sử hội thoại Server-side và chế độ sư phạm.
- **Chi tiết kỹ thuật:**
  1. **Pluggable LLM Gateway:** Hỗ trợ Gemini, OpenAI, OpenRouter, vLLM, `llama.cpp` qua Adapter pattern + Shared `httpx.AsyncClient` connection pool + Circuit Breaker/Retry.
  2. **Pydantic Structured Slot Extractor (2-Step Neuro-Symbolic):** Dùng LLM Structured Outputs để bóc tách `InheritanceCaseState` (bao gồm người thứ ba, thế vị Điều 652, từ chối Điều 620, bất xứng Điều 621, di chúc bằng tiền/tỷ lệ, hàng thừa kế thứ 2) và `CriminalAgeInput` (tính cả ngày sinh thiếu theo Điều 417 BLTTHS và danh mục 28 tội danh chuẩn Khoản 2 Điều 12), sau đó chạy `Fraction` solver tất định và kiểm chứng chéo trước khi sinh lời giải.
  3. **Router 3 Chế độ Học tập + Phân tích Ngôn ngữ chuẩn:** Loại bỏ va chạm không dấu (`gia đình`/`quy định`), phục vụ 3 chế độ: `EXAM_BAREM_SOLVER`, `STUDENT_DRAFT_GRADER` (chấm điểm & chỉ ra lỗ hổng trong bài làm của sinh viên), `FLEXIBLE_LEGAL_QA` (tra cứu & tư duy pháp lý linh hoạt).
  4. **Streaming SSE + Guardrail `< 10ms` không treo màn hình:** Kiểm tra tồn tại cấp `Khoản/Điểm` + cảnh báo hiệu lực thời gian + đối chiếu số học ngay trong SSE metadata (`citation_audit` event), chỉ kích hoạt Self-Repair có thông báo cho người dùng khi vi phạm kết luận cứng.
  5. **File Upload Parser:** API tải lên đề thi `.pdf` (`pypdf`), `.docx` (`python-docx`), `.txt` có giới hạn dung lượng & quét định dạng an toàn.

### Wave 3: Giao diện React Enterprise, WCAG 2.1 AA & Quản lý Phiên Học tập
- **Mục tiêu:** Xóa bỏ toàn bộ lỗi UI V2, đạt chuẩn tiếp cận WCAG 2.1 AA và hỗ trợ quy trình học tập hai chiều.
- **Chi tiết kỹ thuật:**
  1. **Contract-First TypeScript:** Sinh tự động `src/api/schema.d.ts` từ FastAPI `/openapi.json` bằng `openapi-typescript`, loại bỏ vĩnh viễn lỗi lệch field (`BM25: NaN`, crash `legal_basis`, `StatuteDrawer` trắng).
  2. **Design System & WCAG AA:** Cấu hình `darkMode: ["selector", '[data-theme="dark"]']`, thay tất cả màu Light semantic sang `#047857`, `#B45309`, `#B91C1C`, `#4B5563` (`>= 4.5:1`), bỏ CSS thừa, dùng 100% Radix (`Dialog`, `Tabs`, `Select`, `AlertDialog`), nút tối thiểu `24x24px` có `focus-visible` ring, chỉ đóng gói font `latin` + `vietnamese`.
  3. **5 Trang + Đa chế độ + Quản lý Phiên Server:** `react-router-dom` với URL deep-linking (`/chat/:sessionId`, `/corpus?code=...&art=...`), danh sách phiên không giới hạn tải từ PostgreSQL (đổi tên, ghim, tìm kiếm, xác nhận xóa), sửa tin nhắn & sinh lại tại chỗ (không nối đuôi rác), nút Retry luôn hiển thị khi SSE lỗi, kéo thả tải file đề thi, và giao diện Chấm bài nháp sinh viên.

### Wave 4: Kiểm thử Chuyên sâu, Load Test & Hardening Bảo mật
- Xây dựng bộ Holdout mới độc lập (không dùng script sinh dữ liệu tự chấm mình), kiểm thử tải đồng thời bằng `Locust`/`k6` (xác nhận không block event loop, Redis rate limit 429 hoạt động chuẩn), và quét bảo mật OWASP API Top 10.

### Wave 5: CI/CD Tự động & Vận hành Sản xuất
- Thiết lập `.github/workflows/ci.yml` chạy đủ 5 cổng tự động (`ruff`, `mypy`, `tsc`, `pytest` với service container PG+Redis, `Playwright + axe-core`, `docker build`), tài liệu Runbook Backup/Restore PostgreSQL và Monitoring OpenTelemetry.

---

## 4. MA TRẬN ĐÁNH ĐỔI KIẾN TRÚC (SENIOR PROACTIVE ADVISORY)

| Quyết định Kỹ thuật | Phương án A (Quick-Win) | Phương án B (Recommended Enterprise Standard) | Đánh đổi & Lý do chọn Phương án B |
| :--- | :--- | :--- | :--- |
| **1. Cơ sở dữ liệu & Tìm kiếm** | Giữ SQLite WAL + lock mutex thủ công | **PostgreSQL (`pgvector` + `tsvector` GIN) + Redis** | Cao hơn về thiết lập ban đầu (~1 bước hạ tầng), nhưng triệt tiêu 100% lỗi đa luồng, hỗ trợ multi-worker `uvicorn`, tìm kiếm cấp Khoản/Điểm và phân quyền multi-tenant an toàn. |
| **2. Bóc tách Dữ liệu Toán học** | Vá thêm biểu thức Regex trong `symbolic_bridge.py` | **LLM Structured JSON Output (Pydantic) + Python `Fraction` Verifier (Wave 2)** | Chi phí thêm 1 lượt JSON call nhẹ (~0.4s trên Cloud LLM), đổi lại xử lý được vô hạn biến thể ngôn ngữ tự nhiên thay vì sụp đổ 84.6% trên đề ngoài mẫu. |
| **3. Embedding & Cross-Encoder** | Nạp PyTorch BGE-M3 4.5 GB FP32 vào mọi container API | **Pluggable `EmbeddingProvider` (API ngoài hoặc Deterministic 384-d n-gram fallback)** | Giảm kích thước container từ >6 GB xuống <400 MB, khởi động <2s, không OOM GPU/RAM khi không có card rời mà vẫn cho phép cắm API embedding chuẩn bất kỳ lúc nào. |
| **4. Xác thực & Bảo mật** | Token khách ẩn danh (Guest) | **Bắt buộc Đăng nhập (JWT Access + Redis Refresh Rotation + RBAC)** | Thêm màn hình Đăng nhập/Đăng ký cho sinh viên và giảng viên, bảo vệ tuyệt đối API tốn phí LLM, ngăn chặn IDOR và cho phép giảng viên quản trị học liệu độc lập. |
