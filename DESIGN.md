---
name: ComPallette
description: Clinical, high-contrast subterranean safety and telemetry operations cockpit built around "The Telemetry Instrument Panel" aesthetic.
colors:
  telemetry-blue: "#1666d9"
  telemetry-blue-strong: "#0c4fac"
  clear-line-green: "#17835d"
  drift-ochre: "#b96700"
  alarm-red: "#c42a2a"
  queued-cobalt: "#2563eb"
  instrument-white: "#ffffff"
  recessed-mist: "#f7f9fc"
  deck-canvas: "#f4f6fa"
  hairline-steel: "#dce3ee"
  slate-iron: "#172033"
  gauge-slate: "#64748b"
  deep-pit-navy: "#0b121f"
  rail-slate-text: "#ccd6e8"
  blueprint-stage: "#e9eff4"
typography:
  display:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "1.85rem"
    fontWeight: 800
    lineHeight: 1.2
    letterSpacing: "-0.03em"
    fontFeature: "\"tnum\" 1"
  headline:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "1.75rem"
    fontWeight: 750
    lineHeight: 1.15
    letterSpacing: "-0.035em"
  title:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "1rem"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "-0.015em"
  body:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "-0.015em"
  label:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif"
    fontSize: "0.72rem"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "0.05em"
  mono:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "0.8125rem"
    fontWeight: 500
    lineHeight: 1.5
    letterSpacing: "0em"
rounded:
  xs: "4px"
  sm: "6px"
  input: "7px"
  md: "8px"
  lg: "12px"
  xl: "14px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  dashboard: "14px"
  base: "16px"
  lg: "20px"
  xl: "24px"
  nav-target: "44px"
components:
  button-primary:
    backgroundColor: "{colors.telemetry-blue}"
    textColor: "{colors.instrument-white}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "8px 14px"
    height: "36px"
  button-primary-hover:
    backgroundColor: "{colors.telemetry-blue-strong}"
    textColor: "{colors.instrument-white}"
  button-secondary:
    backgroundColor: "{colors.instrument-white}"
    textColor: "{colors.slate-iron}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "8px 14px"
    height: "36px"
  button-secondary-hover:
    backgroundColor: "{colors.recessed-mist}"
    textColor: "{colors.slate-iron}"
  button-danger:
    backgroundColor: "{colors.alarm-red}"
    textColor: "{colors.instrument-white}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "8px 14px"
    height: "36px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.gauge-slate}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "8px 14px"
    height: "36px"
  control-panel:
    backgroundColor: "{colors.instrument-white}"
    textColor: "{colors.slate-iron}"
    rounded: "{rounded.md}"
  control-panel-header:
    backgroundColor: "{colors.recessed-mist}"
    textColor: "{colors.slate-iron}"
    typography: "{typography.title}"
    padding: "12px 16px"
  metric-card:
    backgroundColor: "{colors.instrument-white}"
    textColor: "{colors.slate-iron}"
    typography: "{typography.display}"
    rounded: "{rounded.lg}"
    padding: "18px"
  status-badge-online:
    backgroundColor: "#ecfdf5"
    textColor: "#065f46"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  status-badge-stale:
    backgroundColor: "#fffbeb"
    textColor: "#92400e"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  status-badge-offline:
    backgroundColor: "#fef2f2"
    textColor: "#991b1b"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  status-badge-queued:
    backgroundColor: "#eff6ff"
    textColor: "#1e40af"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  status-badge-neutral:
    backgroundColor: "{colors.recessed-mist}"
    textColor: "{colors.gauge-slate}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  input-default:
    backgroundColor: "{colors.instrument-white}"
    textColor: "{colors.slate-iron}"
    typography: "{typography.body}"
    rounded: "{rounded.input}"
    padding: "8px 13.6px"
    height: "40px"
  combobox-trigger:
    backgroundColor: "{colors.instrument-white}"
    textColor: "{colors.slate-iron}"
    typography: "{typography.body}"
    rounded: "{rounded.sm}"
    padding: "6px 10px"
    height: "38px"
  nav-control:
    backgroundColor: "transparent"
    textColor: "{colors.gauge-slate}"
    typography: "{typography.body}"
    rounded: "{rounded.sm}"
    padding: "0 8px"
    height: "44px"
  nav-control-active:
    backgroundColor: "#e6effc"
    textColor: "{colors.telemetry-blue-strong}"
    typography: "{typography.body}"
    rounded: "{rounded.sm}"
    padding: "0 8px"
    height: "44px"
  emergency-banner:
    backgroundColor: "#f7e3e7"
    textColor: "{colors.slate-iron}"
    typography: "{typography.body}"
    padding: "10px 24px"
---

# Design System: ComPallette

## Overview

**Creative North Star: "The Telemetry Instrument Panel"**

ComPallette's interface is engineered for clinical, calibrated precision in subterranean and GPS-denied industrial safety operations. Whether a control-room shift supervisor is triaging an active hazard alert or a field commissioning engineer is verifying gateway link and LittleFS storage health, every border, tabular numeral, and status dot behaves like verified safety instrumentation rather than consumer software.

The visual system is disciplined, technical, and high-contrast. It explicitly rejects marketing softness, oversized whitespace, and ambiguous color-only status cues—paired with a flat-by-default surface model where 1px hairline steel boundaries and crisp tonal layering separate live telemetry, zone evidence states, and persistent operator controls without ambient shadow clutter or fabricated certainty.

**Key Characteristics:**
- **Dual-theme shift parity:** Normative Light cockpit (`.app-shell`) paired with a synchronized Dark Control-Room theme (`:root[data-theme='dark']`) for low-glare control-room monitoring.
- **Flat-by-default hairline geometry:** 1px structural borders and tonal header bands anchor resting panels; shadows appear strictly on floating overlays, drawers, popovers, and hover lift.
- **Calibrated and tactile controls:** Crisp 1px strokes, deterministic micro-press feedback (`scale(0.98)`), `44px` (`2.75rem`) minimum navigation hit targets, and immediate high-contrast `2px` focus rings.
- **Truthful status encoding:** Mandatory tabular numerals (`tnum`) across readouts and tables, paired with icon + text + color status badges that never smooth over stale, unverified, or unavailable telemetry.

## Colors

A disciplined subterranean industrial palette where Telemetry Blue commands primary wayfinding and interactive controls, while Clear-Line Green, Drift Ochre, Alarm Red, and Queued Cobalt are reserved strictly for verified operational and safety states.

### Primary
- **Telemetry Blue** (`#1666d9`): Primary action buttons, active navigation indicators, text selection tint, focus outlines, caret color, and operational trend accents inside `.app-shell`.
- **Deep Telemetry Blue** (`#0c4fac`): Hover states on primary buttons, active navigation text, and underlined directory breadcrumb links.

### Secondary
- **Clear-Line Green** (`#17835d`): Verified `CURRENT` / `CONFIRMED` zone evidence, `ONLINE` gateway and node health, backend connection verified states, and positive save feedback.
- **Drift Ochre** (`#b96700`): `STALE`, `LAST_KNOWN`, and `ESTIMATED` location evidence, delayed-retrieval warnings, dirty settings indicators, and degraded connection notices.
- **Alarm Red** (`#c42a2a`): `CRITICAL` emergency banners, `OFFLINE` / `TIMEOUT` hardware faults, destructive actions, and validation or authentication errors.
- **Queued Cobalt** (`#2563eb`): Queued control-plane commands and pending store-and-forward uplink state indicators.

### Neutral
- **Instrument White** (`#ffffff`): Primary panel, card, table frame, modal, and default input surface.
- **Recessed Mist** (`#f7f9fc`): Panel headers (`cp-panel-header`), sticky table headers, search wells, diagnostic tiles, and secondary button hover fills.
- **Deck Canvas** (`#f4f6fa`): Base cockpit backdrop behind `.app-shell` content panels.
- **Hairline Steel** (`#dce3ee`): 1px structural borders, table row dividers, and input strokes.
- **Slate Iron** (`#172033`): Primary headings, numeric KPI readouts, table values, and high-contrast body text.
- **Gauge Slate** (`#64748b`): Eyebrow metadata, secondary descriptions, axis labels, and inactive control icons.
- **Deep Pit Navy** (`#0b121f`) & **Rail Slate Text** (`#ccd6e8`): Authentication gate banner and dark navigation chrome (`#111827` sidebar variable in `.app-shell`).
- **Blueprint Stage** (`#e9eff4`): Spatial 2D/3D Digital Twin stage background (`twin.css` light `--stage`) with gridded engineering backdrop.

### Dark Control-Room Mode
When `:root[data-theme='dark']` is active for low-glare control-room shifts, `.app-shell` remaps surface, ink, and signal tokens to maintain contrast without glare:
- **Surfaces & Canvas**: `#111827` deck canvas (`:root` backdrop `#080e1a`), `#172033` panel surface (`:root` `#111a2e`), `#111a2a` muted surface (`:root` `#0a1120`), `#2b3850` hairline border (`:root` `#24344d`), `#0d1422` sidebar (`:root` `#070d18`), and `#111c2a` Digital Twin stage.
- **Ink & Signals**: `#e7edf8` primary ink (`#f1f5f9` root), `#9aa9c0` muted slate (`#94a3b8` root), `#4b91f7` / `#72a8fa` Telemetry Blue (`#3b82f6` / `#60a5fa` root), `#46c792` Clear-Line Green (`#34d399` root), `#f3aa43` Drift Ochre (`#fbbf24` root), and `#f17878` Alarm Red (`#f87171` root).
- **Pre-Shell Auth Alignment**: `:root` outside `.app-shell` (used by `AuthGate`) anchors on `#155dfc` primary, `#0f172a` ink, `#475569` muted, `#d4dde8` border, and `#f1f4f9` canvas.

### Named Rules
**The Truthful Signal Rule.** Semantic colors (Clear-Line Green, Drift Ochre, Alarm Red) are never used for decoration. Unavailable, unverified, or stale telemetry never borrows healthy green styling.
**The Paired-Evidence Rule.** Status color never acts alone; every semantic cue pairs color with an explicit uppercase label, evidence state text, or Lucide/SVG indicator icon.
**The Shift-Theme Parity Rule.** All UI styles must bind to CSS custom properties (`var(--surface)`, `var(--border)`, `var(--text)`, `var(--primary)`, `var(--success)`, `var(--warning)`, `var(--danger)`) so Light and Dark control-room modes stay synchronized.

## Typography

**Display & Body Font:** `system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`
**Label / Mono Font:** `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`

**Character:** Utilitarian native system sans-serif engineered for zero font-load latency and crisp subpixel rendering on industrial monitors, paired with strict monospace for device IDs, JSON layout editors, and diagnostic tile codes.

### Hierarchy
- **Display** (`800`, `1.85rem`, `1.2` line-height, `-0.03em` tracking, `tnum`): Large KPI metric card readouts (`metric-card strong` and fluid `clamp(1.25rem, 6cqi, 1.875rem)` dashboard metrics).
- **Headline** (`750`, `clamp(1.45rem, 2.2vw, 2rem)`, `1.15` line-height, `-0.035em` tracking): Page headers (`h1`) and `1.375rem` dashboard/auth headings.
- **Title** (`700`, `1rem`, `1.3` line-height, `-0.015em` tracking): Control panel headers (`cp-panel-title-row h2`), modal titles (`1.15rem`), and drawer titles.
- **Body** (`400`, `0.875rem`–`1rem`, `1.5` line-height, `-0.015em` tracking): Operational copy, alert descriptions, and empty-state guidance (`max-width: 62ch–680px`, `text-wrap: pretty`).
- **Label** (`700`, `0.68rem`–`0.72rem`, `1.3` line-height, `0.05em` tracking, uppercase): Eyebrows (`0.1em` tracking), table headers, metric pill labels, status badges, and severity tags.
- **Monospace** (`500`, `0.76rem`–`0.8125rem`, `1.5` line-height): Diagnostic tile values (`.tile-value.monospace`), raw topology/layout editors, and hardware identifiers.

### Named Rules
**The Tabular Telemetry Rule.** All numeric metrics, timestamps, tables, data freshness stamps, status pills, and severity badges must enforce `font-variant-numeric: tabular-nums` and `font-feature-settings: "tnum" 1`.
**The Uppercase Micro-Label Rule.** Table headers, eyebrows, metric pill labels, and severity badges use uppercase styling at `700`–`800` weight with `+0.035em` to `+0.1em` letter-spacing to separate metadata from live values.

## Layout

ComPallette operates inside a persistent responsive cockpit shell (`AppShell`) with a sticky `60px` (`3.75rem`) top `Navbar` (`--nav-header-offset` including `env(safe-area-inset-top)`) and adaptive side navigation: a `236px` (`14.75rem`) expanded sidebar on desktop (`>= 1024px`), a `72px` (`4.5rem`) collapsed icon rail on tablet (`>= 640px` and height `>= 384px`), and a `336px` (`21rem`) slide-out sheet on mobile (`< 640px`). Primary content is centered inside `.page-content` with a `1660px` max width (`1400px` in `.settings-workspace`) and `20px 24px` (`1.25rem 1.5rem`) padding, tightening to `20px 15px` below `820px`.

Key layout grids adapt cleanly across control-room monitors and field tablets:
- **Container-Query Dashboard (`.dashboard-shell`)**: Uses `@container dashboard` to scale the `.dashboard-metrics` strip from 1 column to 2 columns at `32rem` and 4 columns at `52rem`, while `.dashboard-detail-grid` splits 2-up at `44rem` and `.dashboard-analysis-grid` splits `1.4fr / 1fr` at `58rem`.
- **Master-Detail Split (`.cp-split-layout`)**: Pairs a sticky `280px–350px` master directory (`top: calc(var(--nav-header-offset) + 14px)`) with a `minmax(0, 1fr)` detail inspector, collapsing to a single stack at `980px`.
- **Digital Twin Grid (`.dt-grid`)**: Allocates `minmax(0, 1fr) minmax(320px, 368px)` between the spatial stage and telemetry inspector, collapsing to 1 column below `960px`, with an optional full-viewport stage mode (`position: fixed; inset: 0; z-index: 95`).
- **Touch & Density Discipline**: Navigation controls enforce a `44px` (`2.75rem`) minimum target height; `DataTable` defaults to `compact` row density (`0.55rem 0.85rem`, `0.84rem` text) with an operator toggle to `comfortable` (`0.85rem 1rem`, `0.90rem` text).

## Elevation & Depth

Surfaces are **flat by default**. Spatial hierarchy is communicated through crisp `1px solid` Hairline Steel borders and tonal layering—placing Instrument White (`#ffffff`) cards over Deck Canvas (`#f4f6fa`) or Recessed Mist (`#f7f9fc`) recessed headers and wells—rather than ambient card drop shadows. Shadows appear strictly to denote interactive lift, sticky chrome, or stacked overlay layers above the cockpit.

### Shadow Vocabulary
- **Subtle Panel Rest** (`box-shadow: 0 1px 2px #17203308`): Minimal grounding on legacy `.panel` containers.
- **Card & Table Frame Rest** (`box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04)`): Whisper-light boundary depth on `.metric-card` and `DataTable` frames.
- **Interactive Metric Hover** (`box-shadow: 0 8px 20px rgba(0, 0, 0, 0.08)`): Paired with `translateY(-2px)` on linked `.metric-card[href]:hover`.
- **Sticky Action Bar** (`box-shadow: 0 4px 16px rgba(0, 0, 0, 0.15)`): Separates the floating `.settings-action-bar` from scrolling form panels.
- **Navigation Floating Menu & Sheet** (`box-shadow: 0 12px 32px #080e1a30`): Dropdown menus, connection diagnostics popovers, and mobile navigation sheets.
- **Combobox & Column Popovers** (`box-shadow: 0 14px 34px rgba(8, 14, 26, 0.24)`): Floating `Combobox` option listboxes (`z-index: 10020`).
- **Slide-Over Drawer** (`box-shadow: -12px 0 36px rgba(8, 14, 26, 0.28)`): Right-anchored `460px` inspection drawer over a `rgba(8, 14, 26, 0.56)` + `blur(2px)` overlay.
- **Modal Dialog** (`box-shadow: 0 24px 60px rgba(0, 0, 0, 0.45)`): Centered confirmation/commissioning dialog (`z-index: 9999`) over a `rgba(11, 18, 37, 0.65)` + `backdrop-filter: blur(6px)` scrim.

### Named Rules
**The Flat-By-Default Rule.** Resting control panels and form sections remain shadow-free; reserve directional and ambient shadows strictly for interactive hover lift, sticky bars, popovers, drawers, and modals.

## Shapes

ComPallette uses crisp, small-radius rectangular geometry tuned for tabular clarity and mechanical instrument discipline:
- **Micro Badges & Severity Tags (`4px` / `xs`)**: Legacy `.status-pill`, `.severity-badge`, and slider value readouts.
- **Compact Controls & Telemetry Pills (`6px` / `sm`)**: `.cp-radius-sm`, `.cp-metric-pill`, `.combobox-trigger`, `.icon-button`, `.settings-nav-item`, and Twin toolbar buttons.
- **Form Inputs (`7px` / `input`)**: Standard `Input` fields and `.registry-search` wells.
- **Standard Interactive & Container Surfaces (`8px` / `md`)**: `.cp-radius-md`, `.button`, `.cp-panel`, `.dashboard-panel`, `.dashboard-metric`, `.nav-radius`, and `.settings-panel-card`.
- **Prominent Cards & Modals (`12px` / `lg`)**: `.metric-card` and `Modal` dialog containers.
- **Authentication Card (`14px` / `xl`)**: `.auth-card` standalone login container.
- **Status Pills & Indicators (`999px` / `50%`)**: `.cp-badge` live status pills use full `999px` capsule corners to separate status from rectangular metric pills, while `.cp-dot`, `.severity-dot`, and `.nav-avatar` use `50%` circles.
- **Borders & Wells**: `1px solid` Hairline Steel for active containers, `2px solid` Alarm Red bottom border on `.emergency-bar`, and `1px dashed` borders exclusively on `.empty-state` / `.cp-empty-state` and `.query-state` regions.

## Components

Controls are calibrated and tactile: crisp 1px boundaries, deterministic `scale(0.98)` press response, `INDUSTRIAL_EASE` (`cubic-bezier(0.32, 0.72, 0, 1)`) transitions (`0.15s`–`0.25s`), `60ms` list stagger (`STAGGER_EASE`), and `prefers-reduced-motion: reduce` overrides that disable transforms and infinite pulse animations.

### Buttons
- **Shape:** Compact industrial rectangle (`8px` radius), `min-height: 36px`, `padding: 8px 14px`, `0.82rem` `700` weight text with `7px` icon gap.
- **Primary:** Telemetry Blue (`#1666d9`) fill with Instrument White (`#ffffff`) text; shifts to Deep Telemetry Blue (`#0c4fac`) on hover.
- **Hover / Focus:** `2px solid` Telemetry Blue focus-visible outline (`2px`–`3px` offset) and `transform: scale(0.98)` tactile press.
- **Secondary / Danger / Ghost:** Secondary pairs Instrument White fill with `1px solid` Hairline Steel stroke (`Recessed Mist` hover); Danger uses Alarm Red fill with white text; Ghost uses transparent fill and Gauge Slate text (`Recessed Mist` hover).

### Control Panels & Cards
- **Corner Style:** `8px` (`--cp-radius-md`) for `ControlPanel` (`.cp-panel`) and `.dashboard-metric`; `12px` for standalone `.metric-card`.
- **Background:** Instrument White (`#ffffff`) body paired with a tonal `cp-panel-header` (`color-mix(in srgb, var(--surface-muted) 80%, var(--surface))`, `12px 16px` padding, `1px` bottom border).
- **Shadow Strategy:** Flat at rest (`box-shadow: none` on `.cp-panel`; minimal `0 1px 3px rgba(0, 0, 0, 0.04)` on `.metric-card`), lifting by `translateY(-2px)` with `0 8px 20px rgba(0, 0, 0, 0.08)` only on linked `.metric-card[href]:hover`.
- **Border:** `1px solid` Hairline Steel; semantic `.metric-card` variants tint the border and surface at `4%`–`45%` mix for `critical`, `warning`, and `success`.
- **Internal Padding:** `14px 16px` inside `.cp-panel-body`; `18px` inside `.metric-card`; `9px 12px` inside `.cp-metric-pill`.

### Status Badges & Chips
- **Style:** `StatusBadge` (`.cp-badge`) renders a `999px` pill with `1px` tinted border, `2px 9px` padding (`1px 7px` for `sm`), `0.72rem` `700` tabular text, and an optional `7px` `.cp-dot` (animated pulse on live `online`/`confirmed` states). Legacy `.status-pill` uses `4px` radius, `4px 6px` padding, `0.65rem` uppercase `780` weight.
- **State:** Distinct light/dark tinted tokens for `online`/`confirmed`, `stale`/`warning`, `timeout`/`offline`/`critical`, `queued`, and `neutral`.

### Inputs & Fields
- **Style:** `Input` uses `40px` (`md`) height (`34px` `sm`, `48px` `lg`), `7px` radius (`0` with `2px` bottom stroke for `underline`), `1px solid` Hairline Steel border, and Instrument White background (`Recessed Mist` for `filled`). `Combobox` triggers use `38px` height and `6px` radius with an inline live `.cp-status-dot`.
- **Focus:** `0 0 0 2px color-mix(in srgb, var(--primary) 28%, transparent)` focus ring on `Input` (`3px` at `18%` on `.auth-card input`); `2px solid` Telemetry Blue outline on `Combobox` triggers, `.segmented` controls, and `.toggle-switch` sliders.
- **Error / Disabled:** `has-error` switches stroke to Alarm Red (`#c42a2a`) and wires `aria-invalid="true"`; disabled controls drop to `0.56` opacity with `not-allowed` cursor.

### Navigation
- **Style, typography, default/hover/active states, mobile treatment:** Sticky `3.75rem` `Navbar` with `2rem` Telemetry Blue brand mark, inline `SiteSelector`, global search modal (`GlobalSearch`), live `BackendConnection` diagnostics popover, `IncidentLink` unread alert badge (`99+` cap or `!` warning badge when count is unverified), and `AccountMenu` theme toggle. Desktop `AppSidebar` (`14.75rem`) and tablet rail (`4.5rem`) highlight active routes with `.nav-selection` (`1px` tinted border + `11%` primary tint) and `700` weight; mobile (`< 640px`) opens a `21rem` left `NavigationDialog` sheet over a `#080e1a92` backdrop.

### Data Tables
- **Style & Density:** `DataTable` renders inside a `10px` radius `1px` bordered frame (`maxHeight: 72vh`) with sticky `Recessed Mist` uppercase headers (`0.72rem`, `700` weight, `0.05em` tracking), tabular numerals, a `Compact` / `Comfortable` density toggle (defaulting to `compact`), a column visibility popover, and a tinted floating bulk-action bar (`10%` Telemetry Blue mix).

### Emergency Banner & Overlays
- **Emergency Banner (`.emergency-bar`):** Sticky top hazard strip (`z-index: 100`) with `14%` Alarm Red tint, `2px solid` Alarm Red bottom border, uppercase `CRITICAL`/`WARNING` `.severity-badge`, incident summary, and immediate keyboard-accessible `Acknowledge` / `Resolve` buttons.
- **Modal & SlideOverDrawer:** Accessible focus-trapped overlays (`Modal` centered up to `520px` with `12px` radius; `SlideOverDrawer` right-docked at `460px` width) with Escape dismissal and automatic focus restoration.

## Do's and Don'ts

### Do:
- **Do** bind every surface, border, ink, and signal color to CSS custom properties (`--surface`, `--border`, `--text`, `--primary`, `--success`, `--warning`, `--danger`) so Light and Dark control-room themes remain synchronized.
- **Do** enforce `font-variant-numeric: tabular-nums` and `font-feature-settings: "tnum" 1` on every KPI metric, sensor reading, table cell, timestamp, and status pill.
- **Do** pair every status color with an explicit text label, evidence state (`CURRENT`, `STALE`, `LAST_KNOWN`, `UNKNOWN`), or icon so status never depends on color alone.
- **Do** maintain a minimum `44px` (`2.75rem`) hit target on navigation controls and preserve `2px` high-contrast `:focus-visible` outlines across all interactive elements.
- **Do** honor `prefers-reduced-motion: reduce` by disabling infinite dot pulses, shimmer sweeps, and scale/translate transitions.
- **Do** preserve `62ch–680px` max line measure and `text-wrap: pretty` on explanatory prose so operational guidance stays scannable and never cramped.

### Don't:
- **Don't** add wide ambient drop shadows to resting panels or cards that already carry `1px` structural borders.
- **Don't** use Clear-Line Green, Drift Ochre, Alarm Red, or decorative gradients/glassmorphism outside live semantic safety states and modal scrims.
- **Don't** mask stale, unverified, or unavailable telemetry with healthy green styling or fabricated placeholder values.
- **Don't** drop explanatory prose below `0.875rem` (`14px`)—or `1rem` (`16px`) for primary standalone copy—or introduce consumer-style oversized hero whitespace inside operational views.
