# VietLaw EdTech Enterprise

Nền tảng EdTech Luật Việt Nam chuẩn Doanh nghiệp (Ôn thi Pháp luật Đại cương, Cử nhân Luật, Công chức) trên kiến trúc **Async FastAPI + PostgreSQL (`pgvector` HNSW + `tsvector` GIN) + Redis + React 18 Contract-First WCAG 2.1 AA**.

---

## Kiến trúc 5 Giai đoạn (Waves 1-5)

- **Wave 1 — Core Foundation:** PostgreSQL 16/18 (`pgvector`, `tsvector`), Alembic (`0001`), JWT RBAC (`STUDENT`, `LECTURER`, `ADMIN`) + Refresh Rotation Redis `GETDEL`, CSDL Luật 2025-2026 cấp `Điều -> Khoản -> Điểm` (`17` văn bản, `263` điều, `998` khoản/điểm, `71` đơn vị giáo trình) & Hybrid RRF Search có lọc hiệu lực thời gian (`ACTIVE` / `SUPERSEDED` / `REPEALED`).
- **Wave 2 — AI Gateway & Neuro-Symbolic Solvers:** Pluggable LLM Gateway (OpenAI, Gemini, OpenRouter, vLLM, `llama.cpp`, Deterministic Offline Fallback), Stateful `<think>` FSM, Bộ giải tất định `Fraction` (Thừa kế BLDS 2015 Hàng 1-2-3 + Điều 644/652 & Tuổi TNHS Điều 12/417 BLTTHS), 3 Chế độ Học tập, Streaming SSE Guardrail `< 10ms`, Quản lý Phiên PostgreSQL (`0002`) & Bóc tách Đề thi (`.pdf`, `.docx`, `.txt`, `.md`).
- **Wave 3 — Enterprise Frontend & WCAG 2.1 AA:** React 18 + TypeScript Strict sinh kiểu tự động từ OpenAPI (`openapi-typescript`), Dual-Theme (`Academic Editorial Warm Light` / `Nordic Frost Matte Dark`), Radix Primitives, `0` lỗi `@axe-core/playwright` trên Desktop (`1440x900`) & Mobile (`390x844`).
- **Wave 4 — Load, AI Holdout & OWASP API Top 10:** Triệt tiêu rò rỉ kết nối `asyncpg` trong Streaming SSE (`PreparedStreamTurn` + `session_factory`), Lua Rate Limit nguyên tử, chống Zip-Bomb, kiểm định Holdout Cổng G5 (`33/33` PASS) & kiểm thử tải Locust.
- **Wave 5 — CI/CD, Observability & Production Ops:** Đóng gói Production Containers (`backend_entrypoint.sh`, Nginx Security Headers), GitHub Actions 5 Cổng (`.github/workflows/ci.yml`), OpenTelemetry + `X-Request-ID` + Structured JSON Logging + `/api/v1/admin/telemetry/status`, và bộ kịch bản Backup/Restore DR (`infra/ops/`).

---

## Khởi chạy Nhanh

### 1. Chế độ Phát triển Cục bộ (WSL2 PostgreSQL 18 + Redis + `.venv`)
1. Sao chép `.env.example` thành `.env` và `.env.test`, điền các biến bí mật (`POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `JWT_SECRET_KEY >= 32` ký tự).
2. Khởi chạy PostgreSQL (`:5433`) và Redis (`:6380`) trên WSL2:
   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File infra\wsl\start_wsl_services.ps1
   ```
3. Chạy Migration và Seed dữ liệu gốc:
   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -m alembic upgrade head
   ..\.venv\Scripts\python.exe -m app.cli.seed_database
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
4. Khởi chạy Frontend (terminal thứ hai):
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

### 2. Chế độ Production Docker Compose
1. Cấu hình đầy đủ `.env` (tất cả mật khẩu `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `JWT_SECRET_KEY` đều bắt buộc, không có giá trị mặc định trong Compose).
2. Kiểm tra cấu hình và khởi chạy:
   ```sh
   docker compose config --quiet
   docker compose up -d --build
   ```
3. Truy cập Web App tại `http://127.0.0.1:${FRONTEND_HOST_PORT:-5173}` và kiểm tra sẵn sàng API tại `/api/v1/health/ready`.

---

## Chạy Bộ Kiểm định 5 Cổng QA (G1..G5)

```powershell
# G1: Hygiene, AST, Ruff, Mypy, OpenAPI Parity, TypeScript, Vite & Anti-Slop
.\.venv\Scripts\python.exe infra\ci\verify_repo_hygiene.py
cd backend
..\.venv\Scripts\python.exe -m ruff check app tests benchmarks
..\.venv\Scripts\python.exe -m mypy app
..\.venv\Scripts\python.exe -m app.cli.export_openapi
cd ..\frontend
npm run generate:api
npx tsc --noEmit
npm run lint
npm run build
npm run audit:antislop

# G2 & G3 & G5: Migration, Full Pytest (0 SAWarning) & Gate G5 Holdout
cd ..\backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m pytest tests -v --tb=short -W error::sqlalchemy.exc.SAWarning -W error::pytest.PytestUnraisableExceptionWarning
..\.venv\Scripts\python.exe -m benchmarks.run_gate_g5_eval

# G4: Playwright E2E + Axe WCAG 2.1 AA
cd ..\frontend
npx playwright test
```

---

## Tài liệu Kiến trúc & Vận hành

- [01_POST_ACQUISITION_AUDIT_REPORT.md](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/docs/01_POST_ACQUISITION_AUDIT_REPORT.md) — Báo cáo Khám bệnh Kiến trúc & Pháp lý ban đầu
- [02_MASTER_BLUEPRINT_AND_QA_PLAN.md](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/docs/02_MASTER_BLUEPRINT_AND_QA_PLAN.md) — Bản thiết kế Tổng thể & Kế hoạch 5 Cổng QA
- [03_WAVE4_LOAD_SECURITY_AND_EVAL_REPORT.md](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/docs/03_WAVE4_LOAD_SECURITY_AND_EVAL_REPORT.md) — Báo cáo Kiểm định Chịu tải, Bảo mật OWASP & Gate G5
- [04_PRODUCTION_OPS_RUNBOOK_AND_DR.md](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/docs/04_PRODUCTION_OPS_RUNBOOK_AND_DR.md) — Sổ tay Vận hành Sản xuất & Diễn tập Sao lưu/Phục hồi DR
- [05_WAVE5_RELEASE_CANDIDATE_REPORT.md](file:///d:/Development/DUT/ventures/VietLaw_EdTech_Enterprise/docs/05_WAVE5_RELEASE_CANDIDATE_REPORT.md) — Báo cáo Nghiệm thu Wave 5 & Quản trị Phát hành `v1.0.0`
