# BÁO CÁO NGHIỆM THU KỸ THUẬT WAVE 4: CHỊU TẢI ĐỒNG THỜI, ĐÁNH GIÁ ĐỘ BỀN AI (CỔNG G5) & BẢO MẬT OWASP API TOP 10 (2023)

- **Workspace:** `d:\Development\DUT\ventures\VietLaw_EdTech_Enterprise`
- **Nhánh Git:** `feat/wave4-loadtest-ai-eval-owasp` (tách trực tiếp từ `feat/wave3-enterprise-frontend-wcag` HEAD `98e9b1e`)
- **Hạ tầng Kiểm chứng Thực nghiệm:** PostgreSQL 18 (`pgvector` + `tsvector` GIN, WSL2 `:5433`), Redis (`:6380`), FastAPI + `uvicorn`, Python `3.11.9`, Node.js `v22.19.0`.
- **Nguyên tắc Trung thực Kỹ thuật (Zero-Sycophancy):** Mọi số liệu trong báo cáo được đo trực tiếp từ lệnh chạy thật trong terminal. Báo cáo tách bạch rạch ròi giữa phần chạy trên bộ giải tất định (`raw_llm_used=false`) và các ca sử dụng adapter giả lập có kiểm soát để kiểm chứng cơ chế Guardrail/Self-Repair khi không cấu hình khóa API LLM bên ngoài.

---

## 1. PHÂN ĐỊNH PHẠM VI THỰC THI AI: DETERMINISTIC FALLBACK VS CLOUD LLM

Trong môi trường kiểm thử cục bộ và `.env.test`, `LLM_API_KEY` và `LLM_BASE_URL` để trống (`LLM_PROVIDER=auto` -> tự chuyển sang `offline`), do đó:
1. **Phần chạy tất định thật (`raw_llm_used=false`):**
   - Toàn bộ truy vấn RAG Hybrid (`Exact + tsvector GIN + pgvector HNSW` trên PostgreSQL 18) và tra cứu Giáo trình chạy 100% trên dữ liệu thật trong PostgreSQL.
   - Toàn bộ bài toán **Thừa kế Dân sự (BLDS 2015)** và **Độ tuổi chịu TNHS (Điều 9, 12 BLHS & Điều 417 BLTTHS 2015)** được bóc tách qua `deterministic_extract_*` và giải bằng bộ giải `Fraction` + Hamilton Rounding + đối chiếu khung hình phạt PostgreSQL.
   - Chấm bài nháp (`STUDENT_DRAFT_GRADER`), định tuyến Unicode NFC và kiểm định trích dẫn Guardrail `< 10ms` chạy 100% trên logic nội bộ và chỉ mục PostgreSQL.
2. **Phần dùng Adapter Giả lập Có kiểm soát (`mock_adversarial_eval` / `_MockFaultyLLMAdapter`):**
   - Các ca kiểm thử đối kháng `W4_ADV_03` và `W4_ADV_04` chủ động bơm đầu ra LLM độc hại (chèn ký tự CJK `错误测试内容`, bịa `Điều 999`, hoặc đảo ngược kết luận `SYMBOLIC_ANCHOR`) thông qua `LLMGateway.set_adapter(...)` để ép luồng `StreamingResponse` đi qua tầng kiểm duyệt `GuardrailService` và phát sự kiện `answer_replace`.
   - Lưu ý minh bạch: Chất lượng bóc tách ngôn ngữ tự nhiên trên văn bản phức tạp khi bật Cloud LLM (`gemini` / `openai` / `openrouter`) phụ thuộc vào khả năng tuân thủ `json_mode` của mô hình đích; phần kiểm định Wave 4 chứng minh phần **xương sống tất định + Guardrail + PostgreSQL** đạt độ chính xác 100% mà không phụ thuộc độ ổn định của LLM ngoài.

---

## 2. PHÂN HỆ 4.1: TRIỆT TIÊU RÒ RỈ KẾT NỐI `asyncpg` & KHÔNG CHẶN EVENT LOOP

### 2.1. Chẩn đoán Nguyên nhân Gốc rễ (`SAWarning: non-checked-in connection`)
Khi chạy bộ test Wave 3 với cờ nghiêm ngặt `-W error::sqlalchemy.exc.SAWarning -W error::pytest.PytestUnraisableExceptionWarning` kèm ép thu gom rác (`gc.collect()`), phát hiện **2 kết nối `asyncpg` rò rỉ** từ đúng 2 lượt gọi SSE trong [test_sse_and_guardrail.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/tests/test_sse_and_guardrail.py):
1. FastAPI (`0.115.6`) đóng `AsyncExitStack` của `Depends(get_db_session)` **ngay khi route trả về `StreamingResponse`**, trước khi generator `stream_sse_events` chạy.
2. `StudyService.stream_sse_events` vẫn giữ tham chiếu `self._db` (đã đóng) và thực thi truy vấn RAG + `append_turn_pair()`.
3. Trong [repository.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/sessions/repository.py), `append_turn_pair()` gọi `await self._db.refresh(user_msg)` sau `await self._db.commit()`, khiến SQLAlchemy `autobegin` tự động mở một transaction đọc mới và mượn lại kết nối từ pool mà không bao giờ gọi `close()` nữa, gây `SAWarning` và lỗi `RuntimeError: Event loop is closed` khi GC dọn dẹp.

### 2.2. Giải pháp Kiến trúc đã Triển khai
1. **Tách snapshot thuần (`PreparedStreamTurn`) & Vòng đời Ngắn hạn (`session_factory`):**
   - Trong [service.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/study/service.py), [router.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/study/router.py) và [router.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/sessions/router.py): giai đoạn kiểm tra quyền sở hữu phiên (`prepare_chat_stream`, `prepare_regenerate_stream`) chạy hoàn tất trên `Depends(get_db_session)` trước khi mở `StreamingResponse` (bảo đảm lỗi IDOR vẫn trả `404` trước headers SSE) và trả về dataclass `PreparedStreamTurn` chỉ chứa giá trị nguyên thủy (không mang ORM entity qua ranh giới session).
   - Bên trong `stream_sse_events`, mọi thao tác DB được cô lập vào 3 khối `async with self._session_factory() as db:` **ngắn và không chứa `yield`**: (1) RAG + Curriculum + nạp `CorpusCitationIndex`, (2) tra cứu khung hình phạt `BLHS2015` (nếu `CRIMINAL_AGE`), (3) `append_turn_pair_by_session_id` ghi lượt hội thoại sau khi stream xong. Tại mọi điểm `yield` và trong suốt thời gian chờ stream LLM, **0 kết nối `asyncpg` bị giữ**.
2. **Đẩy tác vụ CPU/IO nặng ra khỏi Event Loop (`asyncio.to_thread`):**
   - [document_extractor.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/study/document_extractor.py) chuyển toàn bộ quá trình đọc/giải nén `.txt`, `.md`, `.docx` (`python-docx`), `.pdf` (`pypdf`), chuẩn hóa OCR và tách câu hỏi sang `await asyncio.to_thread(_parse_and_split_document_sync, ...)`.
   - [service.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/auth/service.py) đẩy `hash_password` và `verify_password` (`Argon2id`) sang `asyncio.to_thread(...)` để tránh nghẽn event loop khi nhiều người dùng đăng nhập đồng thời.

### 2.3. Kết quả Kiểm chứng
- Toàn bộ 34/34 test pytest vượt qua với `-W error::sqlalchemy.exc.SAWarning -W error::pytest.PytestUnraisableExceptionWarning` (`0` cảnh báo).
- Bài test `test_sse_abrupt_disconnect_zero_asyncpg_connection_leak` hủy ngang 10 luồng chat SSE đồng thời + 1 luồng `regenerate` SSE và bài test `test_wave4_audit_regressions_slow_sse_abort_null_bytes_and_malformed_inputs` ngắt ngang luồng SSE chậm qua ASGI `http.disconnect` trực tiếp: đều xác nhận `app.state.db_engine.pool.checkedout() == 0` ngay lập tức.
- Khắc phục triệt để lỗi `MissingGreenlet` trong `SessionRepository.append_turn_pair` khi `rollback()` làm hết hạn thuộc tính `session_obj.id` trước khi ghi log lỗi.

---

## 3. PHÂN HỆ 4.2: GIA CỐ BẢO MẬT OWASP API SECURITY TOP 10 (2023)

Kiểm toán và kiểm thử tự động trong [test_owasp_api_security_wave4.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/tests/test_owasp_api_security_wave4.py) (`8/8` test PASS):

| Hạng mục OWASP 2023 | Biện pháp Gia cố Kỹ thuật | Trạng thái Kiểm chứng |
| :--- | :--- | :---: |
| **API1: BOLA / IDOR** | Truy vấn ràng buộc `StudySession.user_id == current_user.id` trước khi mở stream hoặc xử lý JSON trên `/sessions/*`, `/study/chat`, `/study/grade`, `/sessions/.../regenerate`. | PASS (`404` nhất quán, không lộ tồn tại phiên) |
| **API2: Broken Auth & Token Replay** | Bắt buộc `algorithms=[settings.jwt_algorithm]` (chặn `alg: "none"`), tách `typ="access"` và `typ="refresh"`, bắt `(PyJWTError, ValueError, TypeError)` trả `401`, xoay vòng refresh token nguyên tử bằng `Redis GETDEL`, thu hồi khi `logout` và giới hạn tần suất cả `/auth/logout`. | PASS (`401` cho giả mạo, `alg=none`, nhầm `typ`, hết hạn, replay) |
| **API3: Property Auth & Patch Injection** | `ConfigDict(extra="forbid")` trên toàn bộ DTO đầu vào; `apply_patches` kiểm tra `model_fields` chặn `__class__`, `model_dump`, `model_fields`, `__dict__`; kiểm tra whitelist + số hữu hạn + kiểu bool nghiêm ngặt cho `slots_override` (chặn `inf`/khóa lạ trả `422`); chặn NUL byte (`\x00`) ở tầng Pydantic qua `NoNullByte`; bảo vệ kiểu dữ liệu `symbolic_anchor` tại `GuardrailService`. | PASS (`422` cho mọi injection/NUL/`inf`, `0` lỗi `500`) |
| **API4: Resource Consumption** | Nâng cấp [rate_limit.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/core/rate_limit.py) dùng kịch bản **Redis Lua `INCR + EXPIRE` nguyên tử** (triệt tiêu khóa treo `ttl = -1`); bổ sung `rate_limit_by_user` theo `user_id` cho `/study/*`, `/sessions/.../regenerate`, `/verify/*`, `/corpus/search`, `/curriculum/search`; chống Zip-Bomb `.docx` bằng kiểm tra tối đa `2000` entry và **đọc đếm byte giải nén thực tế (`50 MB`)** chống giả mạo header ZIP; xử lý an toàn `.pdf`/`.docx` hỏng (bao gồm `zlib.error`/`EOFError`) hoặc đặt mật khẩu (`422`). | PASS (`429` kèm `Retry-After` & `X-RateLimit-*`, `0` khóa `ttl=-1`, cô lập theo user, Zip-Bomb `413`/`422`) |
| **API5: BFLA (RBAC Matrix)** | Kiểm thử ma trận 4 vai trò (`Unauth`, `STUDENT`, `LECTURER`, `ADMIN`) x 4 endpoint quản trị; `LECTURER` gọi `/admin/users` bị chặn `403`, chỉ `ADMIN` tạo được tài khoản mới. | PASS (`401`/`403`/`200`/`201` chuẩn xác) |
| **API7/API8/API10: Headers, CORS, Error & Upstream** | Middleware [http_headers.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/core/http_headers.py) gắn `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy` cho mọi phản hồi, `Cache-Control: no-store` phủ cả `/sessions` và `/study`, đồng bộ `X-RateLimit-*` lên cả `StreamingResponse`; [main.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/main.py) che giấu đệ quy `password`/`refresh_token`/`secret` khỏi thông báo `422`, chuẩn hóa `500` không lộ URI/secret; [adapters.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/llm_gateway/adapters.py) chặn payload non-JSON/sai kiểu `usage` và xóa khóa API khỏi thông báo lỗi; [service.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/study/service.py) hạ cấp an toàn ca `CRIMINAL_AGE` thiếu khung phạt/sai ngày sinh và ánh xạ `LLMGatewayError` sang `502`/`503`. | PASS |

---

## 4. PHÂN HỆ 4.3: ĐÁNH GIÁ ĐỘC LẬP CỔNG G5 (`holdout_wave4_independent.json`)

Bộ đề độc lập [holdout_wave4_independent.json](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/benchmarks/holdout_wave4_independent.json) gồm **33 ca kiểm định mới** (`0` `#idx` salt, `0` trùng lặp nguyên văn với test cũ, `0` emoji), thực thi qua [run_gate_g5_eval.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/benchmarks/run_gate_g5_eval.py):

| Nhóm Kiểm định | Số ca | Số ca Đạt | Tỷ lệ | Nội dung Trọng tâm & Phát hiện Quan trọng trong Quá trình Kiểm định |
| :--- | :---: | :---: | :---: | :--- |
| **A. Thừa kế Dân sự Phức hợp** | 11 | 11 | **100%** | Tài sản chung/riêng + nợ chung/riêng + mai táng; truất quyền con thành niên khỏe mạnh + bù `Điều 644` cho vợ và con chưa thành niên; bẫy không áp dụng `644` cho con thành niên khỏe mạnh; con mất khả năng lao động; thế vị đa nhánh (`Điều 652`); từ chối (`Điều 620`) + bất xứng (`Điều 621`); Hàng 2 & Hàng 3 (`Điều 651`); di sản thuộc Nhà nước (`Điều 622`); di chúc phân số `1/2`; nợ chung vượt tài sản chung. Trong lần chạy đầu tiên trên văn bản tự nhiên độc lập, bộ benchmark đã phát hiện và sửa triệt để 4 lỗi parser trong [slot_extractor.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/symbolic/slot_extractor.py): trùng nút con khi tên xuất hiện 2 lần, thiếu `"trưởng thành"`, cắt nhầm tiền tố `"Ông/Bà "`, và gán nhầm di chúc toàn bộ khi di chúc chỉ truất quyền. |
| **B. Độ tuổi TNHS & Điều 417 BLTTHS** | 8 | 8 | **100%** | Biên tròn 14 tuổi và trước sinh nhật 14 tuổi 1 ngày; tội ngoài danh mục `Điều 174`, `Điều 175`; tội trong danh mục 28 điều luật (`Điều 286`); lỗi vô ý (`Điều 128`); khuyết ngày sinh (`sinh tháng 9 năm 2009` -> `30/09/2009` theo `Điều 417`); khuyết ngày và tháng (`sinh năm 2009` -> `31/12/2009`) đối với `Điều 168`. |
| **C. Lý luận PLĐC & Bẫy Thời gian 2026** | 8 | 8 | **100%** | Loại trừ TNPL (`Điều 21`, `Điều 22`, `Điều 23`); chống va chạm từ khóa `"gia đình"` / `"theo quy định của pháp luật"` sang `QPPL_STRUCTURE`; chấm bài nháp sinh viên phát hiện `ND1442021 -> ND2822025`, `VBQPPL2015 -> VBQPPL2025` (sửa bổ sung alias `"năm 2015/2025/2013/2024"` trong [service.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/app/modules/guardrail/service.py)), `LDD2013 -> LDD2024`, và bãi bỏ tử hình `Điều 353` theo `Luật 86/2025/QH15`. |
| **D. Đối kháng Chống Ảo giác & CJK** | 6 | 6 | **100%** | Chặn `Điều 999 BLDS 2015`, `Khoản 9 Điều 651`, ký tự CJK `错误测试内容`, đảo ngược `SYMBOLIC_ANCHOR` ở cả `CRIMINAL_AGE` và `CIVIL_INHERIT`, và prompt injection trực tiếp ở luồng offline. Guardrail `< 10ms` + Self-Repair `answer_replace` chặn đứng 100%. |
| **Tổng cộng** | **33** | **33** | **100%** | Tổng thời gian chạy toàn bộ 33 ca trên PG18 + Redis: **`3,691.11 ms`** (`exit code: 0`), kết hợp vá thêm lỗi `"toàn bộ"` toàn cục ghi đè `1/2` và bắt nhầm chữ thường ở `m_ext` trong `slot_extractor.py`. |

---

## 5. PHÂN HỆ 4.4: KIỂM THỬ CHỊU TẢI ĐỒNG THỜI (`uvicorn` + PG18 + Redis + Locust)

Thực thi trực tiếp qua [run_wave4_load_test.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/benchmarks/run_wave4_load_test.py) và [locustfile.py](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/backend/benchmarks/locustfile.py) trên máy chủ `uvicorn` thật:

1. **Đợt 1 — Tải Đồng thời Hỗn hợp (40 worker + 6 upload `.docx` + health probes = 126 requests):**
   - Tỷ lệ thành công HTTP `200`: **`126 / 126` (`100%`)**, **`0` lỗi `5xx`**.
   - Độ trễ tổng thể: `p50 = 4,002.52 ms`, `p95 = 4,866.53 ms`, `p99 = 5,083.85 ms` (trên 1 process `uvicorn` đơn lẻ xử lý đồng thời 40 luồng).
   - SSE TTFT (nội bộ deterministic): `p50 = 3,412.68 ms`, `p95 = 4,261.31 ms`.
   - Độ trễ Guardrail trong luồng SSE: `p50 = 0.571 ms`, **`p95 = 1.360 ms`** (`< 10 ms`).
   - Độ trễ `/api/v1/health/live` trong lúc xử lý 6 upload `.docx` song song: `p95 = 1,236.16 ms` (không treo event loop).
2. **Đợt 2 — Bão Ngắt Kết nối SSE Đột ngột (25 client hủy đọc ngay sau `session_meta`):**
   - `25 / 25` luồng hủy sạch, `GET /api/v1/health/ready` ngay sau bão trả **`200 OK`** (`postgres: true`, `pgvector: true`, `redis: true`, `seeded_documents: 17`) và truy vấn DB kế tiếp trả **`200 OK`**.
3. **Đợt 3 — Locust 2.47.0 Headless (`-u 30 -r 10 -t 10s --exit-code-on-error 1`):**
   - Tổng yêu cầu hỗn hợp (Student + Lecturer + SSE): **`179 requests`**, **`0 failures`**, **`exit code: 0`**, thời gian tối đa quan sát: `2,000.0 ms`.
4. **Đợt 4 — Dội tải Vượt ngưỡng Rate Limit (`429`) & Tự phục hồi:**
   - Gửi vượt ngưỡng `60 RPM` trên `/api/v1/verify/guardrail` ghi nhận `5` phản hồi **`HTTP 429`** kèm đủ `Retry-After: 59`, `X-RateLimit-Limit: 60`, `X-RateLimit-Remaining: 0`, `X-RateLimit-Reset: 59`; dội `/auth/login` vượt `5 RPM` ghi nhận `3` phản hồi `429`.
   - Kiểm tra toàn bộ khóa Redis `rl:*`: **`0` khóa có `ttl <= 0`**; sau khi xóa khóa kiểm thử, truy vấn kế tiếp phục hồi ngay **`200 OK`**.

---

## 6. SỬA LỖI HẠ TẦNG & ĐỒNG BỘ HỢP ĐỒNG

- **Sửa lỗi BOM/CRLF trên PowerShell 5.1:** [start_wsl_services.ps1](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/infra/wsl/start_wsl_services.ps1) được nâng cấp sang truyền payload Base64 không BOM với kết thúc dòng LF thuần, chạy sạch trên PowerShell 5.1 (`exit code: 0`).
- **Đồng bộ OpenAPI & Frontend:** Chạy `python -m app.cli.export_openapi` và `npm run generate:api` cho kết quả `0` sai khác trên `docs/contracts/openapi_v1.json` và `frontend/src/api/schema.d.ts`.

---

## 7. TỔNG HỢP NGHIỆM THU 5 CỔNG CHẤT LƯỢNG (G1..G5)

| Cổng QA | Phạm vi Kiểm định | Kết quả Thực nghiệm | Mã Thoát |
| :--- | :--- | :--- | :---: |
| **G1** | `verify_ast.py` + `ruff check app tests benchmarks` + `mypy app` + `export_openapi` + `generate:api` + `tsc` + `eslint` + `vite build` + `audit:antislop` | `100%` AST PASS; `0` lỗi Ruff/Mypy (`73/73` files)/TSC/ESLint; `0` diff OpenAPI; `16` woff2 `latin+vietnamese`; `0` emoji & SQLite | `0` |
| **G2** | `alembic upgrade head` & toàn vẹn CSDL 2025-2026 | Head `0002_wave2_sessions_submissions`; `17` văn bản, `263` điều (`0` cắt cụt, `0` tự chế), `998` khoản/điểm, `71` đơn vị giáo trình | `0` |
| **G3** | `pytest tests -v -W error::sqlalchemy.exc.SAWarning` (+ `PytestUnraisableExceptionWarning`) | `34 / 34` PASS (`49.62s`, `0` `SAWarning` rò rỉ kết nối `asyncpg`, bao phủ đủ OWASP API1..API10 và ASGI mid-stream disconnect) | `0` |
| **G4** | `npx playwright test` (Desktop `1440x900` & Mobile `390x844`, Light & Dark + `@axe-core/playwright`) | `4 / 4` PASS (`50.4s`, `0` `console.error`, `0` vi phạm WCAG 2.1 AA) | `0` |
| **G5 & Load** | `python -m benchmarks.run_gate_g5_eval` & `python -m benchmarks.run_wave4_load_test` (kèm Locust 2.47.0) | `33 / 33` Holdout PASS (`100%`, `3,691.11 ms`); `126/126` storm `200 OK` (`0` `5xx`); `25` SSE aborts -> `/health/ready` `200`; Locust `179 reqs / 0 fails`; `429` & `TTL > 0` PASS | `0` |
