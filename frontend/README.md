# Blackstar terminal (frontend)

Dark, dense research terminal for Blackstar. It's built with Vite, React 19 and TypeScript, uses d3-geo and us-atlas for the 2D US map, and CesiumJS for the 3D globe, which is lazy-loaded.

## Run

```bash
cd frontend
npm install
cp .env.example .env.local   # optional: VITE_API_TOKEN, VITE_CESIUM_ION_TOKEN
npm run dev                  # http://localhost:5173 ; /api is proxied to http://127.0.0.1:8800
npm run build                # type-check + production build into dist/
```

You need the backend API running on `127.0.0.1:8800`. If it isn't running, the status bar reads `API UNREACHABLE` and every panel shows an explicit error instead of data.

## Using it

- **Command line** (top bar). Type a target or a function, then press Enter. Autocomplete draws on the backend registry. Arrow keys, Tab and Esc work in the suggestion list.
  - `CUSHING_OK <GO>` tracks and focuses an asset; storage assets open the orbital workspace.
  - `CL ORCL` tracks the instrument and runs the Oracle pipeline.
  - `GULF_COAST`, `NATGAS`, `BTC`: regions, commodities, instruments.
  - Anything else is tracked as a free-text theme and drives a news search.
  - Functions: `MAP ORB SHOCK AUD AGT CHART EXEC PROV NEWS ORCL HELP`.
- **Tracked** (left). Add or remove what you track. Clicking an item focuses the whole terminal on it: map highlight, watchlist, events, news, orbital workspace and the Oracle decision.
- **Workspace tabs** (centre):
  - MAP: 2D/3D, national infrastructure and live events.
  - ORB: satellite scenes, tank overlays, the resolution ladder and observations.
  - SHOCK: first- and second-order exposure chains.
  - AUD: the evidence graph.
  - AGT: agents and messages.
  - CHART, EXEC, PROV.
- **Oracle and Trade Thesis** (right). `RUN ORACLE` posts `/api/oracle/run` and streams stages and agent messages from SSE `/api/stream`.

## Data integrity rules

- The UI contains no data of its own. Every value comes from the API.
- Every value carries a provenance badge (`LIVE`, `DELAYED`, `CACHED` or `FIXTURE`) along with the provider, observed and fetched timestamps, and source quality. Hover a badge to see them.
- Provider failures in an API envelope's `errors` map appear as `PROVIDER UNAVAILABLE · <provider> · <detail>`.
- Loading and empty states are always explicit.
- `DEFAULT_WATCH` in `App.tsx` is only a list of ticker symbols for the ribbon when nothing is tracked. The quotes themselves still come from `/api/quotes`, and missing ones show `N/A` with the provider error.

## 3D globe (CesiumJS)

- With `VITE_CESIUM_ION_TOKEN` set, the globe uses Cesium ion world imagery and world terrain.
- Without a token, it uses the offline Natural Earth II texture bundled with CesiumJS. It makes no network imagery requests, sets the default ion token to empty, and shows a badge saying so.
- Cesium static assets are copied to `/cesiumStatic` by `vite-plugin-static-copy`, as configured in `vite.config.ts`.

## Layout

- `src/types.ts`: TypeScript mirrors of `backend/src/blackstar/schemas.py`, plus the response envelopes.
- `src/lib/api.ts`: typed API client. Sends `Authorization: Bearer $VITE_API_TOKEN` on mutating calls when it's set.
- `src/lib/hooks.ts`: `useAsync` (polling, keeps the last good data, resets on focus change).
- `src/lib/focus.ts`: works out a tracked item's scope (assets, instruments, states) from the registry.
- `src/components/*`: one file per panel.
