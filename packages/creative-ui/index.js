// @creative-kit/ui — reusable components for team dashboards over the creative-kit API.
//
// The contract: components READ through the API (POST /api/<op>, generated from ops.py) and
// carry the brand and compliance rules with them. They never decide permissions: an edit control
// asks the server (`can`), and the server checks every write again in access.py. So a team can
// lay out its own screen however it likes and still cannot ship something off-standard.
//
// Every component returns a DOM element built with textContent (no innerHTML), so config values
// and campaign copy can't inject markup.

/** API client. Same operations as the CLI and MCP; `actingAs` is who the server checks. */
export function createClient({ baseUrl = '', actingAs = '' } = {}) {
  async function call(op, args = {}) {
    const r = await fetch(`${baseUrl}/api/${op}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(actingAs ? { 'X-Acting-As': actingAs } : {}) },
      body: JSON.stringify(args),
    })
    const j = await r.json()
    if (!j.ok) throw new Error(j.error || `${op} failed (${r.status})`)
    return j.result
  }
  return { call, snapshot: () => call('snapshot'), can: (path, section = '', action = 'update') => call('can', { path, section, action, user: actingAs }) }
}

function h(tag, cls, text) {
  const el = document.createElement(tag)
  if (cls) el.className = cls
  if (text != null) el.textContent = String(text)
  return el
}

/** Root wrapper: every component must sit inside one so the tokens apply. */
export function Root(...children) { const el = h('div', 'cku'); el.append(...children); return el }

export function Card(title, ...children) {
  const el = h('section', 'cku-card')
  if (title) el.append(h('h2', null, title))
  el.append(...children)
  return el
}

export function Kpi(label, value) {
  const el = h('div', 'cku-card cku-kpi')
  el.append(h('div', 'k', label), h('div', 'v', value))
  return el
}

const STATUS = { built: ['Built', 'ok'], planned: ['Planned', 'mute'], blocked_legal: ['Blocked · legal', 'bad'], error: ['Error', 'bad'] }
export function StatusBadge(status) { const [t, c] = STATUS[status] || [status, 'mute']; return h('span', `cku-badge ${c}`, t) }

/** Pass/fail of the brand checks that ran on the rendered pixels. */
export function ComplianceBadge(checks) {
  if (!checks) return h('span', 'cku-badge mute', 'Not checked')
  return checks.pass ? h('span', 'cku-badge ok', 'Brand checks passed') : h('span', 'cku-badge bad', 'Brand check failed')
}

/**
 * One creative. Compliance is built in, not left to the team using it:
 *  - the creative type's required disclosure (e.g. "#ad", "Paid partnership") is always shown;
 *  - a creative that failed its brand checks is shown as failed, never as a clean preview.
 */
export function CreativeCard(deliverable, standards = {}, { imageBase = '' } = {}) {
  const std = standards[deliverable.creative] || {}
  const fig = h('figure', 'cku-creative')
  if (deliverable.image) { const img = h('img'); img.src = imageBase + deliverable.image; img.alt = `${std.name || deliverable.creative} · ${deliverable.market} · ${deliverable.format}`; img.loading = 'lazy'; fig.append(img) }
  const cap = h('figcaption')
  cap.append(h('b', null, std.name || deliverable.creative), h('span', 'cku-tag', deliverable.format.replace('x', ':')), StatusBadge(deliverable.status))
  if (std.rules && std.rules.disclosure) cap.append(h('span', 'cku-tag', `Must carry: ${std.rules.disclosure}`))
  if (deliverable.status === 'built') cap.append(ComplianceBadge(deliverable.checks))
  fig.append(cap)
  return fig
}

/**
 * An edit control that asks the server whether the acting person may change a config section.
 * It only spares people a refused click; the server checks the write again either way.
 */
export function EditGate(client, { path, section = '', label = 'Edit' }) {
  const el = h('div', 'cku-gate'), btn = h('button', 'cku-btn', label), note = h('span', 'cku-tag', `${path}${section ? '#' + section : ''}`)
  btn.disabled = true
  el.append(btn, note)
  client.can(path, section).then(r => { btn.disabled = !r.allowed; btn.title = r.allowed ? 'You may change this' : 'Your team does not own this section' })
    .catch(e => { btn.title = e.message })
  return el
}
