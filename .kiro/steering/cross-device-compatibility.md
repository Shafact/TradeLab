# TradeLab — Cross-Device Compatibility

This project is used on multiple machines (Windows + macOS, Chrome + Safari) and served to other devices via Tailscale. Every feature must render and behave consistently across those targets. This file is an always-included steering guide that spells out the gotchas I keep hitting.

## Hard Rules

- Every feature must be tested or at least reasoned about on both **Windows Chrome** and **macOS Chrome** before it ships.
- When a cross-platform bug surfaces, fix the root cause — never paper over it with a user-agent sniff.
- New CSS and SVG must pass the checklist below. Include the relevant checklist item as an inline comment next to any code that is sensitive to it (e.g. `// cross-device: SVG fill must be hex, not var()`).

## SVG Rules (the #1 gotcha so far)

- **Never use `var(--foo)` inside SVG presentation attributes** like `fill=`, `stroke=`, `color=`, `stop-color=`. SVG 1.1 attributes are not CSS; `var()` resolves to garbage on some Chrome builds (Windows may be lenient, macOS is strict).
- Use hex literals directly in SVG attributes (e.g. `fill="#16a34a"`). Keep a small color constants block at the top of any SVG-building function that mirrors `:root`.
- If the SVG is built from a JS string, resolve CSS vars once via `getComputedStyle(document.documentElement).getPropertyValue('--green').trim()` at module-init time, or just inline the hex — the latter is simpler and safer.
- SVG `<text>` without an explicit `fill=` attribute inherits `currentColor` in some engines and becomes invisible in others. Always set `fill=` on `<text>`.

## CSS Rules

- **Never layer two `margin-left:auto` flex children in the same flex container** and expect a specific result — Chromium and WebKit divide the leftover space differently. If the intent is "push X to the right, keep everything else left-aligned," use exactly one `margin-left:auto` on the element that should end up rightmost, or add a `flex:1 1 auto` spacer div.
- When introducing a new flex child, scope any `margin-left:auto`, `flex-grow`, or `align-self` to the specific container class so it doesn't leak into future layouts that reuse the same element.
- Prefer `gap:` on flex/grid containers over per-child `margin`. `gap` is more predictable cross-browser.
- When testing hold / action card layouts, verify both wide (1440px+) and narrow (<720px) viewports.

## Scripts

- Shell (`.sh`) scripts are for macOS/Linux; PowerShell (`.ps1`) scripts are for Windows. They must stay in sync — if one gets a new flag, the other gets it the same run.
- Avoid invoking platform-specific tools (`open`, `start`, `pbcopy`, `clip.exe`) without a cross-platform fallback.

## Verification Checklist (apply to every UI-touching commit)

1. Open the changed screen on **Windows Chrome** — verify layout and any SVG.
2. Open the changed screen on **macOS Chrome** — verify the same.
3. Hard-refresh (**Ctrl+Shift+R** / **Cmd+Shift+R**) to bypass cached HTML.
4. If anything diverges, root-cause it against the SVG/CSS rules above before committing.

## Known-broken patterns to grep for before merging

Run these before any UI commit:

```
grep -n 'fill="var('   dashboard.html
grep -n 'stroke="var(' dashboard.html
```

Both should return zero matches.
