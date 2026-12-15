# Review history

## Specification

The engineering specification was reviewed in two technical rounds before any code existed.

- Round 1 (v1.0) found four blocking gaps. The specification had no normative map from lifecycle conditions to reasons and no exact output and error schemas. Six lifecycle decisions were open, and no rule said that verification re-runs the lifecycle rules on archived threads. It also listed nine required edits and six advisories. Result: rework.
- Round 2 (v1.1) closed every finding. Five clarifications were added as binding readings (I-1 to I-5 in [contract.md](contract.md)). Result: accepted.

The literal classification oracle, the literal error oracle and the demonstration corpus with its designed classification were then written and frozen before the first implementation run.

## Implementation (author-found)

| ID | Found by | Defect | Fix | Regression |
|---|---|---|---|---|
| D-1 | author, oracle case W027 | After an injected fsync failure on the first data file, the stage directory stayed behind after a handled error. The stage recorded a file only after a successful write, so cleanup did not know about it. | The stage records each file and directory before creating it. | `tests/test_error_oracle.py` W027 fails on the old code (stage left) and passes on the fix. |
| D-2 | author, specification check | The specification asks for path identities to be rechecked before publishing. The workspace path was not rechecked before promotion. | Promotion compares the workspace path with the opened workspace descriptor and refuses a mismatch with SNAPSHOT_CHANGED. | `tests/test_transactions.py` PathIdentity fails on the old code (bundle published into the moved workspace) and passes on the fix. |

| T-1 | author, Python 3.11 run | Test driver only: the parent could read the pause marker before the child had written its process id. | The driver writes the marker under a temporary name and renames it into place. | The 21 interruption subtests ran three times in a row on Python 3.11 without error. |

No oracle expectation was changed for any of these fixes.

## Candidate reviews

### Review 1 (v0.1.0): rework

Each finding was reproduced on v0.1.0 first. The 37 cases in [`tests/oracle/regressions-v0.1.1.json`](../tests/oracle/regressions-v0.1.1.json) were frozen before any v0.1.1 code change. On the v0.1.0 code, 25 of them fail; the other 12 pass there because they record behavior that must not change. The original oracle files are unchanged.

| ID | Finding | Fix | Regression |
|---|---|---|---|
| F-01 | A list or dict as `sender` or `recipient` raised TypeError and printed a traceback instead of INPUT_SCHEMA. | The type is checked before the value is looked up in the set of participants. | R001 to R015: plan and archive, list and dict, both fields; a recomputed-hash bundle through verify, get and restore; other compound values and a two-fault case. |
| F-02 | When the new stage directory could not be opened, it stayed in the workspace. A umask of 0777 caused the same failure. | The stage constructor removes its own directory when the open or the owner check fails. Write commands set the umask to 0077 and set modes 0700 and 0600 explicitly. | R016 to R019 |
| F-03 | The privacy scanner skipped its own file. | The scanner was rewritten without any exemption. It scans its own file and every file name. | R036, R037, and the scanner self-test |
| F-04 | The privacy scanner contained over-specific rules and comments that do not belong in a public repository. | The new scanner has only generic rules. Private terms and patterns are loaded from files outside the repository. | a scan with the external rule files |
| F-05 | Every archive needed room for one more workspace entry, even when it created nothing. | Room is reserved only right before a stage is created. The lock is created only if it fits within the bound. | R020 to R030 |
| F-06 | A non-empty lock file was accepted. | An existing lock must be empty, single-link, owned and without special mode bits. It is never written. | R031 to R034 |
| E-01 | The limitations said a restored subset can never be planned. A self-contained subset plans normally. | Wording corrected in the limitations. | R035 |
| E-02 | The diagram said the bundle is never modified afterward. | The label now says the lab does not change it afterward. | text only |
| E-03 | The authorship wording needed a repository-specific decision. | Generic wording proposed in the README, pending that decision. | text only |

### Review 2 (v0.1.1): rework

The earlier fixes were confirmed. Each new finding was reproduced on v0.1.1 first. The 22 cases in [`tests/oracle/regressions-v0.1.2.json`](../tests/oracle/regressions-v0.1.2.json) were frozen before any v0.1.2 code change. On the v0.1.1 code, 18 of them fail; the other 4 are controls. The earlier oracle files are unchanged.

| ID | Finding | Fix | Regression |
|---|---|---|---|
| F-07 | When `fchmod` failed on a new lock, or `fstat` failed on an existing lock or on a just-opened directory, the descriptor stayed open. | Each descriptor is closed on any failure from the moment it is opened. An existing lock is never changed; a new empty lock may stay, and it is valid. | R101 to R104: descriptor count, umask and lock identity checked over three calls each |
| F-08 | An IPv4-shaped number with a leading zero made the privacy scanner raise ValueError. | A dotted quad with a leading zero is reported as ambiguous and never parsed. | R105 to R111 |
| F-09 | When a private rule file was configured but missing, unreadable, malformed or empty, the scanner ran the public rules only and passed. | A configured file must load and hold a usable entry. Otherwise the scan stops with exit 2 and names only the variable. | R112 to R122 |
| E-04 | The text-pass inventory did not match the final tree for two files changed after the pass. | The inventory is generated last, from the final tree, and separates text edits from later changes. | delivery evidence |

The scanner now accepts only exact reviewed findings listed in `tests/privacy_reviewed.json`: one rule, one path, one line and the line's sha256. The four entries are the synthetic inputs of the frozen F-08 cases.

| ID | Found by | Defect | Fix |
|---|---|---|---|
| T-2 | author | Test setup only: repetitions of the new-lock cases found the lock left by the first repetition. | The driver removes the lock before each repetition of those cases. |

### Review 3 (v0.1.2): rework

The product passed. All four findings are in the privacy scanner. Each was reproduced on v0.1.2 first. The 31 cases in [`tests/oracle/regressions-v0.1.3.json`](../tests/oracle/regressions-v0.1.3.json) were frozen before any v0.1.3 code change. On the v0.1.2 code, 21 of them fail; the other 10 are controls. The earlier oracle files are unchanged.

| ID | Finding | Fix | Regression |
|---|---|---|---|
| F-10 | A scan that read only part of the tree still reported a clean result. A missing root, a regular file as root or an empty directory gave exit 0, an unreadable subdirectory was skipped in silence, and an unreadable root raised a traceback. | The root must be an existing readable directory that is not a symlink and holds at least one file. The walk raises on any listing, inspection or read failure, and a tracked path missing from disk is refused. Incomplete scans exit 3. | R201 to R212 |
| F-11 | A dotted quad written with decimal digits outside ASCII raised an error from the address parser. | Such a quad is reported as ambiguous and never parsed, like one with a leading zero. | R213 to R217 |
| F-12 | A denylist entry the matcher could never match was counted as loaded, and a pattern with an enormous repetition count raised an error instead of a configuration failure. | Entries must be one to three words that the matcher can match; anything else refuses the configuration. Phrases now match whatever whitespace separates the words. Compile failures, overflow included, exit 2 naming only the variable. | R218 to R226 |
| F-13 | A file whose name carried a private term was reported with that term in the path. | A finding for a private rule, or one whose path matches a private rule, prints a digest of the path instead. No output can carry a configured term, a configured pattern or a path that matches one. | R227 to R231 |

Exit codes are now explicit: 0 complete and nothing new, 1 findings, 2 configuration or root refused, 3 scan incomplete.

### Review 4 (v0.1.3): rework

The product passed again. Both findings are in the privacy scanner. Each was reproduced on v0.1.3 first, as an
unprivileged user, with the reviewer's own probes. The 41 cases in
[`tests/oracle/regressions-v0.1.4.json`](../tests/oracle/regressions-v0.1.4.json) were frozen before any v0.1.4
code change. On the v0.1.3 code, 25 of them fail; the other 16 are controls. The earlier oracle files are
unchanged.

| ID | Finding | Fix | Regression |
|---|---|---|---|
| F-14 | The scanner opened whatever it found. A named pipe in the tree, or one named by either private rule variable, left it waiting for a writer that never came, so the run hung instead of failing. | The scan opens every configured file without blocking, and each must be an ordinary file no larger than the bound it reads. An entry below the root that is neither an ordinary file nor a symbolic link stops the scan with exit 3. Symbolic links keep the documented behavior: the scan reads the name and never opens the target. | R301 to R314 |
| F-15 | The scanner trusted the reviewed-findings file. An object at the top level passed as an empty review and produced a clean result, and a field of the wrong type raised an error from inside the comparison. | The scan now validates the file before it reads the tree. It must hold a list of entries. Each entry carries exactly five fields of the right type: a known rule that is not a private one, a relative path inside the tree, a whole line number, a lowercase 64-character digest and a known reason. Duplicates are refused. Anything else exits 2. | R315 to R341 |

The author found four more cases the review did not list: a named pipe as the configured pattern file, a
symbolic link pointing at one, a tracked path replaced by a pipe, and a configured file past the size bound.

### Review 5 (v0.1.4): rework

The product passed again. One finding, in the privacy scanner, and it is the tail of the previous one: the
fix for F-15 checked the type of every field of a reviewed entry except the reason, which went straight to a
membership test. The 17 cases in
[`tests/oracle/regressions-v0.1.5.json`](../tests/oracle/regressions-v0.1.5.json) were frozen before any
v0.1.5 code change. On the v0.1.4 code 2 of them fail and 15 are controls. The earlier oracle files are
unchanged.

| ID | Finding | Fix | Regression |
|---|---|---|---|
| F-16 | A list or a mapping cannot be hashed, so a reason of either kind made the membership test raise an error. The program stopped with a traceback and the wrong exit code. A reason that was null, a number or a boolean reached that test too, and was refused only because those values happen to be hashable. | The scan now requires the reason to be text before it compares it, as it already did for every other field. A reviewed entry that fails is refused with exit 2 and a message that names the kind of fault and no value. | R401 to R410 |

The author swept the remaining fields for the same class of error and added seven cases, R411 to R417, for an
unhashable rule, path, line number and digest. All seven already passed on v0.1.4, because the earlier fix had
typed those four fields. They are kept as controls, so the sweep sits in the oracle as a result rather than as
a claim.

### License correction (v0.1.5-license-r1): narrow scanner change

Adding the license raised two findings of the scanner's own web-address rule, at lines 4 and 196 of the
unmodified Apache-2.0 text. Neither is a disclosure, and both were still real failures: the scan exited 1.
The repository accepts a finding only as an exact entry in
[`tests/privacy_reviewed.json`](../tests/privacy_reviewed.json), and the only reason code it held described a
synthetic scanner probe, which would have been a false label here. Rather than reuse it, or exempt the path,
the owner authorized one new reason code bound to one rule at one path.

The 10 cases in
[`tests/oracle/license-reason-v0.1.5-license-r2.json`](../tests/oracle/license-reason-v0.1.5-license-r2.json)
were frozen before the change. On the earlier code 6 of them fail and 4 are controls that have to keep
passing. The earlier oracle files are unchanged.

| ID | Finding | Fix | Regression |
|---|---|---|---|
| L-1 | The canonical license addresses in LICENSE were reported as new findings, so a repository carrying a standard license could not pass its own scan. | A reason code that is valid for one rule at one path only. It is not a path exemption: the rule still produces the finding, and the finding still has to be matched by an exact line number and an exact line digest. An entry that carries the reason for another rule or another path is refused with exit 2. | L501 to L506 |

One frozen row was wrong when it was frozen. L506 pinned its entry to a path outside the reason's own scope,
so the scan refuses it before staleness is ever considered. The frozen file is not edited. The corrected row
sits in
[`tests/oracle/license-reason-v0.1.5-license-r2-errata.json`](../tests/oracle/license-reason-v0.1.5-license-r2-errata.json)
with the reason. The property it was written to test still holds: an entry for something no longer in the tree
is stale rather than quietly accepted, and that is now tested inside the scope. The author found this when the
control set ran against the corrected code.
