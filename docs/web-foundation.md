# Web foundation · B06–B07

The D01 design foundation lives in `apps/web`: Next.js App Router on the Node
runtime, strict TypeScript, local variable fonts, semantic tokens, accessible
primitives, a development-only component gallery and a shared motion inventory
that the browser proof checks against the running UI. B07 adds the signed-in
surface: sign-in, auth callback, sign-out and the guarded workspace shell.

## Design source

- Figma selection: `01 • Foundations`, file `9e5UpevhWeBEb7WKp9DHZ1`, node
  `2:91`, inspected read-only (metadata, variables, screenshot; no keyframe
  motion data exists, so the drawn reduced variants are the source).
- Layout context: 1440 × 960 primary composition, 232 px library index, 56 px
  header and the 390 × 844 narrow composition.

## Tokens

`src/styles/tokens.css` mirrors every D01 variable. A CSS custom property cannot
contain `/`, so only the group separator becomes a dash: `intent/primary` →
`--intent-primary`. Names and values otherwise stay exact, and
`tests/tokens.test.mjs` fails on any missing, changed or extra colour.

- Intent, text, surface, border and focus palettes.
- 4 px spacing from `--spacing-0` to `--spacing-40`.
- Radius 8/14, header 56, touch target 44.
- Type ramp Display 32/40, Title 24/32, Heading 18/26, Body 15/22, Label 13/18
  and Mono 13/18 (tabular figures for values).
- Motion tiers 120 ms control, 180 ms state, 240 ms panel with shorter exits.

Fonts are local WOFF2 files (`src/fonts`, copied from the pinned `@fontsource`
packages) loaded with `next/font/local`, so there is no network font fetch and
no invisible SSR text.

## Primitives

`src/components`: button, field, icon button, checkbox, tabs, table row,
evidence chip, tooltip, toast, confirmation dialog, progress, status pill,
skeleton, library index item and dropdown. Each draws its default, hover, press,
focus, disabled, loading, error, selected and open states from the D01 tokens;
targets stay at least 44 px; focus rings are 2 px.

Motion primitives live in `src/motion`: `MotionProvider`
(`MotionConfig reducedMotion="user"`), `TextTransition` (reserved-space
crossfade), `Presence` (dialog/toast entry and exit) and `StatusValue`
(immediate value plus one brief highlight).

## Motion inventory

`src/motion/inventory.ts` is the single source for every component and text
role: trigger, from/to values, tier, easing, reduced equivalent and the browser
test that observes it. The gallery renders the table; `tests/inventory.test.mjs`
fails when a component file or D01 text role has no entry, when a duration leaves
its tier, or when a reduced fallback is missing.

## Gallery and proof

```powershell
npm run dev:web        # next dev on 127.0.0.1:3000
npm run build:web      # production build gate
npm run typecheck:web  # strict check including the browser tests
npm run test:web       # Playwright: gallery, a11y, motion, evidence
```

The gallery is `GET /gallery` in development only; a production build answers
404. It shows every primitive with real focus and error states, a live
reduced-motion switch, the motion inventory table and the light/dark surface
comparison. `apps/web/tests` holds the Playwright specs:

- `gallery.spec.ts` — hydration, screenshots (1440 light, dark section, 390),
  keyboard, touch, tabs, rows, dropdown, progress, chips and pills.
- `a11y.spec.ts` — axe (serious/critical), tooltip by keyboard, dialog focus
  trap/restore, focus visibility, 390 and 720 (200% zoom at 1440) reflow.
- `motion.spec.ts` — grouped reveal, changed labels, immediate values, toast
  presence, reduced-motion suppression and a reduced-context hydration check.
- `evidence.spec.ts` — writes sanitized screenshots and `motion-trace.json` to
  `evidence/B06/`.

Screenshot baselines are stored beside the tests (platform-suffixed); regenerate
deliberately with `--update-snapshots` only when the design changes.

## Limitations

- The gallery is a development instrument, not a product route; product screens
  arrive in later batches.
- Baselines are Chromium on this Windows host; another platform needs its own
  baseline set.
- 200% zoom is approximated by the 720 px effective viewport that zoom produces
  at 1440; no browser zoom API is used.

## Signed-in surface · B07

Routes (all on the Node runtime):

| Route | Rendering | Purpose |
| --- | --- | --- |
| `/` | dynamic redirect | signed in → `/workspace`, otherwise `/sign-in` |
| `/sign-in` | dynamic | D02 sign-in, server action through local Supabase |
| `/auth/callback` | route handler | PKCE/OTP exchange; any failure lands on `/sign-in?error=callback_expired` |
| `/workspace` | dynamic, guarded | D03 shell and the real empty workspace |
| `/api/workspace/status` | route handler, no-store | same-origin status projection for the shell island |

### Session pattern

- `@supabase/ssr` `createServerClient` with `cookies()`; cookies are `HttpOnly`,
  `SameSite=Lax`, path `/`. No token is readable from client JavaScript, and none
  is stored in `localStorage` or `sessionStorage`.
- `requireIdentity()` verifies the session with Supabase on the server before the
  guarded layout renders. Missing, expired or tampered cookies redirect to
  `/sign-in` with an allowlisted destination.
- `openApplicationSession()` and `revokeApplicationSession()` move the FastAPI
  session through `/api/v1/session/open` and `/revoke`, so sign-in and sign-out
  keep the server-side replay fence.
- First sign-in calls `POST /api/v1/workspaces` once; the API still owns creation,
  naming, timezone validation and the revision.
- `safeReturnPath()` accepts only `/workspace…`; schemes, protocol-relative
  hosts, userinfo, control characters, encoded separators and traversal segments
  fall back to `/workspace`.
- Sign-out writes a timestamped marker to `localStorage` (`flowforge.session`, no
  identity). Other tabs drop their cached render and leave the guarded route.
  `pageshow` with `persisted` re-verifies after history restore.

### Environment

`NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` come from
`npm run services:status` (the publishable pair). `FF_WEB_API_BASE_URL` is
server-only and defaults to `http://127.0.0.1:8000`. The service-role key and the
database URL are never read by the web app; `scripts/web/secret-scan.mjs` fails
if either reaches `apps/web/.next/static`.

### Shell behaviour

- Rail lists only implemented destinations, marks the current one and collapses
  into a focus-restoring drawer below 1024 px.
- Command palette (`Ctrl`/`Cmd`+`K` or the Search button) filters the same list;
  a query with no implemented match says so.
- Notices are a fixed corner region: refreshing, offline, unavailable with Retry.
  They never shift content and never claim progress.
- New workflow is disabled with its reason until B08 supplies drafts. No activity
  counts are shown anywhere.

### Proof

`scripts/web/signin-proof.mjs` creates a synthetic local account, starts FastAPI
on `127.0.0.1:8013`, runs the Playwright suite through the real form and removes
the account again. Evidence: `evidence/B07/{live,browser,bundle-scan}.json` and
seven screenshots. `npm run verify -- B07` registers the five checks.

- No component required a new design link; all families come from D01.
