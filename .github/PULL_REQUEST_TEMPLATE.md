### What

<!-- The change, one topic per PR. Closes #… -->
<!-- Target: changes go to `dev`; promotions are `dev` → `stage` → `main`; a fix made on `stage` returns with `stage` → `dev` (CONTRIBUTING.md, "Branches and CI"). -->

### Why

### Engine range affected?

<!-- No / yes: which engine releases or feature probes (basal_ui/engine.py) this depends on or changes. -->

### Tests run

- [ ] `make lint`
- [ ] `make typecheck`
- [ ] `make browser-smoke` (model-free Chromium)
- [ ] `make test`
- [ ] `make e2e` (`BASAL_E2E=1`, docs/E2E.md) — hardware and pass/skip counts:

### Checklist

- [ ] Screenshots refreshed (`make screenshots`) if a view the README shows changed
- [ ] `docs/WHATS_NEW.md` bullet added
- [ ] New UI strings have their Polish translation in `basal_ui/static/i18n.js`
