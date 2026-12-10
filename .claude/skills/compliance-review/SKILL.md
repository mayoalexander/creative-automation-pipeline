---
name: compliance-review
description: Check a campaign is compliant and on-brand before it ships — legal blocks, brand checks on the pixels, required disclosures, budget — and route anything that fails to the team that owns the fix. Use for "is spring-launch ready", "why is Mexico blocked", "review this campaign before approval".
---

# Compliance review

The pipeline already enforces the rules; this review reads what it found and sends each problem to its owner.
Never "fix" a finding by loosening a rule. Legal and compliance are add-only by design.

## Steps

1. **Cost first.** `creative-kit estimate <campaign>`: new vs cached images, against every budget cap.
2. **Run it free.** `creative-kit run <campaign> --provider mock` (cached images are reused at $0).
3. **Legal.** `creative-kit deliverables <campaign> --status blocked_legal`
   A blocked market ships nothing; the others are unaffected. The finding names the banned word and the
   layer that banned it (`creative-kit explain <campaign> <market>`).
4. **Brand checks.** `creative-kit report <campaign>`: brand checks must be N/N. Each one ran on the rendered
   image: logo present, brand colour, text contrast (WCAG AA 4.5:1), headline size, and for creative types with
   a `disclosure` rule in `config/creative_standards.yaml` ("#ad", "Paid partnership", "AI-generated").
5. **Route every failure to its owner**, never fix it yourself in someone else's file:
   ```bash
   creative-kit who markets/mx.yaml overrides.acme.legal      # who can change the rule
   creative-kit who campaigns/summer-promo.yaml               # who can change the copy
   ```
   Usually the copy changes, not the rule (e.g. Mexico's *garantizada* → reword the localized message).
6. **Approvals.** Each market's `approvals.json` lists its approver teams. Nothing is "approved" by a review;
   the named teams sign off (the IRIS engine turns these into approval cards).

## Report back

One line per market: shipped / blocked (word, owner) / failed check (which, owner), plus the run cost.
State what you checked and what you could not (e.g. "brand checks don't judge the generated photo itself").
