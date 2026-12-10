# @creative-kit/ui

Reusable, compliance-aware components for building team dashboards over the creative-kit API.
**Owned by Engineering.** Teams import it and arrange their own screens; they don't fork it.

```js
import { createClient, Root, Card, Kpi, CreativeCard, EditGate } from '@creative-kit/ui'
import '@creative-kit/ui/tokens.css'

const client = createClient({ actingAs: 'yuki@example.com' })   // hosted: the user comes from SSO
const snap = await client.snapshot()                              // same operation as `creative-kit snapshot`
```

| Export | What it guarantees |
|---|---|
| `createClient` | Every read and write goes through `POST /api/<op>` — the same operations as the CLI and MCP |
| `CreativeCard` | Always shows the creative type's required disclosure ("#ad", "Paid partnership"); shows a failed brand check as failed |
| `ComplianceBadge`, `StatusBadge` | One vocabulary for built / planned / blocked · legal / brand checks, on every team's screen |
| `EditGate` | Asks the server (`can`) whether the person may change a section; the server checks the write again |
| `Root`, `Card`, `Kpi` | Layout pieces on the shared tokens |
| `tokens.css` | Colours, type, radii, light + dark, namespaced `.cku` so nothing leaks into a host page |

**Try it:** `creative-kit studio`, then open
<http://localhost:8765/ui/examples/market-board.html?market=jp&as=yuki@example.com> — Japan's regional board,
built only from this package. Yuki may edit the call to action; the legal rules are locked (Legal owns them).
Change `as=` to `lee@example.com` (Legal) and the locks flip.

**Rules for changing it:** see [`.claude/skills/ui-package-release`](../../.claude/skills/ui-package-release/SKILL.md).
Semver: patch = fix, minor = new component/option, major = anything a team's page could break on.

## Changelog

- **0.1.0** — first cut: client, Root, Card, Kpi, StatusBadge, ComplianceBadge, CreativeCard, EditGate, tokens.
