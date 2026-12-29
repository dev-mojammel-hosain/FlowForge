# B07 · Sign-in and workspace shell

## Scope

D02 sign-in and session recovery, D03 workspace shell and first success. Local
Supabase server-side session, explicit return-path allowlist, FastAPI session
lifecycle, guarded Node-runtime routes, responsive rail, command shortcut,
breadcrumbs and reconnect notices. No workflow data, drafts or sample exist yet
(that is B08), so every list on the workspace is a real empty state.

Both design references were bound as `spec` under the standing written-brief
authorization; no Figma selection was invented and D01 stays the only visual
source of truth.

## Changed paths

- `apps/web/app/sign-in/*` — server page (420 px column + graphite stage, mobile
  mark and vertical form), server action, client form island, form state and the
  D02 stylesheet.
- `apps/web/app/auth/callback/route.ts` — PKCE/OTP callback with a neutral
  expired path and no echoed provider error.
- `apps/web/app/(app)/layout.tsx`, `app/(app)/actions.ts`,
  `app/(app)/workspace/page.tsx` — guarded dynamic layout, sign-out action and
  the real empty workspace.
- `apps/web/app/api/workspace/status/route.ts` — same-origin, no-store status
  projection of the authorized FastAPI read (no domain rule).
- `apps/web/src/lib/{env,api/client,auth/return-path,auth/session,supabase/server}.ts`
  — loopback-only config, typed API client, allowlist and session lifecycle.
- `apps/web/src/components/shell/*` — app shell, nav drawer, command palette,
  status island, destinations, cross-tab session signal, stylesheet.
- `apps/web/src/components/{field,icon-button}.tsx`, `icons.tsx`,
  `styles/ui.module.css` — input refs, a full-width field variant and four shell
  icons; existing behaviour unchanged.
- `apps/web/src/motion/inventory.ts` — six new entries (sign-in form, rail,
  drawer, command palette, status, breadcrumbs).
- `apps/web/app/page.tsx` — the product home redirects to the guard.
- `apps/web/tests/auth-guard.test.mjs`, `apps/web/tests/shell.spec.ts`,
  `apps/web/playwright.config.ts`, gallery baselines — the new proof and the
  regenerated baselines (the inventory table grew).
- `scripts/web/{signin-proof,secret-scan}.mjs`, `scripts/checks/registry.json`,
  `apps/web/package.json`, `package-lock.json` — five B07 checks and the pinned
  `@supabase/ssr` 0.12.7 / `@supabase/supabase-js` 2.120.1 pair.
- `docs/web-foundation.md`, `evidence/B07/` — documentation and sanitized proof.

## Commands and results

| Command | Result |
| --- | --- |
| `npm run verify -- B07` | PASS (see `evidence/B07/verification.json`) |
| `node --test apps/web/tests/auth-guard.test.mjs` | 5 passed |
| `npm run typecheck:web` | exit 0 |
| `node scripts/web/build.mjs` | compiled, `/sign-in`, `/workspace`, `/auth/callback`, `/api/workspace/status` dynamic |
| `node scripts/web/secret-scan.mjs` | 24 client files, no secret material, publishable key not bundled |
| `node scripts/web/signin-proof.mjs` | 37 Playwright tests passed, 30 browser assertions recorded, exit 0 |

## Manual evidence

- `browser.json` (30 checks): deep-link sign-in to `/workspace`, breadcrumb with
  the authorized workspace name, real empty states, rejected password with a
  focused summary and preserved email plus steady password, expired callback
  notice without the code in the URL, rail current state, one implemented
  destination, disabled New workflow, command palette contents and Escape focus
  restore, slow read without layout shift, second-tab sign-out, history back
  after logout, HttpOnly cookies with no token in cookie/storage/HTML, 390 px
  widths, mobile drawer focus restoration, reduced-motion shell.
- `live.json`: migrations applied, FastAPI live on `127.0.0.1:8013`, a synthetic
  account created and removed again, Playwright exit 0.
- `bundle-scan.json`: no service-role key or role name, no tenant database URL,
  no bearer token or private key in `apps/web/.next/static`.
- Screenshots: `signin-1440.png`, `signin-invalid-1440.png`, `signin-390.png`,
  `workspace-1440.png`, `workspace-390.png`, `workspace-drawer-390.png`,
  `workspace-reduced-1440.png`.
- Design decisions: a first sign-in opens the personal workspace through
  `POST /api/v1/workspaces` (the API still owns creation, naming and revision);
  the status island reads a same-origin projection so a slow or recovered
  connection can be observed honestly; notices are a fixed corner region so they
  never shift content; the New workflow action is disabled with its reason until
  B08 supplies drafts; planned sections are absent from the rail and command
  list rather than linked to unfinished screens.

## Known limitations and next handoff

- The expired-callback proof uses a rejected code against the real callback
  route; it does not wait for a genuine link expiry. The neutral path and cookie
  clearing are the same code path.
- A slow read is produced by delaying the same-origin status request; the shell's
  rendering path is unchanged by the delay.
- The gallery screenshot baselines were regenerated because the motion inventory
  table gained six rows. Baselines stay Chromium on this Windows host.
- Session cookie refresh during a Server Component render is deferred to the next
  mutating request (Supabase SSR limitation), so a token refreshed only inside a
  render is written on the following action.
- Next batch: B08 (draft library and resettable sample) — needs D03, already bound.
