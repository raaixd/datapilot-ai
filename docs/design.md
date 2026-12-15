# Design system

The web app (`web/`) is a Vite + React + TypeScript single-page app styled with Tailwind CSS v4. This page documents the decisions behind how it looks, so new screens stay consistent.

## Principles

1. **The interface is monochrome; data and state carry color.** Chrome is ink on paper (light) or paper on ink (dark). The only saturated colors on screen are chart series and status (good / warning / critical), so color always means something.
2. **Show the work.** Every answer can be expanded into the exact plan, SQL, validation and execution behind it. Nothing is hidden behind "AI magic" language.
3. **Ask, don't guess.** Clarification, refusal and out-of-scope responses are first-class states with their own presentation — not error toasts.
4. **Dense but calm.** 13–14px UI text, a 4px spacing grid, hairline borders, and generous whitespace between sections rather than within them.

## Tokens

All tokens live in [`web/src/styles/index.css`](../web/src/styles/index.css) as CSS custom properties on `:root` and `[data-theme="dark"]`, exposed to Tailwind through `@theme inline`.

| Role | Light | Dark | Used for |
|---|---|---|---|
| `bg` | `#fafaf9` | `#0b0b0c` | App background, sidebar |
| `surface` | `#ffffff` | `#131314` | Main panel, cards, popovers |
| `surface-2` / `-3` | `#f5f5f4` / `#ececea` | `#1a1a1c` / `#242427` | Hover, table headers, tracks |
| `fg` / `fg-muted` / `fg-subtle` / `fg-faint` | stone 900 → 300 | neutral 100 → 600 | Text hierarchy |
| `ink` / `ink-fg` | `#1c1917` / `#fafaf9` | inverted | Primary buttons, active tabs |
| `ring` | `#257de0` | `#4c9aef` | Focus rings, drop targets |
| `good` / `warning` / `critical` / `info` | + `*-bg` tints | | Status only — always paired with an icon and a label |

Theme is resolved before first paint by an inline script in `index.html` (no flash), then managed by `ThemeProvider` (`system` / `light` / `dark`, persisted to `localStorage`).

## Typography

- **Inter Variable** for the interface, with `cv11`, `ss01` and `ss03` enabled for a slightly more geometric, legible figure set.
- **JetBrains Mono Variable** for SQL, column names, identifiers and numeric table cells (`tabular-nums`).
- **Source Serif 4 Variable** for report headings only — reports read as documents, not dashboards.

All three are self-hosted through `@fontsource-variable/*`; the app makes no third-party font requests.

## Charts

Charts follow a fixed procedure: pick the form from the data's job, assign color by role, validate the palette, then apply mark specs.

- **Categorical comparisons** render as a horizontal bar list (`BarList`): label · bar · value. Bars are 18px, with a 4px rounded data-end and a square baseline; the value sits at the tip.
- **Time series** render as a 2px line (`TrendChart`) over a 10% area wash, with a crosshair tooltip. Multi-series trends get a legend and are capped at eight series (largest by total); the rest stay in the table.
- **Never** a dual axis, a pie chart, or a number on every point.
- Every chart has a **Table** view of the same rows, so no value is color-only.

The categorical palette is the validated eight-slot order below. It passes CVD separation and the normal-vision floor on the adjacent-pair list in both themes (checked with the data-viz palette validator against `#ffffff` and `#131314`). Four light-mode slots sit below 3:1 against white; the always-available table view and legend provide the required relief.

| Slot | Light | Dark |
|---|---|---|
| 1 | `#257de0` | `#338ced` |
| 2 | `#f47230` | `#e76624` |
| 3 | `#00b894` | `#00a888` |
| 4 | `#f2a600` | `#d28e05` |
| 5 | `#ee7fac` | `#e24d8b` |
| 6 | `#008a17` | `#0aac23` |
| 7 | `#6a4ce2` | `#9887ef` |
| 8 | `#ec4647` | `#eb6263` |

Slots are assigned in order and never cycled — a ninth series is never generated.

## Components

Primitives in `web/src/components/ui/` wrap Radix UI (dialog, dropdown, popover, tooltip, checkbox) with the tokens above. Feature code lives in `web/src/features/<area>/`. Server state is owned by TanStack Query (`web/src/lib/api/hooks.ts`); wire types in `web/src/lib/api/types.ts` mirror the Pydantic models in `app/api/schemas/` and change in the same commit.

## Motion

Short and functional: 140–220ms ease-out for entering content (`animate-rise`, `animate-pop`), no motion on exit, and everything collapses to ~0ms under `prefers-reduced-motion`.
