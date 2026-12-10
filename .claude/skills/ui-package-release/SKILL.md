---
name: ui-package-release
description: For Engineering — add or change a component in @creative-kit/ui (packages/creative-ui) and release it so every team's dashboard picks it up. Use when a team needs a component that doesn't exist, or a design/compliance change must reach every screen.
---

# Change and release @creative-kit/ui

Engineering owns the package; teams import it. One change here reaches every team's screen, so the bar is
higher than for a page.

## What every component must keep

- **Compliance travels with the component.** A component that shows a creative shows its required disclosure
  and its brand-check result. Don't add an option that hides them.
- **Permissions are asked, never decided.** Anything that edits calls the API (`can`, then the write op); the
  server's `access.py` is the authority.
- **Text, not HTML.** Build DOM with `textContent`. Data is untrusted.
- **Tokens only.** Colours, type, radii and spacing come from `tokens.css` variables, namespaced under `.cku`,
  with light and dark both defined. No hard-coded colours in components.

## Steps

1. Add or change the component in `packages/creative-ui/index.js` (export it) and its styles in `tokens.css`.
2. Use it in `packages/creative-ui/examples/market-board.html` so there's a working page that exercises it.
3. Verify in a browser: `creative-kit studio`, open `/ui/examples/market-board.html`, light and dark, phone and
   desktop width, no console errors, acting as an allowed and a refused person.
4. Version with semver in `packages/creative-ui/package.json`:
   patch = fix, minor = new component or option, **major = anything a team's page could break on**
   (renamed export, removed option, changed token name). Note the change in the package README's changelog.
5. `python -m pytest -q`, then publish (`npm publish` from `packages/creative-ui`, to the company registry).
   Teams upgrade on their own schedule; a major version is announced with a migration note.
