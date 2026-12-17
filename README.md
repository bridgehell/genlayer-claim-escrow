# EvidenceClaimEscrow — GenLayer Intelligent Contract

**Live demo:** https://bridgehell.github.io/genlayer-claim-escrow/ — flow,
demo escrow status (PAID), transactions, and a read-only live state reader
(no wallet needed). Accepted in the GenLayer Portal Intelligent Contracts
category (100 points).

A milestone escrow for GenLayer: a sponsor locks GEN against written
acceptance criteria for a fixed beneficiary; the beneficiary submits a
public evidence URL; GenLayer validators independently fetch the evidence
and grade it against the criteria; the contract pays out or makes the
escrow refundable according to a deterministic rule.

This is not "AI decides who wins". The model only grades evidence into a
small structured verdict. **The contract's payout rule decides about money.**

## Why this needs GenLayer

A normal smart contract cannot read a web page or judge whether a
deliverable meets written criteria. A trusted human judge can, but then
the escrow is only as neutral as that judge. GenLayer validators each run
the same non-deterministic block (fetch evidence + grade it) and must reach
consensus on the result before the transaction finalises — so the grading
is replicated and agreed, not taken from one model call.

## How consensus is used (and kept strict)

`adjudicate()` runs one non-deterministic block per validator:

1. `gl.nondet.web.render(evidence_url, mode="text")` fetches the evidence.
2. `gl.nondet.exec_prompt(..., response_format="json")` grades it against
   the criteria fixed at escrow creation.
3. The reply is normalised into a fixed vocabulary — enums and booleans
   only, **never free text**:
   `verdict` (APPROVE / REJECT / INSUFFICIENT_EVIDENCE), `criteria_met`,
   `evidence_relevant`, `confidence` (LOW / MEDIUM / HIGH), `reason_code`.
4. The verdict is serialised canonically (`json.dumps(..., sort_keys=True)`)
   and compared across validators with `gl.eq_principle.strict_eq`.

Anything unrecognised in a model reply degrades to
INSUFFICIENT_EVIDENCE / LOW — the safe outcome, never an approval.

### Deterministic payout rule

Funds move only if **all** of these hold:

- `verdict == APPROVE`
- `criteria_met == true`
- `evidence_relevant == true`
- `confidence` is MEDIUM or HIGH

Otherwise the escrow becomes REJECTED and the sponsor can refund. The
payout destination was fixed at creation time, so neither the claimant,
the evidence page, nor a validator can redirect funds. Evidence text is
treated as untrusted data: the prompt explicitly instructs validators to
ignore instructions embedded in the page.

## State machine

```
OPEN --submit_claim (beneficiary only)--> CLAIMED
CLAIMED --adjudicate (anyone)--> PAID        (payout rule passes)
CLAIMED --adjudicate (anyone)--> REJECTED    (payout rule fails)
OPEN --refund (sponsor, after deadline)--> REFUNDED
REJECTED --refund (sponsor, any time)--> REFUNDED
```

- PAID and REFUNDED are terminal; funds leave an escrow exactly once.
- Only the beneficiary can claim, exactly once, before the deadline.
- A claim fingerprint (`sha256(escrow_id | evidence_url)`) blocks replay.
- Every transition is appended to the escrow's on-chain `history` log.
- `total_locked` tracks GEN held in non-terminal escrows.

## Interface

| Method | Who | What |
| --- | --- | --- |
| `create_escrow(beneficiary, criteria, deadline_unix)` payable | sponsor | Lock `msg.value` GEN, returns escrow id |
| `submit_claim(escrow_id, evidence_url, note)` | beneficiary | Submit https evidence URL once |
| `adjudicate(escrow_id)` | anyone | Validator consensus over evidence; pay or reject |
| `refund(escrow_id)` | sponsor | Recover funds after rejection or deadline |
| `get_escrow(escrow_id)` view | anyone | Full JSON record incl. verdict + history |
| `get_stats()` view | anyone | Escrow count and total locked wei |

Validation: positive amount, beneficiary is a real address different from
the sponsor, criteria 20–500 chars, deadline in the future, evidence URL
must be https. Transaction time comes from `gl.message_raw['datetime']`,
which is fixed per transaction and identical on every validator.

## Deployment (Studionet)

- Contract: `0x4499C6eC542eB0AB0C95dfC4569CF3526f568b38`
- Deploy tx: `0x922b797f1bf744881bb79218546ca72df08abe5fa5fbea2ae5b323b8140efa5e`
- Demo escrow: 0.01 GEN locked (create tx
  `0xca453a8bbf6aabec6267ebf04cf74e561c669075fb12635f09dbc30260f964a7`),
  evidence = this repository (claim tx
  `0x5234229fe971e05d5897285aa39b68e17709240a945083c8f0b8daac8d4d71e1`),
  adjudicated by validator consensus (tx
  `0x36eae76cd903ac43fb405fd4635bb3beac93f5bf931cd8e20828ca2cca47040a`):
  verdict APPROVE, criteria_met, evidence_relevant, confidence HIGH —
  escrow status PAID, 0.01 GEN released to the beneficiary.
  Full record in `deployment.json`.

Deploy with genlayer-js (see `scripts/deploy_and_demo.js`, which reads the
deployer key from a local file path given by `AGENT_KEY_FILE`):

```js
const { createClient, createAccount } = require('genlayer-js');
const { studionet } = require('genlayer-js/chains');
const client = createClient({ chain: studionet, account });
const fees = await client.estimateTransactionFees();
const hash = await client.deployContract({ account, code, args: [], fees });
```

Example calls:

```js
// sponsor locks 0.01 GEN
await client.writeContract({
  address, functionName: 'create_escrow',
  args: [beneficiary, 'README documents install steps and usage', deadlineUnix],
  value: 10n ** 16n, fees,
});
// beneficiary submits evidence
await client.writeContract({
  address, functionName: 'submit_claim',
  args: ['1', 'https://github.com/you/your-repo', 'delivered'], fees,
});
// anyone triggers consensus settlement
await client.writeContract({
  address, functionName: 'adjudicate', args: ['1'], fees,
});
```

## Tests

Plain-CPython unit tests (a minimal `genlayer` stub is injected, so no
GenVM is needed) cover the happy path payout, low-confidence approval not
paying, garbage model replies degrading safely, claim access control,
refund timing, and input validation:

```bash
python3 tests/test_evidence_claim_escrow.py
```

## Limitations

- Evidence must be a public https page validators can render; private or
  login-walled evidence will grade as insufficient.
- One claim per escrow: a rejected claim cannot be resubmitted with better
  evidence (create a new escrow instead). This is deliberate — it prevents
  grinding the jury with repeated submissions.
- The verdict vocabulary is intentionally coarse; nuanced partial credit
  would need a richer (and harder to reach strict consensus on) schema.
- Testnet demonstration only; not audited, do not lock real funds.
