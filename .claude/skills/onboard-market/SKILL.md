---
name: onboard-market
description: Add a new market (country/region) or change an existing one — locale, audience, local assets, overrides, approvers — without code changes and without loosening legal or compliance. Use for "launch in France", "add Brazil", "change Japan's call to action".
---

# Onboard or change a market

A market is one file, `config/markets/<id>.yaml`, owned by its regional team. Campaigns reference it by id.
Adding a market is config, never code.

## Rules that never bend

- **Legal and compliance are add-only.** A market may add banned words and disclaimers; it can never remove
  or weaken a global one. The merge enforces this; don't try to work around it.
- **Protected sections need the owning team.** `overrides.<brand>.legal` and `.compliance` are Legal's even
  inside a regional file. Check before editing:
  ```bash
  creative-kit who markets/jp.yaml overrides.acme.legal
  creative-kit can markets/jp.yaml overrides.acme.legal --user yuki@example.com
  ```
- **Every change goes through `set`** (or the Studio), so it is permission-checked and audited:
  ```bash
  creative-kit set markets/jp.yaml overrides.acme.marketing.cta 今すぐチェック --as yuki@example.com
  ```
  A new file is the one exception: copy the nearest market, then have the owning team review the diff.

## Steps

1. Copy the closest market: `cp config/markets/de.yaml config/markets/fr.yaml`; set `id`, `name`, `region`,
   `locale`, `audience`. Put local logos/product shots under `assets/markets/fr/` (they win over global ones).
2. Set `approvers` to **team ids** from `config/teams.yaml`. If the region has no team yet, add one there
   (Ops owns that file).
3. Add the market id to the campaigns that should run there.
4. See exactly what the merge produced, layer by layer:
   ```bash
   creative-kit explain spring-launch fr
   ```
5. Dry run, then a free run:
   ```bash
   creative-kit run spring-launch --markets fr --plan-only --provider mock
   creative-kit run spring-launch --markets fr --provider mock
   creative-kit deliverables spring-launch --market fr --status blocked_legal
   ```
6. `creative-kit estimate spring-launch` before any paid run; it refuses runs that would break a budget cap.
7. `python -m pytest -q` before opening a pull request.
