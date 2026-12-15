"""Thread lifecycle classification (specification section 3, interpretation I-1).

Grammar is checked on each prefix of a thread with sticky violations. Cycle counts and statuses are
checked over the whole thread. A thread is eligible only when it collects no reason at all.
"""
from collections import defaultdict

from .schema import REF_FIELDS

REASONS = ("INVALID_LIFECYCLE", "NO_REQUEST", "MISSING_RESPONSE", "DUPLICATE_RESPONSE", "INCOMPLETE_RESPONSE",
           "MISSING_ACK", "DUPLICATE_ACK", "REJECTED_ACK", "OPEN_OR_REOPENED", "CROSS_THREAD_EVIDENCE",
           "CROSS_THREAD_RECOVERY", "CROSS_THREAD_CONTINUATION", "CROSS_THREAD_DEPENDENCY", "CROSS_THREAD_REPLY")
CROSS = {"evidence": "CROSS_THREAD_EVIDENCE", "recovery": "CROSS_THREAD_RECOVERY",
         "continuation": "CROSS_THREAD_CONTINUATION", "dependencies": "CROSS_THREAD_DEPENDENCY",
         "in_reply_to": "CROSS_THREAD_REPLY"}


def _thread_reasons(tid, events, messages):
    found = set()
    first = next((e for e in events if e.type == "REQUEST"), None)
    pair = (first.sender, first.recipient) if first else None

    def parent(e):
        return messages.get(e.re) if e.re is not None else None

    def static_ok(e):
        """Parent and participant rules that do not depend on the open/closed state."""
        if e.sender == e.recipient:
            return False
        p = parent(e)
        if e.type == "REQUEST":
            if pair is None or (e.sender, e.recipient) != pair:
                return False
            return e.re is None or (p is not None and p.thread == tid and p.type in ("REQUEST", "ACK", "REOPEN"))
        if e.type == "RESPONSE":
            return (p is not None and p.thread == tid and p.type == "REQUEST"
                    and (e.sender, e.recipient) == (p.recipient, p.sender))
        if e.type == "ACK":
            return (p is not None and p.thread == tid and p.type == "RESPONSE"
                    and (e.sender, e.recipient) == (p.recipient, p.sender))
        if e.type == "NOTE":
            return True
        return pair is not None and (e.sender, e.recipient) == pair      # CLOSE, REOPEN: parent checked below

    responses = defaultdict(list)
    acks = defaultdict(list)
    for e in events:
        if e.type == "RESPONSE" and e.re is not None:
            responses[e.re].append(e)
        elif e.type == "ACK" and e.re is not None:
            acks[e.re].append(e)

    def complete(q, prefix):
        if not static_ok(q):
            return False
        rs = [r for r in responses[q.id] if r.id in prefix]
        if len(rs) != 1 or rs[0].status != "COMPLETED" or not static_ok(rs[0]):
            return False
        a_s = [a for a in acks[rs[0].id] if a.id in prefix]
        return len(a_s) == 1 and a_s[0].status == "RECEIVED" and static_ok(a_s[0])

    closed, recorded_close, reopen_at, last_valid_close = False, None, None, False
    for i, e in enumerate(events):
        valid = True
        if closed:
            if e.type == "REOPEN" and e.re == recorded_close and static_ok(e):
                closed, reopen_at = False, i
            else:
                valid = False
        elif e.type == "REOPEN":
            valid = False
        elif e.type == "CLOSE":
            before = events[:i]
            prefix = {x.id for x in before}
            ack_list = [x for x in before if x.type == "ACK"]
            requests = [x for x in before if x.type == "REQUEST"]
            valid = (static_ok(e) and bool(ack_list) and e.re == ack_list[-1].id and bool(requests)
                     and all(complete(q, prefix) for q in requests))
            if valid and reopen_at is not None:
                valid = any(complete(q, prefix) for q in events[reopen_at + 1:i] if q.type == "REQUEST")
            if valid:
                closed, recorded_close = True, e.id
        else:
            valid = static_ok(e)
        if not valid:
            found.add("INVALID_LIFECYCLE")
        last_valid_close = valid and e.type == "CLOSE"

    requests = [e for e in events if e.type == "REQUEST"]
    if not requests:
        found.add("NO_REQUEST")
    for q in requests:
        rs = responses[q.id]
        if not rs:
            found.add("MISSING_RESPONSE")
        elif len(rs) > 1:
            found.add("DUPLICATE_RESPONSE")
        elif rs[0].status in ("HOLD", "ERROR"):
            found.add("INCOMPLETE_RESPONSE")
    for r in (e for e in events if e.type == "RESPONSE"):
        a_s = acks[r.id]
        if r.status == "COMPLETED" and not a_s:
            found.add("MISSING_ACK")
        if len(a_s) > 1:
            found.add("DUPLICATE_ACK")
        elif len(a_s) == 1 and a_s[0].status == "REJECTED":
            found.add("REJECTED_ACK")
    if not closed or not last_valid_close:
        found.add("OPEN_OR_REOPENED")
    return found


def classify(messages):
    """messages: dict id -> Message. References to ids outside the dict are treated as external.
    Return (eligible thread ids, [(thread id, [reasons in table order])]), both sorted by thread id."""
    threads = defaultdict(list)
    for m in sorted(messages.values(), key=lambda x: x.seq):
        threads[m.thread].append(m)
    found = {tid: _thread_reasons(tid, events, messages) for tid, events in threads.items()}
    for m in messages.values():
        targets = [("in_reply_to", m.re)] if m.re is not None else []
        targets += [(f, x) for f in REF_FIELDS for x in m.refs[f]]
        for field, target in targets:
            t = messages.get(target)
            if t is not None and t.thread != m.thread:
                found[t.thread].add(CROSS[field])
    eligible = sorted(tid for tid, r in found.items() if not r)
    retained = [(tid, [x for x in REASONS if x in found[tid]]) for tid in sorted(found) if found[tid]]
    return eligible, retained
