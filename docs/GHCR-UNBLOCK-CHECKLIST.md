# GHCR Public Unblock Checklist (`fathomline#13` / `H2` -> `v0.1.0`)

1. **Flip GHCR package visibility to Public (Tier 2 owner-only):** GitHub Packages -> `ghcr.io/adbarc92/fathomline` -> Package settings -> Danger Zone -> Change visibility -> Public.
2. **Verify anonymous pull:** run `docker logout ghcr.io && docker pull ghcr.io/adbarc92/fathomline@sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415` and confirm 200 OK without auth.
3. **Close `H2`:** run local `smoke` sweep against that exact pulled digest and log the host comparison in `docs/SPIKE-cross-host-d9b.md`.
4. **Rule ADR 0002 (D9c):** choose Option A or B in `docs/decisions/0002-d9c-cross-vendor-determinism-scope.md` to unblock `H3a` (50-seed `full` sweep + committed `results/<result-id>/result.json`) and live `nightly.yml` matching.
5. **Ship `v0.1.0` (`G-G01` -> `H3b`):** tag `v0.1.0`, publish `ghcr.io/adbarc92/fathomline:v0.1.0` + GitHub Release, and verify anonymous `docker run --rm ghcr.io/adbarc92/fathomline:v0.1.0 reproduce <result-id>` exits 0 (`MATCH`).
