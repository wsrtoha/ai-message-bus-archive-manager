# Bundle format

A bundle is a plain directory, inspired by BagIt. It does not claim conformance with RFC 8493.

```text
bundle-<id>/
  data/Mnnnnnn.json          original bytes of every message of the eligible threads
  manifest-sha256.txt        one line per data file: <sha256>, two spaces, data/<name>, LF; sorted by path
  index.json                 canonical JSON, see below
  tagmanifest-sha256.txt     the same line format for index.json, then manifest-sha256.txt
```

There are no timestamps, optional files or compression. The bundle id is the SHA-256 of the tag manifest bytes, and the directory name must carry that id.

`index.json` has exactly the keys `format_version` (`1.0`), `source_sha256`, `manifest_sha256` and `threads`. `threads` is sorted by thread id. Each entry has exactly `thread_id` and `messages`. Each message has exactly `id`, `sequence`, `size`, `sha256` and `path`, with `path` equal to `data/` plus the id plus `.json`, sorted by sequence and then id. The file is serialized like every CLI output: sorted keys, no spaces, ASCII only, one trailing LF.

Because `source_sha256` is part of the index, two different snapshots always give different bundle ids, even when only a retained thread changed.

## What verify checks

`verify`, `get` and `restore` run the full check before they return anything:

1. The directory name is `bundle-` and 64 lowercase hex digits; stage names are refused.
2. The top level holds exactly the four entries, `data` is a real directory and the files are regular files with one link.
3. The tag manifest hash equals the directory id and, when given, `--expected-id`.
4. The tag manifest, manifest and index match each other byte for byte. The index is canonical and has no unknown fields.
5. The data files are exactly the files that the manifest and index list. Each has the listed size and digest and passes the same parser and schema as a source file. Its id, thread and sequence match the index.
6. Ids and sequences are unique. Every reference inside the bundle points to an earlier message of the same thread. A reference between two archived threads is a defect. A missing parent is a defect, except for a NOTE reply. Explicit reference fields may name ids outside the bundle; those are checked for syntax only and are not called verified history.
7. The classifier runs again over the archived threads, and every thread must be eligible.
8. The directory listings are read again; a change is SNAPSHOT_CHANGED.

Metadata files are read with a 2 MiB bound, data files with the source bounds.

## Writing a bundle

`archive` builds the bundle from its own verified plan, never from a plan supplied by the caller. Under the workspace lock it:

1. checks that one new entry fits within the workspace bound;
2. creates a private stage `.stage-<random>` (mode 0700) and writes every file exclusively (mode 0600), with an fsync for each file and directory;
3. verifies the staged tree against the expected id;
4. reads the source again and refuses any drift;
5. checks that the workspace path still names the opened directory;
6. promotes the stage with `renameat2(RENAME_NOREPLACE)`, relative to the opened workspace, and fsyncs the workspace.

After a handled error, the lab removes only its own stage. After a crash, a stage stays where it is; later runs ignore it and never delete unknown entries. `restore` follows the same steps, writes flat data files only and checks the exact file set and digests before promotion.

## What the id does not prove

The id is an integrity anchor. It is not a signature and says nothing about who wrote the bundle. Someone who can rewrite every file can recompute every digest and rename the directory; only a trusted `--expected-id` from elsewhere detects that.
