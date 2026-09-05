# BÁO CÁO KHÁM BỆNH CHUYÊN SÂU HẬU M&A: PHÂN TÍCH KỸ THUẬT TOÀN DIỆN (ZERO-SYCOPHANCY DUE DILIGENCE)

- **Kho mã nguồn được kiểm toán:** `d:\Development\DUT\ventures\PBL6_VietLawAssist_Unified` (Nhánh `task/cloud-v2-phase4`, HEAD `de21b36`)
- **Phạm vi kiểm toán:** Cả hai thế hệ hệ thống tồn tại song song: **V1 Monolith (`engine/`)** và **Cloud V2 (`VietLawAssist_Cloud_V2/`)**, cùng `observability/`, `academic_governance/` và hạ tầng đóng gói.
- **Chuẩn kiểm toán:** Trung thực kỹ thuật 100% (Zero-Sycophancy), đối chiếu mã nguồn thực tế và chạy kiểm chứng thực nghiệm, không tin tưởng cảm tính từ báo cáo cũ.

---

## 1. BẢNG ĐIỂM THẨM ĐỊNH TỔNG QUÁT (EXECUTIVE SCORECARD)

| Trụ cột đánh giá | V1 (`engine/`) | Cloud V2 (`VietLawAssist_Cloud_V2/`) | Chẩn đoán kỹ thuật thực chất |
| :--- | :---: | :---: | :--- |
| **Kiến trúc Backend & Concurrency** | **4.5 / 10** | **4.0 / 10** | Phân mảnh 4 FastAPI servers, 4 file SQLite. V2 dùng chung 1 `sqlite3.Connection` không khóa mutex giữa 2 worker threads và 11 `async def` handlers; cả V1 & V2 block event loop bằng SQLite/PyTorch đồng bộ. |
| **Bảo mật, Xác thực & Persistence** | **2.5 / 10** | **2.0 / 10** | **0% xác thực** trên tất cả endpoint (ai cũng gọi được `/model/stop` tắt server, đọc log `/observer`, xóa phiên người khác). Quota V1 giả mạo dễ dàng qua `session_id`/`X-Forwarded-For`; V2 không có rate limit và `sessions.db` bị ghi-nhưng-không-đọc (`get_session_turns()` là dead code). |
| **AI, RAG, Solvers & Hiệu lực Luật** | **4.2 / 10** | **4.4 / 10** | Overfit nặng vào barem thi DUT (`statutory_solver.py` 285 KB hardcode tình huống). CSDL V2 có 15 điều cắt cụt `...`, 15 điều BLHS tóm tắt tự chế sai khung hình phạt, nhiều luật hết hiệu lực năm 2025. Parser `symbolic_bridge.py` V2 giải sai 11/13 ca thừa kế khó trong `holdout_v2`. |
| **Frontend, UI/UX & WCAG 2.1 AA** | **6.8 / 10** | **4.6 / 10** | V1 có giao diện sạch, không emoji. V2 copy-paste 23/36 file từ V1 nhưng làm gãy 5 hợp đồng API gây **2 lỗi crash `ErrorBoundary`** (`/verifiers`, `/curriculum` Chương 4-5) và **3 panel trắng/chết** (`StatuteDrawer`, `ProvenanceInspector`, `BM25: NaN`). Light mode lỗi tương phản `2.86:1 - 4.43:1`. |
| **Tính linh hoạt Sư phạm EdTech** | **4.8 / 10** | **5.2 / 10** | Khóa cứng vào 1 chiều hỏi-đáp theo khuôn mẫu đề thi; không hỗ trợ tải file `.pdf`/`.docx`, không sửa câu hỏi tại chỗ, cắt mất lịch sử sau 15 phiên / 24 tin nhắn trong `localStorage`, không có chế độ chấm chữa bài nháp cho sinh viên. |
| **QA, Eval & Tính trung thực Dữ liệu** | **3.5 / 10** | **4.0 / 10** | Điểm `1.00` của V1 thực chất là `raw_llm_rate=0.0` (Python tự chấm Python). Điểm `7.00` mini-gate của V2 có 5/24 ca abstain không gọi LLM (điểm thật LLM trên 8 ca tình huống chỉ đạt **`4.06/10`**). Dữ liệu Phase 4A lặp kịch bản (`idx % 4..8`), salt `#idx` lọt kiểm toán, nhiễm tiền tố `[DPO]`. |

---

## 2. BỆNH ÁN KIẾN TRÚC PHÂN MẢNH (SPLIT-BRAIN) & DEVOPS

### 2.1. Bốn máy chủ FastAPI, Xung đột cổng & Bội rác Workspace (12.69 GB)
1. **4 ứng dụng FastAPI rời rạc trong 1 repo:**
   - V1 Backend: [main.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/main.py#L35) chạy cổng `8000` ([start_all.bat](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/start_all.bat#L14)).
   - Cloud V2 Backend: [app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L204) chạy cổng `8012`, nhưng cấu hình `VLLM_BASE_URL` mặc định trỏ vào **`8000`** ([config.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/config.py#L19)) gây đụng độ cổng trực tiếp với V1.
   - Observability Console: [server.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/observability/server.py#L69) chạy cổng `8099`, chỉ đọc code V1 và hoàn toàn mù trước V2.
   - HF Space Proxy: [app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/serving/hf_space/app.py#L174) chạy cổng `7860`, không có RAG hay Guardrail.
2. **4 file SQLite với 2 schema không tương thích:**
   - `engine/data/db/law_corpus.db` và `engine/app/data/law_corpus.db` là 2 bản sao giống hệt nhau (`2,007,040` bytes) được commit cả 2 vào Git; trong khi [enrich_corpus.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/data/enrich_corpus.py#L14) chỉ sửa bản thứ nhất, còn [hardware.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/observability/collectors/hardware.py#L259) lại đọc bản thứ hai.
   - `VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db` (`1,359,872` bytes) và `sessions.db` (`32,768` bytes) bị `.gitignore` loại trừ ([.gitignore](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/.gitignore#L62)).
3. **Clone mới bị chết ngay khi khởi động:** Chạy `docker compose up` cho Cloud V2 trên máy clone mới sẽ crash ngay lập tức với lỗi `FileNotFoundError: Corpus database not found` ([fts_search.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/rag/fts_search.py#L55-L56)) hoặc Docker tự tạo thư mục rỗng đè lên mount file `.db`.
4. **Bom Context Docker 15-20+ GB & Thiếu CI/CD:** [docker-compose.yml](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/deploy/docker-compose.yml#L8-L10) đặt `context: ../..` trong khi repo **không hề có `.dockerignore`**, đẩy toàn bộ 12.69 GB GGUF/DLL/PhoBERT (cộng `.venv`, `node_modules`) vào Docker daemon. Container API chạy bằng `root` ([Dockerfile](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/deploy/Dockerfile#L18-L62)) và healthcheck chỉ ping `/health/live` giả ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L241-L243)). Không có `.github/workflows`, không có `ruff`/`mypy`/`eslint`/`vitest`.

---

## 3. BỆNH ÁN CONCURRENCY, PERSISTENCE & BẢO MẬT

1. **[P0] Chia sẻ 1 `sqlite3.Connection` không khóa qua 3 luồng OS trong Cloud V2:**
   - [fts_search.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/rag/fts_search.py#L57-L62) mở 1 kết nối `check_same_thread=False` không có `threading.Lock`. Trong khi `ThreadPoolExecutor(max_workers=2)` chạy `rag.retrieve` ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L285)), 11 route `async def` khác trên main event loop gọi thẳng `store._conn.execute(...)` ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L588-L863)), gây nguy cơ `InterfaceError`/hỏng con trỏ và treo event loop.
2. **[P0] Chặn Event Loop & Race Condition nạp Model:**
   - V1 `GET /api/v1/telemetry` ([telemetry.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/api/v1/endpoints/telemetry.py#L26-L143)) và `POST /api/v1/chat` ([model_registry.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/services/model_registry.py#L2690-L3239)) chạy PyTorch PhoBERT và `httpx.Client` đồng bộ ngay trên asyncio event loop.
   - V2 `BgeM3Encoder._ensure_loaded()` ([dense_index.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/rag/dense_index.py#L61-L70)) và `BgeRerankerV2M3._ensure_loaded()` ([reranker.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/rag/reranker.py#L36-L45)) không có lock, khiến 2 luồng đồng thời nạp trùng 8-9 GB VRAM/RAM.
   - V1 `_kill_llama_servers_across_ports` ([daemon_manager.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/services/daemon_manager.py#L738-L807)) dùng PowerShell `Stop-Process -Force` và `taskkill /F` tắt bất kỳ tiến trình `llama-server.exe` hoặc tiến trình đang nghe cổng trên máy Windows.
3. **[P0] `sessions.db` ghi-nhưng-không-đọc & Rò rỉ ngữ cảnh chéo:**
   - V2 ghi từng lượt hỏi-đáp vào `sessions.db` ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L320)), nhưng **`SessionStore.get_session_turns()` ([session_store.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/session_store.py#L148)) là dead code chưa bao giờ được gọi**, lịch sử thực tế vẫn lấy từ `req.messages` của `localStorage` ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L311)).
   - V1 mặc định `session_id = "default_session"` ([chat.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/api/v1/endpoints/chat.py#L23)), khiến mọi người dùng không truyền `session_id` bị trộn lẫn ngữ cảnh và ô nhớ thừa kế của nhau.
4. **[P0] 0% Xác thực, Remote DoS 1-Click & Lỗ hổng Quota/Validation:**
   - Ai cũng gọi được `POST /api/v1/model/stop` & `/switch` ([model.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/api/v1/endpoints/model.py#L121-L191)), xóa phiên bất kỳ (`DELETE /api/v1/chat/session/{id}`), đọc toàn bộ lịch sử agent từ `~/.hermes/state.db` trên cổng `:8099` ([server.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/observability/server.py#L122-L127)), hoặc khai thác `mask_secret_value` làm lộ 100% chuỗi bí mật 11 ký tự ([config.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/observability/config.py#L22-L29)).
   - Quota V1 ([quota_manager.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/core/quota_manager.py#L54,L124,L205-L212)) bị vượt qua bằng cách đổi `session_id` ngẫu nhiên (đồng thời gây rò rỉ bộ nhớ không giải phóng ở `active_sessions`) hoặc giả mạo header `X-Forwarded-For`. Cloud V2 hoàn toàn **không có rate-limiter**, dù khai báo header `X-RateLimit-*` ở CORS ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L219)).
   - `apply_patches` trong V2 ([inheritance_v2.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/symbolic/inheritance_v2.py#L123-L129)) kiểm tra `hasattr` thay vì `model_fields`, cho phép ghi đè phương thức `model_dump` gây HTTP 500.

---

## 4. BỆNH ÁN AI, RAG, SYMBOLIC SOLVERS & HIỆU LỰC PHÁP LÝ 2025-2026

1. **Va chạm định tuyến không dấu trong Cloud V2 ([prompts.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/prompts.py#L50-L73)):**
   - V2 bỏ dấu tiếng Việt trước khi định tuyến `AUTO`: `"gia đình"` thành `"gia dinh"`, `"quy định"` thành `"quy dinh"`, khiến `QPPL_STRUCTURE` (được kiểm tra thứ 2) **cướp luôn hầu hết câu hỏi hôn nhân gia đình và câu hỏi có cụm từ `"theo quy định của pháp luật"`** ép trả lời theo 3 bộ phận Giả định - Quy định - Chế tài.
2. **Barem Overfitting & Lỗi Bộ giải Toán/Tuổi TNHS:**
   - V1 `statutory_solver.py` dài 3.331 dòng hardcode ~25 bẫy đề thi và cả tình huống `"kim khâu lốp"` / `"đỉnh thóp đầu"` ([statutory_solver.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/services/solvers/statutory_solver.py#L3026)). `criminal_age_solver.py` ([criminal_age_solver.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/engine/app/services/solvers/criminal_age_solver.py#L38-L42)) kết tội oan trẻ 14-15 tuổi với `Điều 174, 175` (đã bị Luật 12/2017/QH14 bỏ khỏi Khoản 2 Điều 12) nhưng lại bỏ sót 9 tội danh trọng điểm (`265, 266, 286, 287, 289, 290, 299, 303, 304`).
   - V2 `symbolic_bridge.py`: Khi thử nghiệm trên toàn bộ 16 câu thừa kế của `holdout_v2.json`, parser Regex chỉ đúng **3/3 ở mini-gate (`001..003`)** nhưng **sai 11/13 (`84.6%`) ở phần còn lại (`004..016`)**: bỏ sót người hưởng di chúc thứ 3 (`004`), thế vị Điều 652 (`005`), từ chối Điều 620 (`006`), trường hợp bất xứng Điều 621 (`007`), di chúc bằng tiền (`008, 012`), thậm chí sinh ra mẹ ảo tên `'Bà ông (Mẹ)'` (`010`). Ở bài tuổi TNHS ([symbolic_bridge.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/symbolic_bridge.py#L435,L462-L463)), mặc định `art_417_applied = False` và `CrimeSeverity.SERIOUS`, dẫn đến **kết luận oan trẻ 15 tuổi giết người là KHÔNG chịu TNHS** nếu đề không ghi chú `"đặc biệt nghiêm trọng"`.
3. **CSDL Luật thiếu hụt, bị cắt cụt, tự chế và hết hiệu lực (2025-2026):**
   - **15 điều luật quan trọng bị cắt cụt `...`:** `BLHS2015_D123` (256 ký tự, mất Khoản 2-4), `BLHS2015_D173` (342 ký tự, mất Khoản 3-4 >200M/500M), `BLDS2015_D468`, `BLHS2015_D141,168-171,249-252`, `BLLD2019_D36,125`, `ND1442021_D7`.
   - **15 điều BLHS tự chế sai luật trong [supplemental_articles.json](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/data/supplemental_articles.json#L195-L313):** Không phải nguyên văn luật, chèn ghi chú `"Thuộc danh mục tội phạm tại Khoản 2 Điều 12 BLHS 2015."` và bịa khung phạt (ví dụ Điều 143 Khoản 4 ghi `"15 năm"` trái với 2-7 năm trong BLHS thật).
   - **Lỗi thời gian 2024-2026:** Vẫn đánh dấu `is_active=1` cho `Nghị định 144/2021/NĐ-CP` (hết hiệu lực 15/12/2025 bởi **Nghị định 282/2025/NĐ-CP**) và `Luật Ban hành VBQPPL 2015` (hết hiệu lực 01/04/2025 bởi **Luật 64/2025/QH15**); `Điều 353, 354` vẫn ghi án **tử hình** dù đã được **Luật 86/2025/QH15** (01/07/2025) bãi bỏ chuyển xuống tù chung thân; giáo trình vẫn dạy TAND 4 cấp và `NĐ 100/2019` thay vì hệ thống TAND 3 cấp (`Luật 34/2024/QH15`, `81/2025/QH15`) và `Luật TTATGTĐB 2024` / `NĐ 168/2024`.
4. **Đánh đổi kiến trúc Streaming & Guardrail bị đứt gãy:**
   - V1 stream xong rồi đứng màn hình 30-150 giây để chạy lại `stream=False` self-repair rồi ghi đè giao diện; V2 tắt hẳn `audit_citations_against_corpus` khỏi `/api/v1/chat` ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L29,L272-L520)), không check CJK, không kiểm tra LLM có từ chối `SYMBOLIC_ANCHOR` hay không, và tắt mặc định Neural RAG (`VIETLAW_LOAD_NEURAL_MODELS=0` ở [config.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/config.py#L46)).

---

## 5. BỆNH ÁN FRONTEND, THẨM MỸ WCAG 2.1 AA & TÍNH LINH HOẠT SỬ DỤNG

1. **5 Lỗi vỡ hợp đồng API nghiêm trọng ở Cloud V2 Frontend:**
   - `/verifiers` Guardrail tab crash `ErrorBoundary` tại [SymbolicVerifiersLab.tsx](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/views/SymbolicVerifiersLab.tsx#L682-L687) vì gọi `guardResult.guardrail.citations.map(...)` trong khi backend trả `verified_citations`/`unverified_citations`.
   - `/curriculum` Chương 4 và Chương 5 crash `ErrorBoundary` tại [CurriculumHub.tsx](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/views/CurriculumHub.tsx#L307) vì gọi `sec.legal_basis.map(...)` khi backend V2 trả `barem_sections` thiếu trường `legal_basis`.
   - Bấm vào bất kỳ viên trích dẫn nào trong chat đều mở `StatuteDrawer` **trắng bóc** do đọc `res.article` thay vì object phẳng của V2 ([StatuteDrawer.tsx](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/components/StatuteDrawer.tsx#L38-L46)).
   - Bấm *"Xem giáo trình"* luôn gặp HTTP 404 vì `/corpus/articles/{id}` chỉ query bảng `articles` ([app.py](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L720-L733)).
   - `CitationPanel` không bao giờ hiển thị và ~80% tab trong `ProvenanceInspector` bị treo `CardSkeleton` / `02 Dữ liệu (0)` / `PENDING`; `/corpus` hiển thị `BM25: NaN` ([CorpusExplorer.tsx](file:///d:/Development/DUT/ventures/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/views/CorpusExplorer.tsx#L299)).
2. **Vi phạm Design System & WCAG 2.1 AA:**
   - `tailwind.config.js` thiếu `darkMode: ["selector", '[data-theme="dark"]']`, khiến nút `<Button variant="primary">` bị lệch theme theo OS.
   - Light mode thất bại ở độ tương phản chữ thường `< 4.5:1`: `frost-warning` (`2.86:1`), `frost-success` (`3.33:1`), `frost-danger` (`4.13:1`), `frost-muted` trên `rail` (`4.43:1`).
   - Drawer X-Ray mobile (`< 768px`) dùng `<div>` thường thiếu focus trap, `role="dialog"`, `Esc`; nút xóa phiên `20x20px` & đóng toast `18x18px` nhỏ hơn chuẩn `24x24px`; 119 file font gồm cả Cyrillic/Hy Lạp dư thừa.
3. **Thiếu hụt tính linh hoạt EdTech thương mại:**
   - Mất âm thầm dữ liệu sau 15 phiên / 24 tin nhắn trong `localStorage`; không tải được `.pdf`/`.docx`/ảnh đề thi; không đổi tên/tìm kiếm/ghim phiên; không sửa tin nhắn và chạy lại tại chỗ; mất luôn nút *"Chạy lại"* khi LLM lỗi (`answer === ""`); không có chế độ cho sinh viên tự nộp bài nháp để AI chấm theo barem.

---

## 6. BỆNH ÁN QA, LỘ TRÌNH & TÍNH TRUNG THỰC DỮ LIỆU

1. **Trạng thái Lộ trình Cloud V2:** `Phase 0` có sai lệch hợp đồng (`answer_replace`, `control` chưa làm); `Phase 1-2` đứt kết nối nhiều chỗ; `Phase 3` chỉ chạy `mini-gate-24` (không chạy `C3a` hay `100` câu, `0%` Human Spot-Check `human_spotcheck_kappa: null`); **`Phase 4B` (huấn luyện Kaggle C3b/C4, xuất GGUF/AWQ, bảng 5 cấu hình) và `Phase 5` chưa hề thực hiện**.
2. **Ảo giác Điểm số & Phòng vang Dữ liệu Tổng hợp:**
   - Trên `C2_v2_mini24`, khi loại bỏ 5 câu `abstain_short_circuited` (không gọi LLM), điểm trung bình thực của Qwen-7B chỉ còn **`6.211/10`**, và trên 8 bài toán tình huống/cấu trúc cốt lõi chỉ đạt **`4.06/10` (`12.5%` Pass@7.0)**.
   - Dữ liệu Phase 4A (`4,200` SFT + `800` DPO) bị lặp kịch bản (`idx % 4..8`), `100%` `VPPL_ELEMENTS` kết luận là VPPL (0% trường hợp loại trừ TNHS như phòng vệ chính đáng/tâm thần), `80%` `QPPL_STRUCTURE` chứa mẫu câu chung chung vô nghĩa, dùng salt `#idx` làm lọt 13 cặp trùng nguyên văn Train/Val qua kiểm toán, và 100% DPO bị nhiễm tiền tố `[DPO] ` không có khi suy luận thực tế.
