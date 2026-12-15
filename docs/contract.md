# Command and output contract

## Input snapshot

`--source` names a local directory of flat regular files named `Mnnnnnn.json`. The lab does not recurse, and it refuses any other entry with INPUT_PATH. That covers subdirectories, symlinks, devices and pipes, hidden files and other names or extensions. It also covers files with more than one hard link or with a setuid, setgid or sticky bit.

Each file holds exactly one JSON object in strict UTF-8 without a byte order mark. The parser runs a lexical preflight before decoding. The preflight bounds nesting depth, rejects unescaped control characters inside strings, and rejects float tokens and integer tokens longer than ten digits. Duplicate keys at any depth, NaN, Infinity, trailing data and booleans in place of integers are refused. Decoded control characters U+0000 to U+001F are refused in every key and string. LF and TAB are allowed only inside `text`. Surrogate code points are refused everywhere.

| Field | Rule |
|---|---|
| `schema_version` | the string `1.0` |
| `message_id` | `M` and six digits; equals the file name without `.json` |
| `thread_id` | `T` and six digits |
| `sequence` | integer 1 to 2147483647, unique across the snapshot; the only source of order |
| `sender`, `recipient` | `north`, `south`, `east` or `west` |
| `type` | REQUEST, RESPONSE, ACK, CLOSE, REOPEN or NOTE |
| `in_reply_to` | a message id or null |
| `status` | null for REQUEST, NOTE, REOPEN and CLOSE; COMPLETED, HOLD or ERROR for RESPONSE; RECEIVED or REJECTED for ACK |
| `references` | exactly `evidence`, `recovery`, `continuation` and `dependencies`, each a list of unique message ids |
| `text` | fictional prose; never searched for references |

Every referenced id, `in_reply_to` included, must name exactly one message with a smaller sequence in the same snapshot. A dangling, forward or self reference, or a repeated sequence, refuses the whole snapshot with INPUT_SCHEMA. An empty snapshot is valid.

### Bounds

| Bound | Limit | Code when exceeded |
|---|---|---|
| Entries in the source directory | 2048 (counted before any file is opened) | INPUT_LIMIT |
| Bytes per message file | 65536 | INPUT_LIMIT |
| Bytes in all message files | 67108864 | INPUT_LIMIT |
| JSON nesting depth | 8 | INPUT_LIMIT |
| References per field | 32 | INPUT_LIMIT |
| UTF-8 bytes of `text` | 4096 | INPUT_LIMIT |
| Integer token length | 10 digits | INPUT_SCHEMA |
| Resolved absolute path | 4096 bytes | INPUT_PATH |
| Basename created by the lab | 128 bytes | INPUT_PATH |
| Direct entries in a workspace | 4096, lock and stages included | INPUT_LIMIT |

## Commands

| Command | Writes | Success object |
|---|---|---|
| `plan --source DIR` | nothing | `{"command":"plan","eligible":[T-id],"retained":[{"thread_id":T-id,"reasons":[reason]}],"counts":{"threads":n,"eligible":n,"retained":n,"messages_selected":n},"bytes_selected":n,"source_sha256":hex}` |
| `archive --source DIR --workspace DIR` | one new bundle directory | the plan keys with `"command":"archive"`, plus `"bundle_id":hex or null` and `"result"`: CREATED, EXISTING or NO_ELIGIBLE |
| `verify --bundle DIR [--expected-id HEX]` | nothing | `{"command":"verify","bundle_id":hex,"threads":n,"messages":n,"bytes":n,"result":"VALID"}` |
| `get --bundle DIR (--message M-id \| --thread T-id) [--expected-id HEX]` | nothing | `{"command":"get","bundle_id":hex,"records":[{"id":M-id,"sha256":hex,"bytes_base64":string}]}` |
| `restore --bundle DIR --workspace DIR --target NAME [--expected-id HEX]` | one new directory | `{"command":"restore","bundle_id":hex,"target":NAME,"messages":n,"bytes":n,"result":"RESTORED"}` |

Every object is printed as `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)` plus LF. Arrays are sorted by id. `source_sha256` is the SHA-256 of the canonical JSON list of `{"name","sha256","size"}` for every source file, sorted by name. `bytes_selected` is the sum of the original file sizes of the eligible threads. `get --thread` returns the thread's messages in ascending sequence order, in standard base64 with padding and no line breaks.

`archive` returns NO_ELIGIBLE and creates nothing when no thread is eligible, apart from the lock. It returns EXISTING when an identical bundle is already in the workspace. The workspace must be an existing directory owned by the caller, with mode 0700 and no symlink in its path. It must not be the source or overlap it. A restore workspace may contain the bundle, but it must not lie inside the bundle. `--target` must match `[a-z][a-z0-9-]{0,47}`, must not start with `bundle-` and must not exist, even as an empty directory.

### Workspace lock and capacity

The lock is `.archive.lock` in the workspace. An existing lock must be a regular, empty file with one link, owned by the caller and without setuid, setgid or sticky bits. Anything else is INPUT_PATH, and the lab never writes, truncates or changes it. A missing lock is created with mode 0600, but only if the workspace then still holds at most 4096 entries. Under the lock, a workspace that already holds more than 4096 entries is refused with INPUT_LIMIT. Room for one more entry is checked only right before a command creates its staging directory, so EXISTING and NO_ELIGIBLE need no spare entry. New directories get mode 0700 and new files 0600 whatever the caller's umask.

## Errors

A handled error prints `{"error":{"code":CODE,"detail_code":DETAIL}}` and nothing on stderr. Each code has exactly one detail.

| Exit | Code | Detail | When |
|---|---|---|---|
| 2 | INPUT_SCHEMA | INVALID_INPUT | command-line grammar, selector or id syntax; source encoding, JSON, schema or graph |
| 2 | INPUT_LIMIT | BOUND_EXCEEDED | a source or workspace bound |
| 2 | INPUT_PATH | UNSAFE_PATH | an unsafe caller path, source entry, workspace or target name, or an overlap |
| 3 | SNAPSHOT_CHANGED | DRIFT | a change detected while a command runs |
| 3 | BUSY | LOCK_HELD | another process holds the workspace lock |
| 3 | BUNDLE_INTEGRITY | INVALID_BUNDLE | any bundle defect, including an entry already at the final bundle name that is not an identical bundle |
| 3 | TARGET_EXISTS | NAME_OCCUPIED | the restore target exists, or promotion meets an entry that appeared late |
| 3 | IO_ERROR | IO_FAILED | an operating-system failure, including a missing `renameat2` |
| 4 | NOT_FOUND | SELECTOR_ABSENT | the verified bundle has no such message or thread |

A process that is killed, or whose stdout is closed or broken, cannot promise a complete object. A broken stdout exits 1 with nothing on stderr.

### Which error wins

When several faults are present, the first step in this order decides:

1. Command-line syntax, selectors and `--expected-id`.
2. Caller paths: syntax, symlink components, length, existence, the bundle directory name, the restore target name, overlaps.
3. Write commands only: workspace owner and mode, then the lock (creating it only if it fits within the bound), then a workspace that already exceeds the bound.
4. The source or the bundle. Source entries are counted first (I-3), then checked in name order: path safety, size and running total, then parser and schema. Graph consistency is checked after the last file.
5. The destination or selector, then room for one new entry when the command creates one, then the operation itself.

## Clarifications applied

These five readings of the specification were fixed before implementation and are covered by tests:

- **I-1** INCOMPLETE_RESPONSE and REJECTED_ACK apply only when the parent has exactly one child. With two or more children, only the DUPLICATE reason applies to that parent. MISSING_ACK still applies to every COMPLETED RESPONSE without an ACK.
- **I-2** An entry already at the final bundle name that is not an identical bundle (empty directory, symlink, file or corrupt bundle) gives BUNDLE_INTEGRITY and is left untouched. TARGET_EXISTS is used when an entry appears between that check and promotion, and for restore targets.
- **I-3** The source listing stops at 2049 entries. More than 2048 gives INPUT_LIMIT before any file is opened. The workspace count stops at 4097.
- **I-4** Control characters are refused in every key and string. LF and TAB are allowed only in `text`.
- **I-5** `renameat2` is looked up through `ctypes.CDLL(None, use_errno=True)`. A missing symbol is IO_ERROR. EEXIST and ENOTEMPTY are TARGET_EXISTS. ENOSYS, EINVAL, EOPNOTSUPP, EXDEV and every other errno are IO_ERROR. The competing entry is never changed.
