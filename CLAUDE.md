# CLAUDE.md

Canonical status: [`docs/STATUS.md`](docs/STATUS.md). The plan, the decision register (D-numbered
rulings) and the lanes: [`docs/ROADMAP.md`](docs/ROADMAP.md). How to set up and which gates a change
must pass: [`CONTRIBUTING.md`](CONTRIBUTING.md).

- Ruled decisions are not re-litigated. An amendment is a new dated row in the register, never an
  edit.
- Every README claim needs a proving command. Don't add a claim without one.

<!-- atlas:begin -->
## Atlas
- Look an area up before working in it: `node .atlas/atlas.mjs query <path|symbol>`.
- When you read a file a Form covers, its invariants are added to your context automatically.
- Changed a public surface a Form or feature doc covers? Update the doc, or run
  `node .atlas/atlas.mjs attest <doc> "<why it is still true>"`.
- Never edit a Form's Invariants, Hidden decisions or Gates without a decision record in docs/atlas/decisions/.
<!-- atlas:end -->
