# Demonstration results

Fictional corpus: 277 messages in 40 threads. Bundle id `497231fcba85707daed13c0e188c01442f73e17ea0293852c417c92e08adaa99`.

| ID | Demonstration | Status |
|---|---|---|
| D01 | Plan matches the generator's designed classification | PASS |
| D02 | Archive creates one verified bundle | PASS |
| D03 | Archiving the same snapshot again is idempotent | PASS |
| D04 | Verify with a trusted expected id | PASS |
| D05 | Get a whole thread: original bytes in sequence order | PASS |
| D06 | Get one message | PASS |
| D07 | A retained thread is not in the bundle | PASS |
| D08 | Restore writes byte-identical originals to a new directory | PASS |
| D09 | Restore never overwrites an existing target | PASS |
| D10 | One flipped bit in a disposable copy is refused; the original stays valid | PASS |
| D11 | A wrong expected id is refused | PASS |
| D12 | Coordinated rewrite: accepted without a trusted id, refused with one | LIMITATION |
| D13 | A restored subset with outbound references is not a valid plan input | PASS |
| D14 | Network guard positive control (in-process audit hook, not an OS sandbox) | LIMITATION |
| D15 | The source snapshot is unchanged after every command | PASS |

13 PASS, 2 LIMITATION, 0 FAIL.
