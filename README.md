# AI Message Bus Archive Manager (synthetic threads)

An offline reference lab for archiving the completed threads of a message bus between cooperating agents. It sorts the threads of a local snapshot into eligible and retained. It copies the original bytes of eligible threads into a hash-verified bundle, and it can later verify, retrieve and restore them byte for byte.

It runs on the Python 3.11+ standard library on Linux. No network, no services, no dependencies at run time.

> **Scope and maturity.** All messages use the lab's own fictional schema and invented text. The lab does not read or migrate messages of the author's `cross-platform-ai-message-bus` repository, and it is not compatibility or migration tooling. "Eligible" means only that a thread passed the lifecycle rules below for one exact snapshot. It is not a release, an approval or a clearance. An archive is a copy: the source is never changed, moved or deleted, and nothing here enforces retention.

It sits next to two earlier repositories by the same author. `cross-platform-ai-message-bus` covers delivery and validation of messages. `cross-platform-ai-continuity-protocol` covers context recovery between assistants. This lab covers what happens to a thread once it is finished.

## Example in action

The demonstrations run the real CLI against a fictional corpus of 277 messages in 40 threads, generated from a fixed seed:

```
python3 -I demo/run_demos.py /tmp/aml-demo
```

Excerpt (rows D01, D02, D10, D12) from the committed [`demo/results/summary.md`](demo/results/summary.md):

| ID | Demonstration | Status |
|---|---|---|
| D01 | Plan matches the generator's designed classification | PASS |
| D02 | Archive creates one verified bundle | PASS |
| D10 | One flipped bit in a disposable copy is refused; the original stays valid | PASS |
| D12 | Coordinated rewrite: accepted without a trusted id, refused with one | LIMITATION |

Full run: 13 PASS, 2 LIMITATION, 0 FAIL. D12 shows a documented limit: whoever can rewrite every file can also recompute every digest, so only a trusted expected id detects that.

## Architecture

```mermaid
flowchart TD
  SRC[/"source snapshot<br/>flat Mnnnnnn.json files"/] --> LOAD[bounded strict loader<br/>paths, limits, parser, schema, graph]
  LOAD -- defect --> ERR[error object<br/>no output written]
  LOAD --> CLS[lifecycle classifier<br/>prefix grammar + whole-thread counts]
  CLS --> PLAN[plan<br/>eligible and retained threads with reasons]
  PLAN -- zero eligible --> NONE[NO_ELIGIBLE<br/>nothing created]
  PLAN --> BUILD[bundle builder<br/>original bytes, manifest, index, tag manifest]
  BUILD --> STAGE[private stage<br/>exclusive files, fsync, verify]
  STAGE --> RECHECK[source drift recheck]
  RECHECK --> PROMOTE[renameat2 RENAME_NOREPLACE<br/>under the workspace lock]
  PROMOTE --> BUNDLE[(bundle-id directory<br/>not changed by the lab afterward)]
  BUNDLE --> VERIFY[verify<br/>hashes, schema, membership, lifecycle]
  VERIFY --> GET[get<br/>verified original bytes]
  VERIFY --> RESTORE[restore<br/>new directory, no-clobber]
```

Source: [`architecture/components.mmd`](architecture/components.mmd). Thread states: [`architecture/lifecycle.mmd`](architecture/lifecycle.mmd).

## When is a thread eligible?

Each message is a JSON object with a fixed set of fields. It carries an id, a thread id and an explicit sequence number. Sender and recipient come from four fictional participants (`north`, `south`, `east`, `west`). The type is REQUEST, RESPONSE, ACK, CLOSE, REOPEN or NOTE. The rest are an optional parent, a status, four lists of explicit references and free text. Order comes from the sequence number alone, never from file times.

A thread is eligible only when it collects no reason at all. Every reason that applies is reported, in this order:

| Reason | When |
|---|---|
| INVALID_LIFECYCLE | Any parent, participant or open/closed grammar violation. It stays even if later events are valid. |
| NO_REQUEST | The thread has no REQUEST. |
| MISSING_RESPONSE | A REQUEST has no RESPONSE. |
| DUPLICATE_RESPONSE | A REQUEST has more than one RESPONSE. |
| INCOMPLETE_RESPONSE | A REQUEST has exactly one RESPONSE, and it is HOLD or ERROR. |
| MISSING_ACK | A COMPLETED RESPONSE has no ACK. |
| DUPLICATE_ACK | A RESPONSE has more than one ACK. |
| REJECTED_ACK | A RESPONSE has exactly one ACK, and it is REJECTED. |
| OPEN_OR_REOPENED | The last event is not a valid CLOSE. |
| CROSS_THREAD_EVIDENCE, _RECOVERY, _CONTINUATION, _DEPENDENCY, _REPLY | Another thread points at one of this thread's messages through that field. |

A valid CLOSE needs every earlier REQUEST to have exactly one COMPLETED RESPONSE and exactly one RECEIVED ACK, with matching participants, and its parent must be the latest ACK. After a REOPEN, a new complete cycle is needed before the next CLOSE. A thread that another thread references is always retained, even if the referencing thread is itself retained. The full rules and the decisions behind them are in [docs/classification.md](docs/classification.md).

## Run it

```sh
python3 -m archive_lab plan    --source DIR
python3 -m archive_lab archive --source DIR --workspace DIR
python3 -m archive_lab verify  --bundle DIR [--expected-id HEX]
python3 -m archive_lab get     --bundle DIR (--message M-ID | --thread T-ID) [--expected-id HEX]
python3 -m archive_lab restore --bundle DIR --workspace DIR --target NAME [--expected-id HEX]
python3 -m unittest discover -s tests
```

Every command prints exactly one canonical JSON object. Handled errors print `{"error":{"code":...,"detail_code":...}}`, nothing on stderr, and exit 2 (input), 3 (state, integrity or I/O) or 4 (selector not found). The workspace is a directory you own with mode 0700. The lab creates `.archive.lock` there, and nothing else except staging directories and the bundles or restore targets it promotes. Output schemas, the error table and the order in which errors are chosen are in [docs/contract.md](docs/contract.md). The bundle layout is in [docs/bundle-format.md](docs/bundle-format.md).

## Results (author's runs)

The suite has 37 test methods. Most of them run many subcases: 53 literal classification cases, 154 literal error and parser cases and 148 literal regression cases. The first two files of expected outcomes, and the demonstration corpus with its designed classification, were fixed before the first implementation run and were not changed afterward. Each regression file was fixed after a review and before any change to the code. The suite also sends a real SIGKILL to a separate process at each of 11 archive boundaries and 10 restore boundaries. It runs two writers against one workspace, injects every `renameat2` error class and fsync failures, and changes the source while a command runs. Results per interpreter, and what is not tested, are in [docs/test-coverage.md](docs/test-coverage.md). Defects found by the author and by the reviews of v0.1.0 to v0.1.4, with their regressions, are recorded in [docs/review-history.md](docs/review-history.md).

## Limits worth knowing first

- Linux only. Promotion needs `renameat2` with `RENAME_NOREPLACE`; without it the lab fails closed with IO_ERROR and never falls back to a plain rename.
- The workspace is assumed private and cooperative, and the source must not be changed by others while a command runs. Drift detection is best effort; nothing here defends against a malicious operating system, an administrator or a hostile process of the same user.
- A bundle id is an integrity anchor, not a signature. Without a trusted expected id, a coordinated rewrite with recomputed digests and a renamed directory is accepted (demonstration D12). There is no tamper-proof storage and no RFC 8493 conformance claim.
- Eligibility is a statement about one snapshot. A later snapshot may reopen or reference an archived thread, and the lab does not track that.
- References are explicit fields only. Free text is never searched for references.
- `get --thread` on a bundle at the 64 MiB limit can print about 87 MiB of base64.
- Process interruption is tested with SIGKILL; power loss is not.

More in [docs/known-limitations.md](docs/known-limitations.md) and [docs/threat-model.md](docs/threat-model.md).

## Authorship

The author set the direction and scope and made the review decisions. The specification, the implementation and the tests were produced with AI assistance.

## License

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE).
