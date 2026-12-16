# Plan: Build frontend on GitHub Actions, download, install into `.dodaios`

## Goal
Build the desktop-app frontend on GitHub Actions (which has ~14GB RAM, so the 8GB heap build fits), download the built `dist`, and install it into the running installed app at `/home/creeksonjoseph/.dodaios/dodaios/ui/web/dist/` so the desktop shell picks it up via `bundleWatch` without a restart.

## Why
Local `npm run build` = `tsc -b && node --max-old-space-size=6144 vite build` hogs the user's 16GB machine. GitHub Actions `ubuntu-latest` runner suits this build.

## Confirmed context
- Installed app is a repo copy at `/home/creeksonjoseph/.dodaios/` (not `.dodaios` under the workspace root — that does not exist).
- Installed frontend source: `.dodaios/dodaios/ui/web/frontend/` — has `node_modules/` and a previous `dist/` + `tsconfig.tsbuildinfo`, so it was built before.
- Desktop app serves `.dodaios/dodaios/ui/web/dist/` and `bundleWatch` reloads the window when the bundle changes (`docs/.../spa_build.py` comment: "a rebuilt bundle is picked up by the window itself").
- Existing workflow `.github/workflows/frontend-build.yml` runs on `push` to `main` and `workflow_dispatch`, uploads artifact `frontend-dist` (7-day retention), uses `NODE_OPTIONS: --max-old-space-size=8192`.
- **Bug found by cross-checking**: workflow uploads path `dodaios/dist`, but `vite build` uses `--outDir ../dist` from `dodaios/ui/web/frontend/` → real output is `dodaios/ui/web/dist/`. The artifact path is wrong and would upload nothing. Must fix to `dodaios/ui/web/dist`.

## Plan (ordered)
1. Fix `frontend-build.yml` upload path: `dodaios/dist` → `dodaios/ui/web/dist`.
2. Commit + push the workflow fix to `main` — auto-triggers `frontend-build.yml` (confirmed by user).
3. Wait for the `frontend-dist` artifact to appear (7-day retention).
4. Download the artifact zip and extract it.
5. Back up the installed app's current `.dodaios/dodaios/ui/web/dist/` (rename to `dist.bak.<ts>`).
6. Extract the downloaded `dist/` into `.dodaios/dodaios/ui/web/dist/` so `index.html` + `assets/` land there.
7. Validate: `dist/index.html` exists and every `/assets/...` reference it points to is present on disk (mirrors `spa_build.build_is_complete`).
8. Reload/refresh the installed app window so `bundleWatch` loads the new bundle (or wait for the watchdog poll).
9. (Optional) Remove the empty `.frontend-build-*` leftover staging dirs in `.dodaios/dodaios/ui/web/`.

## Verification
- `dist/index.html` present.
- All `/assets/*.js|*.css` refs in `index.html` resolve to files under `dist/assets/`.
- App window reloads into the new build (no blank/trap page).

## Rollback
- Restore `.dodaios/dodaios/ui/web/dist.bak.<ts>` → `dist/` and reload the window.

## Resolved decisions (from user)
A) Push the workflow fix to `main` — auto-builds on push (no manual dispatch).
B) Extraction target: `.dodaios/dodaios/ui/web/dist/` (the installed app's served dist).
C) `.dodaios` installed app is built from the main Velma repo source; local changes are mostly backend (e.g. agent "beryl" not deleted after wakeup).

## Backend-safety conclusion (verified by code inspection)
- The frontend `dist/` is purely static assets (`index.html` + `assets/`). It is served by the backend server (not the Vite dev proxy in production).
- Backend changes live in `dodaios/` Python code and `data/`. Swapping `dist/` touches neither.
- Therefore replacing the installed app's `dist/` is SAFE for backend tweaks (beryl agent, etc.). No backend code or data is modified.
- The dev-mode `proxy` target (`http://127.0.0.1:47821`) only applies to `vite` dev server, not the production `dist`, so it is irrelevant here.
