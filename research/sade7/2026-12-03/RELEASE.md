# SADE7 v1.8 — 03.12.2026 release candidate

Status: FROZEN REFERENCE, NOT CONNECTED TO PRODUCTION. Do not merge or promote until the integration and parity gates pass.

Effective date: race day >= 2026-12-03, and calculation after 2026-12-03T00:00:00+03:00 (Europe/Istanbul). Existing snapshots and published analyses must remain immutable. No backfill or silent fallback.

Model ID: SADE7-v1.8-joint-acc-eligible. Training ends 2026-11-27 (2115 races).
Frozen groups: Kapasite, Accurace, Tempo_stil, Jokey, Galop, Kulvar, Dinlenme.
AGF excluded. No distance-transition bonus. No Network actual-distance input until validated. General capacity uses global historical ability; race-specific Accurace/style use exact surface and distance within 200m, matching known ground preferred; unknown ground next; otherwise eligible near-distance same-surface records. Hippodrome normalization, not an equality requirement. Missing feature validity masks, not artificial penalties. No automated coefficient changes.

Historical comparison (not independent validation):
- Joint original: Top1 262 / Top3 616 / Top4 739 of 1030, LogLoss 2.0209876455719056.
- Joint surface/distance filtered: 261 / 605 / 726 of 1030, LogLoss 2.033235743148515.
- Ekim filtered: 139 / 328 / 391 of 572; Kasim filtered: 122 / 277 / 335 of 458.
- Unproven distance-transition additions excluded.

Reference:
- research/sade7/2026-12-03/reference-engine.py — byte-identical to the tested Python research engine (Git blob de932ac5ce64828bb847760829e30a042a232eac; SHA-256 6bba1d6e21db0e2bc4ed8840ecc0ea53f59002ff8747d38e66d280fd5e02ae54).
- src/lib/methodology/sade7/frozen-model.json — frozen parameter values. JSON representation may differ from original file formatting.
- src/lib/methodology/sade7/score.ts — staged TypeScript scoring layer for a verified 43-column feature vector and its valid mask. It is not yet a feature extractor or site integration. Do not call it with V3 feature vectors without parity verification.

Remaining mandatory release gates:
1. Trace actual live analysis trigger, prediction generation and existing snapshot/publish paths. Implement the complete reference feature extractor, chronology controls, and tempo forecast on production-compatible infrastructure. Preserve exact semantics, including missing validity, group compacting, normalization, tie handling, pre-target data only; do not invent values or silently replace with existing V3 data.
2. Pin the tempo training window and input cutoff to the reference algorithm. Never use target results, same-day results or later Accurace/network records. Freeze hashes for input and parameters. No AGF dependence. Do not persist or publicly expose raw private data.
3. Run end-to-end parity on held-out reference inputs, every horse and every group; compare valid masks, raw features, logits, probabilities (absolute tolerance <= 1e-8), and exact rankings. Test no eligible history, surface switch, different hipodrome, 1500->2100 exclusion, known/unknown ground, scratched runners, and no-tempo forecast.
4. Verify race day and effective clock gates, no re-training at prediction time, no writes for historical analyses, atomic snapshot/ranking publication, idempotency, and fail closed if inputs missing. Do not expose research banko/coupon logic as validated. Preserve site layout and existing published data.
5. Run typecheck, unit/integration tests, preview build and a production-like smoke test. Only then release to production (rotaganyan.com). Record commit, deployment ID and rollback target. Do not promote a staging-only commit merely because the build succeeds.

No DB migration or production deployment was performed by this branch.
