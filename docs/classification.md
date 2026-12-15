# Thread classification

The classifier reads every message of the snapshot in sequence order and groups them by thread. It works in two layers. The grammar is checked on every prefix of a thread, and a violation stays recorded even when later events are valid. The response and acknowledgment counts are checked over the whole thread.

## Participants and parents

The first REQUEST of a thread fixes its ordered pair of participants. Every later REQUEST, every CLOSE and every REOPEN must use the same pair. A RESPONSE reverses the pair of the REQUEST it answers, and an ACK reverses the pair of the RESPONSE it acknowledges. A NOTE has no pair rule. An event whose sender equals its recipient is invalid.

| Type | Allowed parent |
|---|---|
| REQUEST | none, or an earlier REQUEST, ACK or REOPEN of the same thread |
| RESPONSE | a REQUEST of the same thread |
| ACK | a RESPONSE of the same thread |
| CLOSE | the latest ACK of the same thread |
| REOPEN | the CLOSE recorded by the last valid close |
| NOTE | none, or any earlier message, in any thread |

Any other parent or pair is INVALID_LIFECYCLE. A parent in another thread is invalid, except for a NOTE, and it still protects the thread it points at.

## Open and closed

A thread starts OPEN. While it is CLOSED, every event except a valid REOPEN is INVALID_LIFECYCLE and leaves the state unchanged. A CLOSE is valid only while the thread is OPEN and when all of these hold:

- the thread has at least one earlier REQUEST;
- every earlier REQUEST has a complete cycle within the prefix: exactly one RESPONSE child, COMPLETED, with exactly one ACK child, RECEIVED, all three with valid parents and participants;
- its parent is the latest ACK of the thread so far;
- its participants are the thread pair;
- after a REOPEN, at least one REQUEST after that REOPEN has a complete cycle.

A valid REOPEN needs the thread to be CLOSED, the recorded CLOSE as its parent and the thread pair. Several REQUESTs may be outstanding at the same time. There are no retries: a failed, rejected or duplicate cycle keeps the thread retained.

## Reasons

| Reason | Condition |
|---|---|
| INVALID_LIFECYCLE | any parent, participant or state violation above |
| NO_REQUEST | the thread has no REQUEST |
| MISSING_RESPONSE | a REQUEST has no RESPONSE child in its thread |
| DUPLICATE_RESPONSE | a REQUEST has more than one RESPONSE child |
| INCOMPLETE_RESPONSE | a REQUEST has exactly one RESPONSE child, and it is HOLD or ERROR |
| MISSING_ACK | a COMPLETED RESPONSE has no ACK child |
| DUPLICATE_ACK | a RESPONSE has more than one ACK child |
| REJECTED_ACK | a RESPONSE has exactly one ACK child, and it is REJECTED |
| OPEN_OR_REOPENED | the final state is OPEN, or the last event is not a valid CLOSE |
| CROSS_THREAD_EVIDENCE | a message of another thread lists a member in `evidence` |
| CROSS_THREAD_RECOVERY | ... in `recovery` |
| CROSS_THREAD_CONTINUATION | ... in `continuation` |
| CROSS_THREAD_DEPENDENCY | ... in `dependencies` |
| CROSS_THREAD_REPLY | a message of another thread has a member as `in_reply_to` |

Counts include every child that points directly at the parent, whatever its participants or the state at that point. Every reason that applies is reported once, in table order. A thread is eligible only when no reason applies. A thread that another thread points at is retained even when the pointing thread is retained or invalid. There is no transitive exception, and no decision depends on time, age or free text.

## Examples from the literal oracle

| Case | Events | Result |
|---|---|---|
| C01 | REQUEST, RESPONSE COMPLETED, ACK RECEIVED, CLOSE | eligible |
| C14 | REQUEST, RESPONSE COMPLETED, RESPONSE HOLD | DUPLICATE_RESPONSE, MISSING_ACK, OPEN_OR_REOPENED |
| C25 | a closed thread, REOPEN, CLOSE without a new cycle | INVALID_LIFECYCLE, OPEN_OR_REOPENED |
| C30 | a RESPONSE whose parent is an ACK, then a valid CLOSE | INVALID_LIFECYCLE, MISSING_ACK |
| C36 | a NOTE after CLOSE, then a valid REOPEN and reclose | INVALID_LIFECYCLE (it stays) |

All 53 cases are in [`tests/oracle/classification.json`](../tests/oracle/classification.json).
