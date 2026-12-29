# `specs/`

Date: 2026-10-24. Status: maire approved by the owner; the rest drafted. Scope **\[decided\]**, one plan covering all of: 1. `tools/maire` (installer engine, wizard, Python provisioning). 2. `tools/evocator` (updates for releases and for non-bundled dependencies). 3. Stationer installer integration (the four native package formats built around a frozen `maire`). 4. A partition engine inside `tools/stationer`, ported from the owner's Exactus package and made agnostic (see "Partitioned tool bundles"). 5. The `build/bin` + `build/lib` layout, for all 11 projects: the 5 existing tools (bowman, charter, conjure, district, stationer), the 2 new tools (`maire`, `evocator`) and the 4 plugins.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`2026-10-24-maire-design.md`](2026-10-24-maire-design.md) — > **Revision, 2026-10-25 (owner decision).** `evocator` is merged into `maire`: there is no `tools/evocator`. Updates are `maire.updates` and the `maire update` command; launching an installed app is the skin (`maire.shell`). The section titled "Updates" below keeps the original evocator requirements, now owned by `maire.updates`. The plan's file name still contains `evocator`; it is kept so links and history stay valid.
- [`2026-10-25-district-activity-design.md`](2026-10-25-district-activity-design.md) — **Status:** draft for approval (nothing is built; the HTML mockups are throwaway). **Date:** 2026-10-25 · **Owner:** District web dashboard · **Scope:** backend sampler + store + API + web UI. **Builder check:** not run (the author was asked to deliver the document immediately). A fresh reader should start with §14 (open questions) before planning.
- [`2026-10-25-district-local-fastapi-ecosystem.md`](2026-10-25-district-local-fastapi-ecosystem.md) — District is a **local serverless FastAPI application** whose entry points are managed under one Bowman address umbrella.
- [`2026-10-25-district-mobile-ux-audit.md`](2026-10-25-district-mobile-ux-audit.md) — Date: 2026-10-25 Status: Current-state audit; redesign required Viewport evidence: desktop 1440 wide and mobile 390 × 844 Surfaces reviewed: overview, sessions, session detail, console, console picker, unpaired state, pairing entry
- [`2026-10-26-district-delegated-authorization-design.md`](2026-10-26-district-delegated-authorization-design.md) — **Status:** normative target specification with an incremental implementation in progress **Date:** 2026-10-26 **Applies to:** District CLI, District Lite, browser console, public URLs, custom `district://` URIs, local/LAN/public transports, and future relays **Security model:** OAuth-style delegated authorization with host-selected, optional step-up authentication

### Subdirectories

- [`assets/`](assets/README.md) — Provide doc 01 desktop pointer png content.

<!-- exactus:inventory:end -->
