# DESIGN.md - VietLaw EdTech Enterprise

## 1. Aesthetic Direction & Dual Theme (WCAG 2.1 AA Enforced)
- **End-User Web App (`frontend/`, Wave 3):** Default **`Academic Editorial Warm Light`** (`#FAFAF9` canvas, `#F5F5F4` rail, `#FFFFFF` elevated surface, `#E7E5E4` hairline border, `#18181B` primary ink, `#52525B` secondary ink, `#4B5563` muted ink passing `>= 4.5:1` on `#F5F5F4`, `#1D4ED8` legal accent). Toggleable **`Nordic Frost Matte Dark`** (`[data-theme="dark"]` with Tailwind `darkMode: ["selector", '[data-theme="dark"]']`, `#121214` / `#1E1E24`, `#38BDF8` accent).
- **Accessible Semantic Tokens (`>= 4.5:1` on tinted pill backgrounds in Light mode):**
  - `success`: `#047857` (Light) / `#34D399` (Dark)
  - `warning`: `#B45309` (Light) / `#FBBF24` (Dark)
  - `danger`: `#B91C1C` (Light) / `#F87171` (Dark)
- **Single Source of Truth:** All colors, typography scales, radii, and spacing live in `frontend/tokens.json` and CSS custom properties. Hardcoded hex codes inside `.tsx` components are prohibited.

## 2. Typography & Shape Language
- **Offline Fonts:** `Inter` (`latin` + `vietnamese` subsets) for UI/tables/navigation, `Source Serif 4` for statutory prose and legal solutions, `JetBrains Mono` for AST outputs, scores, and financial breakdowns.
- **Minimum UI Micro-Text:** Minimum `12px` (`text-xs`) for Vietnamese diacritic legibility.

## 3. Anti-Slop Rules & Accessibility
- Zero decorative emojis, zero rainbow/neon gradients, zero glassmorphism on reading surfaces, zero fake KPI cards.
- Functional `1.5px` stroke icons (`lucide-react`, 16-20px) only.
- 100% Radix primitives (`Dialog`, `Tabs`, `Select`, `AlertDialog`) for modals, mobile drawers, tabs, and confirmation prompts.
- Every dynamic view implements all 4 boundary states (`Loading Skeleton`, `Empty + CTA`, `Error + Retry`, `Overflow`) and passes `axe-core` WCAG 2.1 AA (`1440x900` and `390x844`, Light and Dark, `0` console errors).
