#!/usr/bin/env python3
"""Generate the fictional demonstration corpus from a fixed seed.

The corpus is new synthetic text about everyday fictional topics. Each thread follows one template,
and each template carries the classification it was designed to produce, so the expected plan is
known before the archive lab runs. The generator never imports archive_lab.

Usage:
  python3 demo/generate_corpus.py OUTDIR     write OUTDIR/corpus/*.json and OUTDIR/corpus-expected.json
  python3 demo/generate_corpus.py --check    regenerate in a temporary directory and compare byte for byte
                                             with demo/corpus and demo/corpus-expected.json
"""
import hashlib
import json
import os
import random
import sys
import tempfile

SEED = 20261211
PARTICIPANTS = ("north", "south", "east", "west")
SUBJECTS = ("the orchard survey", "the lighthouse log", "the bakery inventory", "the tide table",
            "the seed catalog", "the bicycle repair queue", "the weather station", "the reading room shelf",
            "the greenhouse schedule", "the ferry timetable", "the pottery kiln rota", "the beehive census")
IL, NR, MR, DR, IR, MA, DA, RA, OR = ("INVALID_LIFECYCLE", "NO_REQUEST", "MISSING_RESPONSE", "DUPLICATE_RESPONSE",
                                      "INCOMPLETE_RESPONSE", "MISSING_ACK", "DUPLICATE_ACK", "REJECTED_ACK",
                                      "OPEN_OR_REOPENED")

# Template steps: (type, parent step index or None, status, actor) where actor is
# "fwd" (thread pair), "rev" (reversed pair), "side" (two other participants), "odd" (third participant).
E1 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "COMPLETED", "rev"), ("NOTE", 1, None, "side"),
      ("ACK", 1, "RECEIVED", "fwd"), ("CLOSE", 3, None, "fwd")]
E2 = [("REQUEST", None, None, "fwd")]
for _ in range(4):
    E2 += [("RESPONSE", len(E2) - 1, "COMPLETED", "rev"), ("ACK", len(E2), "RECEIVED", "fwd")]
    E2 += [("REQUEST", len(E2) - 1, None, "fwd")]
E2 = E2[:-1] + [("CLOSE", len(E2) - 2, None, "fwd")]
E3 = [("REQUEST", None, None, "fwd")] * 3 + [("RESPONSE", k, "COMPLETED", "rev") for k in range(3)] + \
     [("ACK", 3 + k, "RECEIVED", "fwd") for k in range(3)] + [("CLOSE", 8, None, "fwd")]
E4 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "COMPLETED", "rev"), ("ACK", 1, "RECEIVED", "fwd"),
      ("CLOSE", 2, None, "fwd"), ("REOPEN", 3, None, "fwd"), ("REQUEST", 4, None, "fwd"),
      ("RESPONSE", 5, "COMPLETED", "rev"), ("ACK", 6, "RECEIVED", "fwd"), ("REQUEST", 7, None, "fwd"),
      ("RESPONSE", 8, "COMPLETED", "rev"), ("ACK", 9, "RECEIVED", "fwd"), ("CLOSE", 10, None, "fwd")]
E5 = [("REQUEST", None, None, "fwd"), ("NOTE", 0, None, "side"), ("NOTE", None, None, "side"),
      ("RESPONSE", 0, "COMPLETED", "rev"), ("ACK", 3, "RECEIVED", "fwd"), ("NOTE", 4, None, "side"),
      ("CLOSE", 4, None, "fwd")]
R1 = [("REQUEST", None, None, "fwd")]
R2 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "COMPLETED", "rev")]
R3 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "HOLD", "rev")]
R4 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "COMPLETED", "rev"), ("ACK", 1, "REJECTED", "fwd")]
R5 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "COMPLETED", "rev"), ("RESPONSE", 0, "ERROR", "rev"),
      ("ACK", 1, "RECEIVED", "fwd"), ("CLOSE", 3, None, "fwd")]
R6 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "COMPLETED", "rev"), ("ACK", 1, "RECEIVED", "fwd"),
      ("CLOSE", 2, None, "fwd"), ("REOPEN", 3, None, "fwd")]
R7 = [("REQUEST", None, None, "fwd"), ("RESPONSE", 0, "COMPLETED", "odd"), ("ACK", 1, "RECEIVED", "odd_back"),
      ("CLOSE", 2, None, "fwd")]

# (template name, steps, designed reasons, count)
PLAN = [("single", E1, [], 6), ("multi", E2, [], 5), ("concurrent", E3, [], 4), ("reclosed", E4, [], 5),
        ("noted", E5, [], 4), ("open", R1, [MR, OR], 2), ("no-ack", R2, [MA, OR], 2), ("hold", R3, [IR, OR], 2),
        ("rejected", R4, [RA, OR], 2), ("duplicate-response", R5, [IL, DR, OR], 2), ("reopened", R6, [OR], 2),
        ("odd-actor", R7, [IL, OR], 2),
        ("referenced-dependency", E1, ["CROSS_THREAD_DEPENDENCY"], 1),
        ("referenced-evidence", E1, ["CROSS_THREAD_EVIDENCE"], 1)]


def text_for(rng, typ, status, subject):
    row = rng.randint(2, 48)
    if typ == "REQUEST":
        return rng.choice(["Please confirm %s for row %d.", "Can you check %s, row %d?"]) % (subject, row)
    if typ == "RESPONSE":
        return {"COMPLETED": "Confirmed: %s, row %d, matches the second pass.",
                "HOLD": "Row %d of %s waits for a second count.",
                "ERROR": "Row %d of %s could not be read today."}[status] % ((subject, row) if status == "COMPLETED"
                                                                              else (row, subject))
    if typ == "ACK":
        return "Received, thank you." if status == "RECEIVED" else "The totals differ; please recount."
    if typ == "CLOSE":
        return "Closing this thread."
    if typ == "REOPEN":
        return "Reopening for one more question."
    return rng.choice(["Side note: the café opens late on rainy days.\nNo action needed.",
                       "Side note on %s:\tthe east gate sticks." % subject, "Reminder: bring the blue folder."])


def serialize(rng, obj):
    style = rng.randrange(4)
    keys = list(obj)
    if rng.random() < 0.5:
        keys.reverse()
    ordered = {k: obj[k] for k in keys}
    if style == 0:
        return (json.dumps(ordered, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if style == 1:
        return (json.dumps(ordered, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    if style == 2:
        return (json.dumps(ordered, indent=1, ensure_ascii=True) + "\n").replace("\n", "\r\n").encode("utf-8")
    return json.dumps(ordered, ensure_ascii=False).encode("utf-8")


def generate():
    rng = random.Random(SEED)
    threads = []
    for name, steps, reasons, count in PLAN:
        for _ in range(count):
            threads.append({"template": name, "steps": steps, "reasons": reasons})
    order = list(range(len(threads)))
    rng.shuffle(order)
    threads = [threads[i] for i in order]
    tnums = rng.sample(range(100, 1000), len(threads))
    for t, num in zip(threads, tnums):
        t["thread_id"] = "T%06d" % (400000 + num)
        a, b = rng.sample(PARTICIPANTS, 2)
        rest = [p for p in PARTICIPANTS if p not in (a, b)]
        t["pair"], t["side"], t["odd"] = (a, b), tuple(rest), rest[0]
        t["subject"], t["next"], t["ids"] = rng.choice(SUBJECTS), 0, []
    # Referencing threads: the first REQUEST of one "multi" thread points at each referenced thread.
    multis = [t for t in threads if t["template"] == "multi"]
    for t in threads:
        if t["template"].startswith("referenced-"):
            src = multis.pop(0)
            src["ref"] = ("dependencies" if t["template"].endswith("dependency") else "evidence", t)
    files, seq, mnum = {}, 5000, 700000
    while any(t["next"] < len(t["steps"]) for t in threads):
        ready = [t for t in threads if t["next"] < len(t["steps"])
                 and not ("ref" in t and t["next"] == 0 and not t["ref"][1]["ids"])]
        t = rng.choice(ready)
        typ, parent, status, actor = t["steps"][t["next"]]
        a, b = t["pair"]
        sender, recipient = {"fwd": (a, b), "rev": (b, a), "side": t["side"], "odd": (t["odd"], a),
                             "odd_back": (a, t["odd"])}[actor]
        seq += rng.randint(1, 37)
        mnum += rng.randint(1, 9)
        mid = "M%06d" % mnum
        refs = {"evidence": [], "recovery": [], "continuation": [], "dependencies": []}
        if "ref" in t and t["next"] == 0:
            refs[t["ref"][0]] = [t["ref"][1]["ids"][0]]
        obj = {"schema_version": "1.0", "message_id": mid, "thread_id": t["thread_id"], "sequence": seq,
               "sender": sender, "recipient": recipient, "type": typ,
               "in_reply_to": None if parent is None else t["ids"][parent], "status": status,
               "references": refs, "text": text_for(rng, typ, status, t["subject"])}
        files[mid + ".json"] = serialize(rng, obj)
        t["ids"].append(mid)
        t["next"] += 1
    eligible = sorted(t["thread_id"] for t in threads if not t["reasons"])
    retained = [{"thread_id": t["thread_id"], "reasons": t["reasons"]}
                for t in sorted(threads, key=lambda x: x["thread_id"]) if t["reasons"]]
    selected = [mid for t in threads if not t["reasons"] for mid in t["ids"]]
    finger = [{"name": n, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)} for n, b in sorted(files.items())]
    canon = json.dumps(finger, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n"
    expected = {"seed": SEED, "messages": len(files), "threads": len(threads), "eligible": eligible,
                "retained": retained, "messages_selected": len(selected),
                "bytes_selected": sum(len(files[m + ".json"]) for m in selected),
                "source_sha256": hashlib.sha256(canon.encode()).hexdigest(),
                "templates": {t["thread_id"]: t["template"] for t in sorted(threads, key=lambda x: x["thread_id"])},
                "files": {n: hashlib.sha256(b).hexdigest() for n, b in sorted(files.items())}}
    return files, (json.dumps(expected, indent=1, sort_keys=True) + "\n").encode("ascii")


def write(out):
    files, expected = generate()
    os.makedirs(os.path.join(out, "corpus"), exist_ok=False)
    for name, data in files.items():
        with open(os.path.join(out, "corpus", name), "xb") as fh:
            fh.write(data)
    with open(os.path.join(out, "corpus-expected.json"), "xb") as fh:
        fh.write(expected)


def check():
    here = os.path.dirname(os.path.abspath(__file__))
    files, expected = generate()
    committed = sorted(os.listdir(os.path.join(here, "corpus")))
    same = committed == sorted(files)
    for name in committed if same else []:
        with open(os.path.join(here, "corpus", name), "rb") as fh:
            same = same and fh.read() == files[name]
    with open(os.path.join(here, "corpus-expected.json"), "rb") as fh:
        same = same and fh.read() == expected
    print("corpus regenerated byte for byte: %s (%d files)" % ("yes" if same else "NO", len(files)))
    return 0 if same else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        sys.exit(check())
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    write(sys.argv[1])
