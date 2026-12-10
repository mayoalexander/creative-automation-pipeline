---
name: build-team-dashboard
description: Build a team's own dashboard or tool (a regional board, an approvals queue, a legal view) from the @creative-kit/ui components over the creative-kit API. Use when someone asks for "a dashboard for <team>", "a view of <market>", or any new screen over campaign data.
---

# Build a team dashboard

Teams own their layout. They do not own the parts, the data or the rules:

| Layer | Comes from | Owned by |
|---|---|---|
| Components + design tokens | `packages/creative-ui` (`@creative-kit/ui`) | Engineering |
| Data and actions | the API: `POST /api/<op>`, generated from `engines/vanilla/ops.py` | Engineering |
| Who may change what | `config/teams.yaml`, enforced server-side in `engines/vanilla/access.py` | Ops |
| Brand + compliance rules | `config/creative_standards.yaml`, brand/market/partner YAML | Brand, Legal, Regional |

## Steps

1. **Start from the example.** Copy `packages/creative-ui/examples/market-board.html` to a new file in
   `packages/creative-ui/examples/` (or the team's own repo, importing the published package).
2. **Read data only through the client.** `createClient({ actingAs })` then `client.call('<op>', args)`.
   List the operations with `creative-kit` or `GET /api/ops`. Never read YAML or `output/` directly.
3. **Compose, don't restyle.** Use `Root`, `Card`, `Kpi`, `CreativeCard`, `StatusBadge`, `ComplianceBadge`,
   `EditGate`. Layout CSS in the page is fine; colours, type and radii come from `tokens.css` only.
   Need a component that doesn't exist? Don't build it in the page: ask Engineering
   (see the `ui-package-release` skill).
4. **Never decide permissions in the UI.** Edit controls go through `EditGate`, which asks the server (`can`).
   The server checks every write again; the UI only spares people a refused click.
5. **Never drop compliance from the display.** `CreativeCard` always shows a type's required disclosure and
   shows failed brand checks as failed. Do not hide those, crop them out, or render images some other way.
6. **No raw HTML from data.** Build elements with `textContent` (the components already do). Campaign copy and
   config values are untrusted text.

## Check before you say it's done

```bash
creative-kit run spring-launch --provider mock     # data exists
creative-kit studio                                # serves the app, the API and /ui/
# open http://localhost:8765/ui/examples/<your-page>.html?market=jp&as=yuki@example.com
python -m pytest -q tests/test_studio.py
```

Open the page in a real browser, in light and dark, at desktop and phone widths, with no console errors.
Then act as two different people (`?as=`) and confirm the edit controls change: one allowed, one locked.
