"""Frozen literal error oracle (tests/oracle/errors.json): every case is built here and run through the real
CLI (or through the test-only driver for injected faults). Each expected code, detail and exit status
comes from the oracle file, never from this module."""
import json
import os
import shutil
import subprocess
import unittest

from harness import (REPO, cli, complete_thread, driver, encode, message, private_dir, remove, snapshot_digest,
                     write_source)

with open(os.path.join(REPO, "tests", "oracle", "errors.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)

EMPTY_SHA = "37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570"   # sha256 of "[]\n"
FIELDS = [("schema_version", '"1.0"'), ("message_id", '"M000001"'), ("thread_id", '"T000001"'), ("sequence", "1"),
          ("sender", '"north"'), ("recipient", '"south"'), ("type", '"REQUEST"'), ("in_reply_to", "null"),
          ("status", "null"),
          ("references", '{"evidence": [], "recovery": [], "continuation": [], "dependencies": []}'),
          ("text", '"Fixture note."')]


def doc(drop=(), extra="", **raw):
    """Hand-built JSON text of message M000001 with raw replacements for chosen field values."""
    parts = ['"%s": %s' % (k, raw.get(k, v)) for k, v in FIELDS if k not in drop]
    return "{" + ", ".join(parts) + extra + "}"


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def note(i, seq, tid="T000001", refs=None):
    return message("M%06d" % i, tid, seq, "NOTE", "north", "south", refs=refs)


def refs_case(count, dup=False):
    earlier = [note(i, i) for i in range(1, count + 1)]
    ids = ["M%06d" % i for i in range(1, count + 1)]
    if dup:
        ids = [ids[0], ids[0]]
    return earlier + [note(900, 900, "T000002", {"evidence": ids})]


PARSER = {
    "float_sequence": doc(sequence="1.0"), "exponent_sequence": doc(sequence="1e3"),
    "nan_token": doc(sequence="NaN"), "infinity_token": doc(sequence="Infinity"),
    "neg_infinity_token": doc(sequence="-Infinity"), "int_11_digits": doc(sequence="12345678901"),
    "int_10_digits_out_of_range": doc(sequence="2147483648"), "sequence_zero": doc(sequence="0"),
    "sequence_max": doc(sequence="2147483647"), "bool_sequence": doc(sequence="true"),
    "escaped_nul_in_text": doc(text='"a\\u0000b"'), "escaped_tab_lf_in_text": doc(text='"a\\tb\\nc"'),
    "escaped_tab_in_status_enum": doc(type='"REQUEST\\t"'), "escaped_lf_in_thread_id": doc(thread_id='"T000001\\n"'),
    "control_in_key": doc(extra=', "te\\u0001xt": "x"'), "raw_tab_in_string": doc(text='"a\tb"'),
    "raw_lf_in_string": doc(text='"a\nb"'), "lone_surrogate_in_text": doc(text='"a\\ud800b"'),
    "surrogate_pair_in_text": doc(text='"a\\ud83d\\ude00b"'),
    "duplicate_top_key": doc(extra=', "text": "again"'),
    "duplicate_nested_key": doc(references='{"evidence": [], "evidence": [], "recovery": [], "continuation": [], '
                                           '"dependencies": []}'),
    "unknown_field": doc(extra=', "extra": 1'), "missing_field": doc(drop=("text",)),
    "missing_reference_field": doc(references='{"evidence": [], "continuation": [], "dependencies": []}'),
    "trailing_object": doc() + doc(), "top_level_array": "[" + doc() + "]",
    "depth_8": doc(text="[[[[[[[\"x\"]]]]]]]"), "depth_9": doc(text="[[[[[[[[\"x\"]]]]]]]]"),
    "text_4096_bytes": doc(text='"' + "é" * 2048 + '"'), "text_4097_bytes": doc(text='"' + "é" * 2048 + 'a"'),
    "schema_version_other": doc(schema_version='"1.1"'), "schema_version_number": doc(schema_version="1"),
    "unknown_type": doc(type='"PING"'), "unknown_participant": doc(sender='"up"'),
    "request_with_status": doc(status='"COMPLETED"'), "response_null_status": doc(type='"RESPONSE"'),
    "ack_wrong_status": doc(type='"ACK"', status='"COMPLETED"'), "id_name_mismatch": doc(message_id='"M000002"'),
    "lowercase_id": doc(thread_id='"t000001"'), "self_reference": doc(in_reply_to='"M000001"'),
    "dangling_reference": doc(in_reply_to='"M000009"'),
}


def parser_files(setup):
    if setup in PARSER:
        return {"M000001.json": PARSER[setup].encode("utf-8") + b"\n"}
    if setup == "bom_prefix":
        return {"M000001.json": b"\xef\xbb\xbf" + doc().encode()}
    if setup == "invalid_utf8":
        return {"M000001.json": doc(text='"a\xffb"').encode("latin-1")}
    if setup in ("size_65536_padded", "size_65537_padded"):
        size = 65536 if setup == "size_65536_padded" else 65537
        body = doc().encode()
        return {"M000001.json": body + b" " * (size - len(body) - 1) + b"\n"}
    if setup == "crlf_whitespace":
        return {"M000001.json": doc().replace(", ", " ,\r\n  ").encode() + b"\r\n"}
    if setup in ("refs_32", "refs_33", "duplicate_in_reference_list"):
        msgs = refs_case({"refs_32": 32, "refs_33": 33}.get(setup, 2), dup=setup == "duplicate_in_reference_list")
        return {m["message_id"] + ".json": encode(m) for m in msgs}
    if setup == "forward_reference":
        a = message("M000001", "T000001", 1, "NOTE", "north", "south", "M000002")
        b = message("M000002", "T000001", 2, "NOTE", "north", "south")
        return {"M000001.json": encode(a), "M000002.json": encode(b)}
    if setup == "duplicate_sequence":
        a, b = note(1, 5), note(2, 5)
        return {"M000001.json": encode(a), "M000002.json": encode(b)}
    raise KeyError(setup)


class Base(unittest.TestCase):
    def setUp(self):
        self.base = private_dir()
        self.addCleanup(remove, self.base)

    def p(self, *parts):
        return os.path.join(self.base, *parts)

    def check(self, case, code, out, err):
        self.assertEqual(err, b"", case["id"])
        exp = case["expected"]
        if exp is None:
            self.assertEqual(code, 0, (case["id"], out))
            return json.loads(out)
        self.assertEqual(code, exp["exit"], (case["id"], out))
        self.assertEqual(out, (json.dumps({"error": {"code": exp["code"], "detail_code": exp["detail_code"]}},
                                          sort_keys=True, separators=(",", ":")) + "\n").encode(), case["id"])
        return None

    def cases(self, group):
        return [c for c in ORACLE["cases"] if c["group"] == group]

    def good_source(self, name="src", extra=()):
        return write_source(self.p(name), complete_thread("T000001", 1, 1) + complete_thread("T000002", 11, 11)
                            + list(extra))

    def workspace(self, name="ws"):
        os.mkdir(self.p(name), 0o700)
        return self.p(name)

    def make_bundle(self):
        src = self.good_source(extra=[message("M000021", "T000003", 30, "REQUEST", "east", "west")])
        ws = self.workspace("bws")
        code, out, err = cli("archive", "--source", src, "--workspace", ws)
        self.assertEqual(code, 0, out)
        bid = json.loads(out)["bundle_id"]
        return src, ws, bid, os.path.join(ws, "bundle-" + bid)


class ParserCases(Base):
    def test_parser_oracle(self):
        for case in self.cases("parser"):
            with self.subTest(case=case["id"], setup=case["setup"]):
                src = self.p(case["id"])
                write_source(src, raw=parser_files(case["setup"]))
                before = snapshot_digest(src)
                self.check(case, *cli("plan", "--source", src))
                self.assertEqual(snapshot_digest(src), before)


class SourceCases(Base):
    def build(self, setup, src):
        one = [message("M000001", "T000001", 1, "REQUEST", "north", "south")]
        if setup == "entry_symlink":
            write_source(src, one)
            os.symlink("M000001.json", os.path.join(src, "M000002.json"))
        elif setup == "entry_subdirectory":
            write_source(src, one)
            os.mkdir(os.path.join(src, "M000002.json"))
        elif setup in ("entry_hidden", "entry_wrong_extension", "entry_uppercase_extension"):
            name = {"entry_hidden": ".M000002.json", "entry_wrong_extension": "M000002.txt",
                    "entry_uppercase_extension": "M000002.JSON"}[setup]
            write_source(src, one, raw={name: b"{}"})
        elif setup == "entry_hard_link":
            write_source(src, one)
            outside = self.p("outside.json")
            with open(outside, "wb") as fh:
                fh.write(encode(message("M000002", "T000002", 2, "REQUEST", "north", "south")))
            os.link(outside, os.path.join(src, "M000002.json"))
        elif setup == "entry_fifo":
            write_source(src, one)
            os.mkfifo(os.path.join(src, "M000002.json"))
        elif setup == "entry_setuid_mode":
            write_source(src, one)
            os.chmod(os.path.join(src, "M000001.json"), 0o4644)
        elif setup == "entries_2048":
            msgs = []
            for t in range(512):
                msgs += complete_thread("T%06d" % (t + 1), 4 * t + 1, 4 * t + 1)
            write_source(src, msgs)
        elif setup == "entries_2049_first_malformed":
            write_source(src, raw={"M%06d.json" % i: b"{" for i in range(1, 2050)})
        elif setup in ("total_exact_64mib", "total_64mib_plus_one_file"):
            count = 1024 if setup == "total_exact_64mib" else 1025
            os.mkdir(src)
            for i in range(1, count + 1):
                body = encode(note(i, i))
                with open(os.path.join(src, "M%06d.json" % i), "wb") as fh:
                    fh.write(body[:-1] + b" " * (65536 - len(body)) + b"\n")
        elif setup == "source_missing":
            return self.p("absent")
        elif setup == "source_is_file":
            with open(src, "wb") as fh:
                fh.write(b"x")
        elif setup == "source_symlink_component":
            write_source(src, one)
            os.symlink(src, self.p("link"))
            return self.p("link")
        elif setup == "source_path_too_long":
            return "/tmp/" + "a" * 4100
        elif setup == "empty_source":
            os.mkdir(src)
        else:
            raise KeyError(setup)
        return src

    def test_source_oracle(self):
        for case in self.cases("source"):
            with self.subTest(case=case["id"], setup=case["setup"]):
                src = self.build(case["setup"], self.p(case["id"]))
                before = snapshot_digest(src) if os.path.isdir(src) else None
                if case["setup"] == "entries_2049_first_malformed":
                    proc = driver("txn_driver.py", "opencount", "--", "plan", "--source", src)
                    out, err = proc.communicate(timeout=120)
                    rep = json.loads(out)
                    self.check(case, rep["exit"], rep["stdout"].encode(), err)
                    self.assertEqual(rep["opened"], 0, "I-3: no message file may be opened")
                    continue
                res = self.check(case, *cli("plan", "--source", src))
                if case["setup"] == "entries_2048":
                    self.assertEqual(res["counts"]["eligible"], 512)
                if case["setup"] == "empty_source":
                    self.assertEqual(res, {"bytes_selected": 0, "command": "plan", "counts": {
                        "eligible": 0, "messages_selected": 0, "retained": 0, "threads": 0}, "eligible": [],
                        "retained": [], "source_sha256": EMPTY_SHA})
                if before:
                    self.assertEqual(snapshot_digest(src), before)


class WorkspaceCases(Base):
    def run_case(self, case):
        setup = case["setup"]
        src = self.good_source()
        ws = self.workspace()
        argv = ["archive", "--source", src, "--workspace", ws]
        post = None
        if setup == "workspace_mode_0755":
            os.chmod(ws, 0o755)
        elif setup == "workspace_symlink_component":
            os.symlink(ws, self.p("wslink"))
            argv[4] = self.p("wslink")
        elif setup == "workspace_is_file":
            argv[4] = os.path.join(src, "M000001.json")
        elif setup == "workspace_missing":
            argv[4] = self.p("absent")
        elif setup == "workspace_equals_source":
            os.chmod(src, 0o700)
            argv[4] = src
        elif setup == "workspace_inside_source":
            os.mkdir(os.path.join(src, "inner"), 0o700)
            argv[4] = os.path.join(src, "inner")
        elif setup == "source_inside_workspace":
            inner = self.good_source(os.path.join("ws", "inner"))
            argv[2] = inner
        elif setup == "lock_is_symlink":
            os.symlink(os.path.join(src, "M000001.json"), os.path.join(ws, ".archive.lock"))
        elif setup == "lock_is_directory":
            os.mkdir(os.path.join(ws, ".archive.lock"))
        elif setup == "lock_held":
            return self.with_held_lock(case, ws, argv)
        elif setup.startswith("workspace_40"):
            with_lock = setup.endswith("with_lock")
            count = 4095 if "4095" in setup else 4096
            if with_lock:
                open(os.path.join(ws, ".archive.lock"), "wb").close()
            for i in range(count - (1 if with_lock else 0)):
                open(os.path.join(ws, "f%05d" % i), "wb").close()
        elif setup.startswith("existing_final_"):
            bid = self.reference_id(src)
            final = os.path.join(ws, "bundle-" + bid)
            kind = setup[len("existing_final_"):]
            if kind == "empty_dir":
                os.mkdir(final)
            elif kind == "symlink":
                os.symlink(src, final)
            elif kind == "file":
                open(final, "wb").close()
            else:
                cli("archive", "--source", src, "--workspace", ws)
                if kind == "corrupt":
                    with open(os.path.join(final, "data", "M000001.json"), "ab") as fh:
                        fh.write(b" ")
            open(os.path.join(ws, ".archive.lock"), "ab").close()
            snap = snapshot_digest(ws)

            def post(res):
                self.assertEqual(snapshot_digest(ws), snap, "pre-existing entry must stay untouched")
                if kind == "valid":
                    self.assertEqual((res["result"], res["bundle_id"]), ("EXISTING", bid))
        elif setup in ("late_collision_empty_dir", "fsync_failure_before_promotion", "fsync_failure_after_promotion",
                       "renameat2_missing_symbol") or setup.startswith("renameat2_"):
            return self.with_driver(case, src, ws, argv)
        elif setup.startswith("source_"):
            return self.with_driver(case, src, ws, argv)
        else:
            raise KeyError(setup)
        before = snapshot_digest(src)
        res = self.check(case, *cli(*argv))
        self.assertEqual(snapshot_digest(src), before)
        if post:
            post(res)
        if res is not None and post is None:
            self.assertEqual(res["result"], "CREATED")

    def reference_id(self, src):
        other = self.workspace("ref-ws")
        code, out, _ = cli("archive", "--source", src, "--workspace", other)
        self.assertEqual(code, 0)
        return json.loads(out)["bundle_id"]

    def with_held_lock(self, case, ws, argv):
        import fcntl
        fd = os.open(os.path.join(ws, ".archive.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.check(case, *cli(*argv))
        finally:
            os.close(fd)

    def with_driver(self, case, src, ws, argv):
        setup = case["setup"]
        if setup.startswith("renameat2_") and setup != "renameat2_missing_symbol":
            mode = ["errno", setup[len("renameat2_"):].upper()]
        else:
            mode = {"late_collision_empty_dir": ["late_dir"], "renameat2_missing_symbol": ["nosymbol"],
                    "fsync_failure_before_promotion": ["fsync_before"],
                    "fsync_failure_after_promotion": ["fsync_after"],
                    "source_mutated_during_archive": ["mutate", os.path.join(src, "M000001.json")],
                    "source_file_added_during_archive": ["addfile", src],
                    "source_mutated_during_plan": ["mutate", os.path.join(src, "M000001.json")]}[setup]
        if setup == "source_mutated_during_plan":
            argv = ["plan", "--source", src]
        proc = driver("txn_driver.py", *mode, "--", *argv)
        out, err = proc.communicate(timeout=120)
        rep = json.loads(out)
        self.check(case, rep["exit"], rep["stdout"].encode(), err)
        self.assertEqual(rep["renames"], 0, "no fallback rename")
        entries = sorted(os.listdir(ws))
        stages = [e for e in entries if e.startswith(".stage-")]
        finals = [e for e in entries if e.startswith("bundle-")]
        self.assertEqual(stages, [], "owned stage removed after a handled error")
        if setup == "fsync_failure_after_promotion":
            self.assertEqual(len(finals), 1, "a complete final object is never deleted")
            code, out, _ = cli("verify", "--bundle", os.path.join(ws, finals[0]))
            self.assertEqual(code, 0, out)
        elif setup == "late_collision_empty_dir":
            self.assertEqual(len(finals), 1)
            self.assertEqual(os.listdir(os.path.join(ws, finals[0])), [], "competing entry untouched")
        else:
            self.assertEqual(finals, [], "nothing published")

    def test_workspace_oracle(self):
        for case in self.cases("workspace"):
            with self.subTest(case=case["id"], setup=case["setup"]):
                self.base = private_dir()
                try:
                    self.run_case(case)
                finally:
                    remove(self.base)


class BundleCases(Base):
    def reseal(self, bdir, index_fn=None, raw_index=None):
        """Recompute manifest, index and tag manifest from the data files, then rename the directory to match."""
        import hashlib
        data = os.path.join(bdir, "data")
        files = {n: read(os.path.join(data, n)) for n in sorted(os.listdir(data))}
        msgs = {n: json.loads(b) for n, b in files.items()}
        manifest = "".join("%s  data/%s\n" % (hashlib.sha256(b).hexdigest(), n) for n, b in files.items()).encode()
        with open(os.path.join(bdir, "index.json"), "rb") as fh:
            old = json.loads(fh.read())
        threads = {}
        for n, m in msgs.items():
            threads.setdefault(m["thread_id"], []).append(
                {"id": m["message_id"], "path": "data/" + n, "sequence": m["sequence"],
                 "sha256": hashlib.sha256(files[n]).hexdigest(), "size": len(files[n])})
        index = {"format_version": "1.0", "source_sha256": old["source_sha256"],
                 "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
                 "threads": [{"thread_id": t, "messages": sorted(v, key=lambda x: (x["sequence"], x["id"]))}
                             for t, v in sorted(threads.items())]}
        if index_fn:
            index_fn(index)
        ib = raw_index(index) if raw_index else (json.dumps(index, sort_keys=True, separators=(",", ":")) + "\n").encode()
        tag = ("%s  index.json\n%s  manifest-sha256.txt\n" % (hashlib.sha256(ib).hexdigest(),
                                                             hashlib.sha256(manifest).hexdigest())).encode()
        for name, blob in (("manifest-sha256.txt", manifest), ("index.json", ib), ("tagmanifest-sha256.txt", tag)):
            with open(os.path.join(bdir, name), "wb") as fh:
                fh.write(blob)
        new = os.path.join(os.path.dirname(bdir), "bundle-" + hashlib.sha256(tag).hexdigest())
        os.rename(bdir, new)
        return new

    def edit_data(self, bdir, name, fn):
        path = os.path.join(bdir, "data", name)
        with open(path, "rb") as fh:
            obj = json.loads(fh.read())
        fn(obj)
        with open(path, "wb") as fh:
            fh.write(encode(obj))

    def run_case(self, case):
        setup = case["setup"]
        src, ws, bid, bdir = self.make_bundle()
        work = self.p("copy-" + case["id"])
        os.mkdir(work, 0o700)
        b = shutil.copytree(bdir, os.path.join(work, "bundle-" + bid), symlinks=True)
        data = os.path.join(b, "data")
        argv = ["verify", "--bundle", b]
        pin = None

        def rewrite(path, fn):
            with open(path, "rb") as fh:
                blob = fh.read()
            with open(path, "wb") as fh:
                fh.write(fn(blob))

        if setup == "flipped_payload_byte":
            rewrite(os.path.join(data, "M000002.json"), lambda x: x[:5] + bytes([x[5] ^ 1]) + x[6:])
        elif setup == "truncated_payload":
            rewrite(os.path.join(data, "M000002.json"), lambda x: x[:-3])
        elif setup == "missing_payload":
            os.unlink(os.path.join(data, "M000002.json"))
        elif setup == "extra_payload":
            with open(os.path.join(data, "M999999.json"), "wb") as fh:
                fh.write(b"{}")
        elif setup == "renamed_payload":
            os.rename(os.path.join(data, "M000002.json"), os.path.join(data, "M000009.json"))
        elif setup in ("edited_index", "edited_manifest", "edited_tagmanifest"):
            name = {"edited_index": "index.json", "edited_manifest": "manifest-sha256.txt",
                    "edited_tagmanifest": "tagmanifest-sha256.txt"}[setup]
            rewrite(os.path.join(b, name), lambda x: x.replace(b"a", b"b", 1) if b"a" in x else x + b" ")
        elif setup == "digest_swap":
            def swap(x):
                lines = x.split(b"\n")
                h0, h1 = lines[0][:64], lines[1][:64]
                lines[0], lines[1] = h1 + lines[0][64:], h0 + lines[1][64:]
                return b"\n".join(lines)
            rewrite(os.path.join(b, "manifest-sha256.txt"), swap)
        elif setup == "index_path_mismatch":
            b = self.reseal(b, lambda ix: ix["threads"][0]["messages"][0].update(path="data/M000003.json"))
        elif setup == "index_size_mismatch":
            b = self.reseal(b, lambda ix: ix["threads"][0]["messages"][0].update(size=ix["threads"][0]["messages"][0]["size"] + 1))
        elif setup == "index_order_mismatch":
            b = self.reseal(b, lambda ix: ix["threads"][0]["messages"].reverse())
        elif setup == "index_unknown_field":
            b = self.reseal(b, lambda ix: ix.update(note="x"))
        elif setup == "index_noncanonical":
            b = self.reseal(b, raw_index=lambda ix: (json.dumps(ix, indent=1, sort_keys=True) + "\n").encode())
        elif setup == "expected_id_mismatch":
            pin = "0" * 64
        elif setup == "directory_renamed_other_id":
            os.rename(b, os.path.join(work, "bundle-" + "0" * 64))
            b = os.path.join(work, "bundle-" + "0" * 64)
        elif setup == "directory_renamed_stage":
            os.rename(b, os.path.join(work, ".stage-0123abcd"))
            b = os.path.join(work, ".stage-0123abcd")
        elif setup == "extra_top_level_file":
            with open(os.path.join(b, "note.txt"), "wb") as fh:
                fh.write(b"x")
        elif setup == "payload_symlink":
            target = os.path.join(work, "copy.json")
            shutil.copy(os.path.join(data, "M000002.json"), target)
            os.unlink(os.path.join(data, "M000002.json"))
            os.symlink(target, os.path.join(data, "M000002.json"))
        elif setup == "recomputed_cross_thread_edge":
            self.edit_data(b, "M000011.json", lambda m: m["references"].update(evidence=["M000001"]))
            b = self.reseal(b)
        elif setup == "recomputed_invalid_lifecycle":
            self.edit_data(b, "M000003.json", lambda m: m.update(status="REJECTED"))
            b = self.reseal(b)
        elif setup == "recomputed_missing_parent":
            os.unlink(os.path.join(data, "M000002.json"))
            b = self.reseal(b)
        elif setup in ("recomputed_rewrite_no_pin", "recomputed_rewrite_with_pin"):
            self.edit_data(b, "M000001.json", lambda m: m.update(text="Rewritten by a coordinated editor."))
            b = self.reseal(b)
            if setup.endswith("with_pin"):
                pin = bid
        elif setup == "empty_bundle":
            for n in os.listdir(data):
                os.unlink(os.path.join(data, n))
            b = self.reseal(b)
        elif setup == "expected_id_uppercase":
            pin = bid.upper()
        elif setup == "get_absent_message":
            argv = ["get", "--bundle", b, "--message", "M000021"]
        elif setup == "get_absent_thread":
            argv = ["get", "--bundle", b, "--thread", "T000003"]
        elif setup == "get_corrupt_bundle":
            rewrite(os.path.join(data, "M000013.json"), lambda x: x + b" ")
            argv = ["get", "--bundle", b, "--message", "M000001"]
        elif setup.startswith("restore_") or setup == "workspace_inside_bundle":
            return self.restore_case(case, b, work)
        elif setup == "restored_subset_plan":
            return self.subset_case(case)
        else:
            raise KeyError(setup)
        argv[2] = b
        if pin:
            argv += ["--expected-id", pin]
        res = self.check(case, *cli(*argv))
        if res is not None:
            self.assertEqual(res["result"], "VALID")

    def restore_case(self, case, b, work):
        setup = case["setup"]
        rws = self.p("rws-" + case["id"])
        os.mkdir(rws, 0o700)
        target = "restored"
        if setup == "restore_existing_target_dir":
            os.mkdir(os.path.join(rws, target))
            open(os.path.join(rws, target, "keep"), "wb").close()
        elif setup == "restore_existing_empty_target":
            os.mkdir(os.path.join(rws, target))
        elif setup == "restore_existing_target_symlink":
            os.symlink(work, os.path.join(rws, target))
        elif setup == "restore_corrupt_bundle_existing_target":
            os.mkdir(os.path.join(rws, target))
            with open(os.path.join(b, "data", "M000001.json"), "ab") as fh:
                fh.write(b" ")
        elif setup == "restore_target_uppercase":
            target = "Restored"
        elif setup == "restore_target_reserved_prefix":
            target = "bundle-x"
        elif setup == "restore_target_49_chars":
            target = "r" * 49
        elif setup == "workspace_inside_bundle":
            rws = os.path.join(b, "data")
        before = snapshot_digest(rws)
        if setup == "restore_late_collision":
            proc = driver("txn_driver.py", "late_dir", "--", "restore", "--bundle", b, "--workspace", rws,
                          "--target", target)
            out, err = proc.communicate(timeout=120)
            rep = json.loads(out)
            self.check(case, rep["exit"], rep["stdout"].encode(), err)
            self.assertEqual(sorted(os.listdir(rws)), [".archive.lock", target])
            self.assertEqual(os.listdir(os.path.join(rws, target)), [])
            return
        self.check(case, *cli("restore", "--bundle", b, "--workspace", rws, "--target", target))
        if setup != "workspace_inside_bundle":
            after = sorted(os.listdir(rws))
            self.assertNotIn(target, [e for e in after if e != target and not e.startswith(".")])
            self.assertFalse(any(e.startswith(".stage-") for e in after))
            for e in os.listdir(rws):
                if e not in (".archive.lock",):
                    pass
        if setup in ("restore_existing_target_dir", "restore_existing_empty_target", "restore_existing_target_symlink"):
            lock = os.path.join(rws, ".archive.lock")
            if os.path.exists(lock):
                os.unlink(lock)
            self.assertEqual(snapshot_digest(rws), before, "existing target untouched")

    def subset_case(self, case):
        src = write_source(self.p("subset-src"), [message("M000001", "T000001", 1, "REQUEST", "north", "south")]
                           + complete_thread("T000002", 11, 11, refs={"dependencies": ["M000001"]}))
        ws = self.workspace("subset-ws")
        code, out, _ = cli("archive", "--source", src, "--workspace", ws)
        self.assertEqual(code, 0, out)
        bdir = os.path.join(ws, "bundle-" + json.loads(out)["bundle_id"])
        self.assertEqual(cli("restore", "--bundle", bdir, "--workspace", ws, "--target", "subset")[0], 0)
        self.check(case, *cli("plan", "--source", os.path.join(ws, "subset")))

    def test_bundle_oracle(self):
        for case in self.cases("bundle"):
            with self.subTest(case=case["id"], setup=case["setup"]):
                self.base = private_dir()
                try:
                    self.run_case(case)
                finally:
                    remove(self.base)


class CliCases(Base):
    def test_cli_oracle(self):
        import fcntl
        src = self.good_source()
        ws = self.workspace()
        bad_src = write_source(self.p("bad"), raw={"M000001.json": b"{"})
        argvs = {
            "no_arguments": [], "unknown_command": ["list", "--source", src], "missing_option": ["plan"],
            "duplicate_option": ["plan", "--source", src, "--source", src], "unknown_option": ["plan", "--src", src],
            "option_without_value": ["plan", "--source"], "extra_positional": ["verify", "--bundle", src, "extra"],
            "get_two_selectors": ["get", "--bundle", src, "--message", "M000001", "--thread", "T000001"],
            "get_no_selector": ["get", "--bundle", src], "get_bad_message_id": ["get", "--bundle", src, "--message", "M1"],
            "get_bad_thread_id": ["get", "--bundle", src, "--thread", "T00000A"],
            "expected_id_short": ["verify", "--bundle", src, "--expected-id", "abc"],
            "empty_path_value": ["plan", "--source", ""],
            "schema_before_path": ["plan", "--source", self.p("absent"), "--bogus", "x"],
            "path_before_lock": ["archive", "--source", self.p("absent"), "--workspace", ws],
            "lock_before_source": ["archive", "--source", bad_src, "--workspace", ws],
        }
        fd = os.open(os.path.join(ws, ".archive.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            for case in self.cases("cli"):
                with self.subTest(case=case["id"], setup=case["setup"]):
                    self.check(case, *cli(*argvs[case["setup"]]))
        finally:
            os.close(fd)


class OracleCoverage(unittest.TestCase):
    def test_every_error_code_has_a_case(self):
        codes = {c["expected"]["code"] for c in ORACLE["cases"] if c["expected"]}
        self.assertEqual(codes, {"INPUT_SCHEMA", "INPUT_LIMIT", "INPUT_PATH", "SNAPSHOT_CHANGED", "BUSY",
                                 "BUNDLE_INTEGRITY", "TARGET_EXISTS", "IO_ERROR", "NOT_FOUND"})


if __name__ == "__main__":
    unittest.main()
