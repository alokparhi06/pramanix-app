# Pramanix Design System

The visual language of Pramanix: **trustworthy, calm, quietly alive**. Every screen should feel
like a verified record, never a toy. Motion is used to explain change (something appeared,
something finished, something needs attention), not to decorate.

Source files:

| File | What it holds |
|---|---|
| `static/css/pramanix.css` | Tokens, base, layout, components, runner, motion, print. The single stylesheet. |
| `static/js/app.js` | Theme toggle, toasts, modals, dropdowns, HTMX CSRF, dropzones, count-up, score-ring animation. |
| `templates/components/icons.html` | SVG icon sprite (`{% icon 'name' %}`). Stroke icons, 24-unit grid, 2px stroke. |
| `templates/components/*.html` | `field.html` (form field), `score_ring.html`. |
| `apps/core/templatetags/ui.py` | `{% badge %}`, `{% icon %}`, `{% score_ring %}`, `pct`, `initials`, `to_json`, `active_nav`. |
| `templates/layouts/` | `staff.html` (sidebar shell), `auth.html` (split sign-in), `candidate.html` (top bar). |

---

## 1. Brand and colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `--brand` | `#5B5BF6` (indigo) | same | Primary actions, active nav, focus ring. **Overridden per organisation** from `org_settings.brand_color`. |
| `--accent` | `#14B8A6` (teal) | same | "Verified" moments, gradients with brand. |
| `--success` `--info` `--warning` `--danger` | green / blue / amber / red | same | Status only — never as decoration. |
| `--bg` / `--surface` / `--surface-2` / `--surface-3` | `#F6F7FB` / white / `#F1F3F9` / `#E8EBF3` | navy scale | Page, cards, wells, tracks. |
| `--text` / `--text-2` / `--text-3` | `#121527` / `#4A5068` / `#7B8199` | light scale | Body, secondary, hints. |

Derived shades use `color-mix(in oklab, …)` so a client's brand colour produces consistent
`--brand-50/100/600` automatically. Contrast: text on `--brand` is always white; keep client
colours mid-to-dark (the colour picker should warn when contrast with white < 4.5:1).

Dark mode: `data-theme="dark"` on `<html>`, chosen from localStorage or the OS. Every component
uses tokens, so no component needs dark-specific rules.

## 2. Typography

| Role | Font | Size / weight |
|---|---|---|
| Display / headings | **Manrope** 700–800, letter-spacing −0.015em | h1 1.75rem, h2 1.3rem, h3 1.05rem |
| UI / body | **Inter** 400–700 | 14.5px / 1.55 |
| Code, OTP, timer | **JetBrains Mono** | 0.9em |

Fallbacks include `Noto Sans` so Indic, Arabic and CJK scripts render well. Numbers in timers
and tables use `font-variant-numeric: tabular-nums`.

## 3. Space, radius, elevation

- Spacing scale `--s1…--s7` = 4, 8, 12, 16, 24, 32, 48 px. Use only these.
- Radius: `--r-sm` 8 (inputs, buttons), `--r` 12 (alerts, options), `--r-lg` 18 (cards), `--r-xl` 26 (hero, modals).
- Elevation: `--shadow-sm` resting cards, `--shadow` hover/raised, `--shadow-lg` menus, modals, toasts.

## 4. Layouts

- **Staff shell** (`layouts/staff.html`): 248px sidebar (brand mark = org logo or shield, grouped nav
  Hiring / Organisation, user card) + sticky blurred topbar (search, language, theme, user menu) +
  content max 1320px. Collapses to an off-canvas drawer below 960px.
- **Auth** (`layouts/auth.html`): left art panel (animated gradient blobs + grid lines + value
  statement), right form panel. Art hides on mobile.
- **Candidate** (`layouts/candidate.html`): slim top bar (brand, any-language picker, theme, account),
  centred column max 980px. Calm, fewer colours.
- **Runner** (`.runner`): top bar with timer + save state, question card + palette, footer nav.
  Coding questions switch to a two-column statement/editor layout (`.runner-body.is-coding`).

Page header pattern: `.page-head` with `h1` + one-line description on the left, primary action on the right.

## 5. Components (class reference)

| Component | Markup |
|---|---|
| Card | `.card` (`.card-tight`, `.card-flush` for tables, `.card-hover` lift, `.card-glow` gradient border), `.card-head` |
| Hero | `.hero` — brand gradient panel for dashboard greeting / result header |
| KPI tile | `.kpi > .kpi-icon .kpi-label .kpi-value[data-count] .kpi-trend` |
| Buttons | `.btn` + `.btn-primary / -accent / -danger / -ghost / -soft`, sizes `.btn-sm / -lg`, `.btn-icon`, `.btn-block`; put `<span class="spinner"></span>` inside to show busy state on submit/HTMX |
| Forms | `{% include "components/field.html" with field=form.x %}`; `.form-grid` (2 columns, `.span-2`), `.switch`, `.check`, `.segmented`, `.dropzone` (+ `.dz-files`) |
| Table | `.table-wrap > table.table`; clickable rows with `tr[data-href]` |
| Badge | `{% badge status %}` maps status → tone automatically (see `STATUS_TONES`) |
| Chips | `.chips > .chip` (`.chip-core`, `.chip-match`, `.chip-partial`, `.chip-missing`) for skills |
| Avatar | `.avatar` / `.avatar-lg` with `{{ name|initials }}` |
| Progress | `.progress > span[style=width:x%]`, `.is-indeterminate`; `.meter` rows label/bar/value |
| Score ring | `{% score_ring value size label %}` — animates from 0, tone by band thresholds |
| Timeline | `.timeline > .tl-item.sev-high|medium|low` for integrity events |
| Tabs / stepper | `.tabs > a.tab.is-active`; `.stepper > .step(.is-done/.is-current) + .step-line` |
| Alerts | `.alert.alert-info|warning|danger|success` with leading icon |
| Empty state | `.empty > .empty-icon + h3 + p + .btn` (icon floats gently) |
| Dropdown | `.dropdown > button[data-dropdown] + .dropdown-menu > .dropdown-item` |
| Modal | `<dialog class="modal">` opened by `[data-open-modal=id]`, closed by `[data-close-modal]`; `.modal-body`, `.modal-foot` |
| Toast | `window.pmxToast(msg, level)`; Django messages become toasts automatically; HTMX can trigger with `HX-Trigger: {"pmx:toast": {"message": "...", "level": "success"}}` |
| Tooltip | `data-tip="text"` |
| Copy | `[data-copy="text"]` copies and toasts |
| Confirm | `data-confirm="Are you sure?"` on forms or submit buttons |
| Code | `.code-block` (always dark) |
| Runner | `.q-card`, `.option(.is-selected) > .option-key`, `.palette > .pal-btn(.is-answered/.is-marked/.is-current)`, `.timer(.is-low)`, `.blocker(.is-on)`, `.save-state(.is-saving/.is-saved/.is-offline)`, `.cam-preview`, `.editor-wrap > .editor-bar + #monaco`, `.case-row` |

## 6. Motion

| Token | Value | Use |
|---|---|---|
| `--t-fast` | 140ms | hover, press, colour |
| `--t` | 240ms | dropdowns, tabs, toggles, modal |
| `--t-slow` | 480ms | page/section entrance, progress |
| `--ease` | `cubic-bezier(.22,1,.36,1)` | default (expo-out) |
| `--ease-spring` | `cubic-bezier(.34,1.56,.64,1)` | toggles, modal pop, toasts |

Patterns:
- **Page enter**: `<main class="animate-in">` fades up; cross-page `@view-transition` in supporting browsers.
- **Lists**: add `.stagger` to a parent — children fade up 50ms apart (capped).
- **Numbers**: `data-count="87"` counts up once on load or HTMX swap.
- **Score rings** draw from 0 to value.
- **AI work**: `.ai-glow` shimmer on cards being generated; `.progress.is-indeterminate` when progress is unknown.
- **HTMX swaps** fade in via `.htmx-added/.htmx-settling`.
- **Runner**: question card slides in (`.q-card.is-entering`); low timer pulses; blockers fade.
- `prefers-reduced-motion: reduce` disables all of it.

## 7. Language, RTL and content

- Every visible string is translatable (`{% translate %}`, `gettext`). Never concatenate translated fragments; use `blocktranslate` with variables.
- `<html dir>` flips for RTL languages (Arabic, Hebrew, Urdu, Persian). Prefer flex/grid gap over left/right margins.
- Voice: plain, short, respectful. Candidates are never accused: integrity is "a signal for HR", never "cheating".
- Dates: humanised in UI ("in 2 days"), absolute in reports and PDFs.

## 8. Accessibility checklist

Keyboard reachable everything (`:focus-visible` ring), labels on all inputs, `aria-live` toasts,
WCAG AA contrast on text, icons `aria-hidden` with text labels, runner options are real buttons/labels,
OTP inputs support paste and auto-advance, no information conveyed by colour alone (badges carry text).

## 9. Do / don't

- Do use one primary button per view. Don't use colour for decoration.
- Do show empty states with a next action. Don't show blank tables.
- Do keep cards to one idea. Don't nest cards more than one level.
- Do use `{% badge %}` for any status. Don't invent new status colours.
