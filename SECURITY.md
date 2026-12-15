# Security

This is an offline reference lab on synthetic data. It has no network access, no accounts and no secrets, and it handles no real records.

Please report a problem through a private GitHub security advisory on this repository. Useful reports name the commit, the exact input and the observed result.

What the code defends against, and what it does not, is described in [docs/threat-model.md](docs/threat-model.md) and [docs/known-limitations.md](docs/known-limitations.md). Three of those limits matter most. The CLI audit hook is an in-process guard, not a sandbox. The workspace is assumed private and cooperative. A bundle id is an integrity anchor, not a signature.

The repository runs two scans in CI: a privacy scan (`tests/privacy_scan.py`) and a credential-scan gate (`tests/credential_gate.py`, detect-secrets with default filters and with all default filters disabled, each against a reviewed baseline). The privacy scan has no exemption list. It accepts only the exact reviewed lines in `tests/privacy_reviewed.json`. The scan validates every configured input before it reads the tree. A file named by either variable, and the
reviewed-findings file, must each be an ordinary file no larger than the bound the program reads.
`tests/privacy_reviewed.json` must hold a list of entries whose fields all have the type and the form the scan
expects. An entry below the root that is neither an ordinary file nor a symbolic link stops the scan, and the
program never opens it. It stops with an error
when a configured private rule file cannot be used, when the tree could be read only in part, and when the root is not a readable directory holding at least one file. A finding never shows the matched text, and a file name that matches a private rule is reported as a digest. Both scans check what they detect. They are not a claim of a complete secret or privacy audit.
