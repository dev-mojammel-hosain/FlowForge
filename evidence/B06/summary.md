# B06 · Node and React design foundation

## Scope

D01 semantic tokens, local variable fonts, accessible primitives, shared motion
primitives, a development-only component gallery and browser proof. No product
routes.

## Changed paths

- `apps/web` — Next.js 16 App Router on the Node runtime (`app/layout.tsx`,
  `app/page.tsx`, `app/gallery/*`), strict `tsconfig.json`, `next.config.ts`,
  local fonts in `src/fonts/`.
- `apps/web/src/styles/tokens.css` — every D01 variable (slash → dash only),
  type ramp, 4 px spacing, radii, sizes and motion tiers with reduced overrides.
- `apps/web/src/components/*` — button, field, icon button, checkbox, tabs,
  table row, evidence chip, tooltip, toast, confirmation dialog, progress,
  status pill, skeleton, library index item, dropdown, icons.
- `apps/web/src/motion/*` — `MotionProvider` (`MotionConfig reducedMotion="user"`),
  `TextTransition`, `Presence`, `StatusValue`, and the 24-entry `inventory.ts`.
- `apps/web/tests/*`, `apps/web/playwright.config.ts` — gallery, accessibility,
  motion and evidence specs plus three screenshot baselines.
- `scripts/web/build.mjs`, `scripts/web/run-e2e.mjs`,
  `scripts/checks/registry.json` — B06 checks.
- `package.json`, `apps/web/package.json`, `.gitignore` — pinned Next 16.5.3,
  React 19.3.1, motion 15.0.3, Playwright 1.66.0, axe 4.14.1, font packages;
  dev/build/typecheck/test scripts; ignored test artifacts.
- `docs/web-foundation.md`, `README.md` — foundation and proof documentation.
- `evidence/B06/` — screenshots, motion trace and this handoff.

## Commands and results

| Command | Result |
| --- | --- |
| `npm run verify -- B06` | PASS run=987647008184d977, 4 checks, 12 counted tests, 0 skipped |
| `node --test apps/web/tests/*.test.mjs` | 12 passed (tokens + inventory) |
| `npm run typecheck:web` | exit 0 |
| `npm run typecheck` (root) | exit 0 |
| `npm run build:web` | production build compiled, 3 routes |
| Playwright (`npm run test:web`) | 24 passed |
| `npm test` | 84 passed (72 existing + 12 web) |

## Manual evidence

- D01 selection `2:91` was inspected read-only: metadata, variable definitions and
  a 1600 px screenshot. No keyframe motion data exists, so the drawn reduced
  variants plus the printed MOTION contract are the source.
- Tokens: all 23 colours match exactly (unit test rejects extra/missing values),
  the full type ramp, spacing 0–40, radius 8/14, header 56 and touch 44 are
  present; motion tiers are 120/180/240 ms with 1 ms reduced overrides.
- Gallery screenshots (`evidence/B06/`):
  - `gallery-light-1440.png` — full gallery at the primary width.
  - `gallery-dark-chips.png` — evidence chips on `surface/media`.
  - `gallery-light-390.png` — narrow composition, no sideways scroll.
  - `gallery-reduced-1440.png` — reduced variants, static skeleton.
- Timing trace (`motion-trace.json`): label transition measured at 120 ms, toast
  presence at 240 ms, one shared tab indicator present (Motion layout projection;
  declared 180 ms), reduced sequence at 1 ms or less.
- Browser checks: no hydration errors or invisible SSR text (normal and reduced
  contexts), axe reports no serious/critical violations on light or dark
  surfaces, focus ring 2 px, 44 px targets, dialog focus trap and restore,
  tooltip by keyboard, dropdown arrows/Enter/Escape, keyed row selection, real
  progress values, touch taps at 390 and 720 px (200% zoom at 1440) reflow.
- Design decisions: only the `/` in variable names becomes `-`; local WOFF2
  fonts from the pinned @fontsource packages avoid network fetches; the gallery
  is 404 in production; the preference is applied after mount so SSR and the
  first client render agree; an explicit Tab trap was added because headless
  Chromium did not cycle focus reliably; wide tables scroll inside a container
  at narrow widths. No new design link was created.

## Known limitations and next handoff

- Screenshot baselines are Chromium on this Windows host; another platform needs
  its own baselines. WebKit and Firefox are not covered yet.
- 200% zoom is proven through the equivalent 720 px viewport, not a browser zoom
  API.
- The gallery is a development instrument, not a product screen; product routes
  and the 232 px index/app shell composition are used only as gallery context.
- The browser check starts `next dev`; the production build is a separate check.
- Next batch: B07.

## Evidence files

- `evidence/B06/verification.json` — run-bound report (token 987647008184d977).
- `evidence/B06/gallery-*.png` — sanitized light, dark, narrow and reduced views.
- `evidence/B06/motion-trace.json` — sanitized animation timings.
