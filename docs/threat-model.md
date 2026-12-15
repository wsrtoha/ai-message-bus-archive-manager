# Threat model

## Assets

- The original bytes of every source message, which the lab must never change.
- The bytes of every published bundle, which the lab must never change after promotion.
- The truthfulness of each output: an eligible thread must really pass the rules, and VALID or RESTORED must mean every byte was checked.

## Trust boundaries

| Party | Trusted for | Not trusted for |
|---|---|---|
| Caller | choosing paths and the expected id | the content of the source or of a bundle |
| Source files | nothing | every byte is parsed under bounds |
| Bundle files | nothing | every byte is checked again on every read command |
| Workspace | being private and cooperative | its entries: anything the lab did not create is left alone |
| Operating system | file semantics, `flock`, `renameat2` | power-loss durability |

## What the lab defends against

| Threat | Defense |
|---|---|
| Oversized or deeply nested input | entry count before any read (I-3), bounded reads, a lexical preflight before the JSON decoder |
| Parser tricks: duplicate keys, floats, NaN, long integers, control characters, surrogates, byte order marks | strict decoder with hooks and an explicit character check (I-4) |
| Symlinks, hard links, devices, hidden files, traversal | no-follow opens relative to directory descriptors, type and link-count checks, a strict file-name pattern |
| A thread archived while another thread still points at it | cross-thread reasons retain every target |
| A corrupted, truncated, renamed or extra file in a bundle | full verification before any output |
| A bundle rewritten with recomputed digests | detected only with a trusted `--expected-id`; documented as a limit |
| Two writers on one workspace | exclusive nonblocking `flock`; the second gets BUSY |
| A crash during archive or restore | private stage and no-clobber promotion: either no final object or a complete verified one |
| A late entry at the destination | `renameat2(RENAME_NOREPLACE)`; the entry is never touched |
| Source changes while a command runs | listing, identity and byte recheck before output or promotion |
| The workspace path swapped before promotion | path identity recheck against the opened descriptor |
| Network or process calls from the CLI | audit hook (in-process only) |

## Out of scope

A malicious operating system or administrator, hostile processes of the same user racing the namespace, disk failure, remote filesystems, cryptographic signing and power-loss guarantees.
