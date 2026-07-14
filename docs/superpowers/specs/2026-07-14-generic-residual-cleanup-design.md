# Generic Residual Cleanup Design

**Date:** 2026-07-14

**Status:** Approved design; implementation has not started

## Problem

CleanApp currently removes only paths discovered by installation providers or bundled YAML rules. For an application without a deep-clean rule, the Applications provider records only the `.app` bundle. After deletion, `CleanupResult.remaining_paths` checks only those original paths, so `Remaining: no paths` means “all planned paths are gone,” not “a fresh residual scan found nothing.”

The Poe uninstall demonstrated the gap: `/Applications/Poe.app` was deleted successfully, while standard data under `~/Library/Application Support`, `Caches`, `HTTPStorages`, and `Preferences` remained undiscovered.

## Goal

Apply a generic three-stage cleanup workflow to every software source already supported by CleanApp:

- macOS Applications
- Homebrew formula and cask
- npm and pnpm global packages
- pipx and uv tools
- Cargo and Go binaries
- software identified by bundled YAML rules

The workflow must:

1. Perform the existing primary uninstall after its current preview and confirmation.
2. Run a fresh residual scan in approved application-data locations.
3. Show every confirmed deletable residual and ask for a second `y/Y` confirmation.
4. Delete only the confirmed residual paths.
5. Run a fresh verification scan and report remaining, review-only, and unverified items accurately.

## Non-goals

- Do not recursively search the entire home directory or filesystem.
- Do not enter Chrome, Safari, Firefox, Edge, VS Code, or any other unrelated application's data directory.
- Do not delete user documents, projects, downloads, cloud files, browser website data, Keychain items, Mail, or Messages.
- Do not treat shared package-manager stores and caches as one package's residuals.
- Do not automatically invoke `sudo` or weaken the existing protected-path policy.
- Do not claim that every possible file on disk has been attributed to the removed software.
- Do not add per-application rules as the primary solution to this problem.

The accurate product promise is:

> CleanApp performs an identity-linked scan of supported user, XDG, package-tool, and `/Library` residual locations.

## Considered Approaches

### Chosen: approved roots plus identity matching

Enumerate only direct children of approved residual roots. Match candidates using captured bundle identifiers, package identifiers, executable names, exact application names, and source-owned paths.

This approach has bounded runtime, deterministic coverage, and a testable safety boundary. It finds standard application and command-line-tool residuals without entering unrelated application directories.

### Rejected: Spotlight or metadata-wide search

Spotlight can cover more locations quickly, but its index can be incomplete or stale. It also returns nested browser origins, user documents, and unrelated same-name files, making the result unsuitable for a single `y/Y` deletion prompt.

### Rejected: recursive filesystem name search

A recursive `find` or `rglob` maximizes superficial coverage but violates the confirmed safety requirements. It can match source repositories, user documents, browser profiles, shared caches, and short generic names such as `go`.

## Architecture

### End-to-end data flow

```text
Capture identity before deletion
        ↓
Primary analyze → preview → confirm → uninstall
        ↓
Residual scan #2 using the saved identity
        ↓
Display confirmed, review-only, and unverified results
        ↓
Second y/N prompt for confirmed candidates only
        ↓
Delete confirmed residual paths without rerunning package managers
        ↓
Fresh verification scan #3
        ↓
Report confirmed residuals, review-only matches, inaccessible roots,
original planned paths that still exist, and related running processes
```

Interactive selection and `cleanapp remove NAME` must share this workflow.

### Data models

Add the following models to `cleanapp/models.py`:

```python
@dataclass(frozen=True, slots=True)
class ResidualIdentity:
    names: frozenset[str]
    bundle_ids: frozenset[str]
    package_ids: frozenset[str]
    executables: frozenset[str]
    sources: frozenset[Source]
    owned_paths: frozenset[Path] = frozenset()


@dataclass(frozen=True, slots=True)
class ResidualCandidate:
    path: Path
    evidence: str
    system_level: bool
    device: int
    inode: int
    file_type: int


@dataclass(slots=True)
class ResidualScan:
    confirmed: list[ResidualCandidate] = field(default_factory=list)
    review_only: list[ResidualCandidate] = field(default_factory=list)
    inaccessible_roots: list[Path] = field(default_factory=list)
    running_pids: list[int] = field(default_factory=list)
```

Residual identity is deliberately separate from `Software.identifiers`. The existing identifiers can become package-manager uninstall arguments; inserting bundle IDs there could cause commands such as `brew uninstall --cask com.vendor.app`.

### Residual scanner

Create `cleanapp/residual_scanner.py` with two public interfaces:

```python
def capture_identity(software: Software, rule: Rule | None) -> ResidualIdentity:
    ...


class ResidualScanner:
    def scan(self, identity: ResidualIdentity) -> ResidualScan:
        ...
```

The module owns identity capture, root discovery, direct-child enumeration, candidate classification, parent-child deduplication, and inaccessible-root reporting. It never deletes files.

### Residual remover

Keep `Remover.remove()` as the primary uninstall operation. Add a separate method:

```python
def remove_residuals(
    self,
    name: str,
    candidates: list[ResidualCandidate],
) -> CleanupResult:
    ...
```

The method deletes only the confirmed paths passed to it. It must not rerun Homebrew, npm, pnpm, pipx, uv, Cargo, or any other provider action.

### CLI orchestration

Extend `_confirm_and_remove()` in `cleanapp/cli.py` to:

1. Capture identity before any `.app`, package, executable, or rule path is removed.
2. Preserve the existing primary preview and confirmation.
3. Execute the existing primary removal.
4. Run residual scan #2 even if primary removal completed with warnings.
5. Display the complete residual result.
6. Ask a second question only when confirmed candidates exist.
7. Delete confirmed candidates only after `y/Y`.
8. Always run fresh verification scan #3 for a real primary removal.
9. Combine scan #3 with original primary paths that still exist and the latest related-process check.
10. Render a truthful final status.

## Identity Capture

Identity must be captured before primary deletion.

### Applications and Homebrew casks

For each `.app` path, read its main `Contents/Info.plist` directly and collect:

- `CFBundleIdentifier`
- `CFBundleName`
- `CFBundleDisplayName`
- `CFBundleExecutable`
- bundle IDs for explicitly supported target-linked embedded helpers, XPC services, app extensions, and login items

Bundle IDs remain byte-exact. Human-readable names may use Unicode normalization and case-insensitive comparison.

Embedded metadata is limited to direct `.app` children of `Contents/Frameworks`, direct `.xpc` children of `Contents/XPCServices`, direct `.appex` children of `Contents/PlugIns`, and direct `.app` children of `Contents/Library/LoginItems`. An embedded bundle is captured only when its bundle ID equals the main bundle ID or begins with it followed by `.`, `-`, or `_`. Foreign framework and resource metadata, including shared Sparkle or Sentry identities, is discarded; identity capture never recursively traverses the app bundle.

`owned_paths` stores absolute, non-resolved paths recorded by `Software` plus concrete existing paths expanded from the matched rule. These paths remain separate from package identifiers.

### Homebrew formula and cask

Capture the exact formula/cask token, the full package name already reported by the provider, and any paths already present on `Software`. The first implementation does not add extra Homebrew metadata subprocesses.

The normal Homebrew uninstall remains the primary action. Generic cleanup does not replace it and does not automatically invoke cask `zap`.

### npm and pnpm

Capture the exact scoped package name and its unscoped leaf name as a weaker signal. Exported command names that are not already represented by `Software` or a rule are not guessed. Shared npm and pnpm stores are excluded.

### pipx and uv

Capture the tool/package name already represented by `Software`. Exported executable names and symlink targets that are not already represented are not guessed. Shared uv caches are excluded.

### Cargo and Go

For Cargo and Go, the current providers represent installed binaries as `Software` items. Capture that exact binary name and its recorded path. Module identities that are not already represented are not guessed. Shared Cargo registry/git caches, Go build cache, and module cache are excluded.

### YAML rules

Capture rule name, slug, aliases, kill identities, and package identifiers. Rules remain the authoritative first layer; the generic scanner is a second-layer safety net.

All supported sources enter the residual workflow. A source with insufficient identity signals may produce review-only matches or no candidates; it must not broaden into substring or full-disk searching.

## Approved Scan Roots

The scanner enumerates direct children only. An unmatched child is never traversed.

### User-level macOS roots

```text
~/Library/Application Support
~/Library/Caches
~/Library/Preferences
~/Library/Preferences/ByHost
~/Library/Logs
~/Library/HTTPStorages
~/Library/Cookies
~/Library/WebKit
~/Library/Saved Application State
~/Library/Containers
~/Library/Group Containers
~/Library/Application Scripts
~/Library/LaunchAgents
~/Library/Services
~/Library/PreferencePanes
~/Library/QuickLook
```

### XDG and command-line roots

Resolve environment variables first, using the standard defaults only when unset:

```text
$XDG_CONFIG_HOME or ~/.config
$XDG_CACHE_HOME  or ~/.cache
$XDG_DATA_HOME   or ~/.local/share
$XDG_STATE_HOME  or ~/.local/state
```

Treat `~/.local/bin` as a separate user executable root. Only direct entries are considered, and the binary root is limited to executable files and symlinks associated with captured executable names.

A matching regular executable is confirmed only when its exact absolute path is in `owned_paths`. A matching symlink is confirmed only when its non-strict lexical target is equal to or below an owned installation path; this remains provable after the target is removed and the link becomes dangling. All other executable-name matches are review-only.

### Home-directory direct entries

The scanner may enumerate direct hidden children of `$HOME`, but never recurse from `$HOME`.

An entry such as `~/.tool-name` or `~/.tool-namerc` is confirmed only with an exact, sufficiently distinctive name and a second identity signal. Short or generic names remain review-only.

A direct HOME candidate is excluded if it equals or contains any approved root, using case-insensitive comparisons. This protects standard `.local`, `.config`, and `.cache` entries and custom nested roots such as `~/.vendor/config`.

The following are never deleted as whole files or directories:

```text
~/.zshrc
~/.bashrc
~/.bash_profile
~/.profile
~/.gitconfig
~/.ssh
~/.gnupg
~/.aws
~/.kube
```

Shell configuration cleanup is outside this feature unless an exact installer-owned marker can be proven in a future design.

### System-level roots

```text
/Library/Application Support
/Library/Caches
/Library/Preferences
/Library/Logs
/Library/LaunchAgents
/Library/LaunchDaemons
/Library/PrivilegedHelperTools
/Library/Frameworks
/Library/PreferencePanes
/Library/QuickLook
/Library/Spotlight
/Library/Internet Plug-Ins
/Library/Audio/Plug-Ins
/Library/Extensions
```

`/System` is never scanned or modified. Package receipts may be queried as metadata but are not directly deleted.

Each lexical root is paired with its canonical physical root. Roots that resolve to the same case-insensitive physical identity are scanned once and merge their cache, platform-managed, and system-scope metadata. Roots resolving below `/System` or `/usr` are rejected. Deletion approval rechecks that the lexical candidate parent is configured and its canonical physical parent still equals the approved physical root; the final candidate entry itself is never resolved.

System candidates require stronger evidence than user-level candidates. Lack of read permission makes a root unverified; lack of write permission marks a candidate as requiring administrator access. The feature never invokes `sudo` automatically.

## Candidate Classification

### Confirmed deletable

A path may enter the second `y/Y` deletion list when at least one strong ownership condition is met:

- the source/provider records the exact owned path;
- the basename exactly equals a captured bundle, helper, signing, package, or executable identifier;
- the basename begins with a captured bundle ID followed by a defined boundary such as `.`, `-`, or `_`;
- the path is a standard suffix of an exact bundle ID, such as `.plist`, `.savedState`, or `.binarycookies`;
- a standard application-data root contains a direct child exactly equal to the full application name, and the target also has a bundle or exact package identity;
- a launchd plist has an exact associated label and a target-linked program path;
- a regular executable exactly matches a captured executable and its exact path is source-owned, or a matching symlink points into a captured owned installation root.

### Review only

The scanner displays but never deletes these after a single `y/Y`:

- matches based only on a short or generic command name;
- direct home dotfiles with no second identity signal;
- display-name-only matches without a bundle or exact package identity;
- vendor-prefix or substring-only matches;
- shared App Group containers unless no other installed application claims the group;
- legacy paths whose ownership cannot be established.

For example, the name `go` alone cannot make `~/go` deletable.

### Excluded by policy

The scanner does not enter or delete:

- browser profiles or website-origin data;
- unrelated application-support or container directories;
- Documents, Desktop, Downloads, project repositories, cloud storage, or backups;
- Keychain, Mail, Messages, and user-created content;
- shared Homebrew, npm, pnpm, Cargo, Go, or uv caches and stores;
- system-managed extensions or login-item state that requires a platform API or vendor uninstaller.

## Other-application Isolation

When scanning `~/Library/Application Support`, the scanner sees direct entries such as `Poe` and `Google`.

- `Poe` can match the target identity and become a candidate.
- `Google` does not match, so the scanner never enters it.

Consequently, Chrome data such as `Google/Chrome/Default/IndexedDB/https_poe.com_0...` is not discovered or deleted. The same rule isolates Safari, Firefox, Edge, Brave, VS Code, and every other unrelated application directory.

## Deletion Safety

Every confirmed candidate must pass the existing protected-path validation and these additional checks:

1. Use `lstat`; never follow a symlink to delete its destination.
2. Confirm the candidate's configured lexical parent and canonical physical parent still identify the same approved root and that the candidate is not that root or an ancestor of another approved root.
3. Record device, inode, and file type during scan #2.
4. Recheck device, inode, and file type immediately before deletion.
5. Refuse deletion if the object changed after preview.
6. Collapse child candidates when a confirmed parent directory already covers them.
7. Continue after individual failures and record each failure.
8. Do not retry any package-manager action during residual deletion.
9. Do not automatically elevate privileges.

System extensions, modern login items, and other system-managed components must use their platform API or vendor uninstaller. Raw file deletion is not used when it would leave registered system state behind.

## CLI Behavior

### Primary confirmation

The existing first preview and `Confirm deletion? (Y/N)` remain. Only `y/Y` performs the primary uninstall. A declined primary uninstall ends the workflow.

### Residual scan #2

After a real primary uninstall, scan #2 always runs and prints complete groups:

```text
Residual scan #2

Confirmed deletable:
  [user]   37 MB  ~/Library/Application Support/Poe
  [admin]   8 KB  /Library/PrivilegedHelperTools/...

Review only (will NOT be deleted by Y):
  ~/.short-name

Unverified:
  /Library/... — permission denied
```

Each confirmed item includes its path, scope, size, file/directory count, evidence, and permission status.

If confirmed candidates exist, prompt:

```text
Delete N confirmed residual paths? (y/N)
```

Only `y/Y` deletes. Every other response declines residual deletion.

### Verification scan #3

For every real primary uninstall, scan #3 runs from the approved roots regardless of whether:

- scan #2 found nothing;
- the user accepted or declined residual deletion;
- some deletions failed;
- a root was inaccessible.

The verification report includes fresh scan results, original planned paths that still exist, and related running processes.

### Dry run

`--dry-run` remains zero-mutation:

- no process termination;
- no package-manager command;
- no file deletion;
- no second deletion confirmation.

It displays the primary plan plus currently detectable additional candidates, excluding duplicate primary paths, and states:

```text
Dry run only. Post-removal verification scan was not performed because no changes were made.
```

## Result Semantics

The final output must report these independent dimensions:

- confirmed residual paths;
- review-only matches;
- inaccessible/unverified roots;
- original planned paths that still exist;
- related running processes;
- primary and residual deletion failures.

The success statement is allowed only when:

```text
confirmed residuals = 0
unverified roots = 0
original planned paths remaining = 0
running processes = 0
```

If review-only items remain, say that all confirmed residuals were removed but manual-review items remain. If roots were inaccessible, say the scan was incomplete. Never use `Remaining: no paths` as a claim of comprehensive cleanup.

The accurate success wording is:

> No confirmed residuals remain in the supported, successfully scanned locations.

## Error Handling

- A provider failure continues to behave as it does today and is logged.
- Failure to read one residual root records that root as inaccessible and does not stop other roots.
- Failure to measure a candidate displays unknown size but does not broaden matching.
- A path that changes between scan and deletion is skipped as a safety failure.
- Permission-denied deletion continues with other candidates and appears again in scan #3.
- Primary package-manager failures are reported separately and are never silently retried by residual deletion.
- Scan #3 is not skipped because scan #2 or residual deletion encountered errors.

## Compatibility

- Existing `Remover.remove()` behavior and call sites remain unchanged.
- Existing providers still perform the primary uninstall through their current package commands.
- Interactive automation that previously supplied one `y` may now receive a second prompt; the second prompt defaults to `N`.
- `--dry-run` continues to make no changes.
- Rules remain supported and are supplemented, not replaced, by generic scanning.
- Runtime is bounded by direct-child enumeration of approved roots plus recursive measurement of matched candidates only.

## File Changes

- Create `cleanapp/residual_scanner.py` for identity capture and residual scanning.
- Modify `cleanapp/models.py` for residual identity, candidate, and scan result models.
- Modify `cleanapp/cli.py` for the three-stage workflow.
- Modify `cleanapp/remover.py` for confirmed residual path removal.
- Modify `cleanapp/reporter.py` for scan #2 and scan #3 reporting.
- Keep source providers unchanged in the first implementation; identity capture uses their existing `Software` fields, rule metadata, and `.app` Info.plist data.
- Create `tests/test_residual_scanner.py`.
- Extend `tests/test_cli.py`, `tests/test_analyzer_remover.py`, and provider tests.
- Update `README.md` and `README.zh-CN.md`.

## TDD Acceptance Matrix

Implementation must follow red-green-refactor. Each new behavior needs a test that is observed failing for the expected missing-feature reason before production code is written.

1. Capture `com.quora.poe.electron` before Poe.app is deleted.
2. Generate a residual identity for every existing `Source` enum value.
3. Discover the seven demonstrated Poe residual path groups without a Poe-specific rule.
4. Preserve Chrome's nested `https_poe.com` IndexedDB data.
5. Never recurse through Documents, projects, the full home directory, or unrelated application directories.
6. Prefer custom XDG environment roots over default paths.
7. Classify short-name matches such as `go` as review-only and never delete `~/go` from the name alone.
8. Exclude shared Homebrew, npm, pnpm, Cargo, Go, and uv caches.
9. Collapse child paths when a parent candidate is selected.
10. Unlink symlinks without deleting their targets.
11. Refuse deletion when inode, device, or file type changes after scan #2.
12. Mark system-level candidates as administrator-scoped.
13. Record unreadable roots as inaccessible and never report a complete scan.
14. Accept both `y` and `Y` at the residual confirmation.
15. Preserve every residual when the second answer is not `y/Y`.
16. Run a fresh scan #3 after acceptance, refusal, no candidates, and partial failure.
17. Avoid a second prompt when there are no confirmed candidates.
18. Never rerun a package-manager command during residual deletion.
19. Continue after one residual deletion fails and rediscover the remaining path in scan #3.
20. Keep `--dry-run` zero-mutation and free of a residual deletion prompt.
21. Avoid successful-cleanup wording when residuals, processes, or unverified roots remain.
22. Preserve all existing tests, wheel construction, and `uvx --from . cleanapp --version` startup verification.

## Acceptance Criteria

- Every currently supported installation source enters the same three-stage workflow.
- Poe's demonstrated standard residuals are discovered without adding `poe.yaml`.
- Chrome's Poe website data remains untouched.
- Only confirmed candidates are deletable after the second `y/Y` prompt.
- Weak and ambiguous matches are visible but not deleted.
- Shared package stores and other application directories are not traversed.
- System-level candidates are listed, never silently elevated, and accurately reported if permission blocks deletion.
- A fresh third scan determines the final result.
- Final messaging distinguishes verified clean scope, remaining confirmed paths, review-only matches, and incomplete scans.

## References

- [Apple Info.plist Core Foundation keys](https://developer.apple.com/library/archive/documentation/General/Reference/InfoPlistKeyReference/Articles/CoreFoundationKeys.html)
- [Apple macOS directory conventions](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/FileSystemProgrammingGuide/MacOSXDirectories/MacOSXDirectories.html)
- [Apple App Sandbox containers](https://developer.apple.com/documentation/security/accessing-files-from-the-macos-app-sandbox)
- [Apple App Groups entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.application-groups)
- [Apple code-signing requirements](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements)
- [Apple launchd job locations](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html)
- [Apple System Integrity Protection](https://support.apple.com/en-us/102149)
- [XDG Base Directory specification](https://specifications.freedesktop.org/basedir/)
- [Homebrew Cask uninstall and zap behavior](https://docs.brew.sh/Cask-Cookbook)
- [npm uninstall](https://docs.npmjs.com/uninstalling-packages-and-dependencies/)
- [pnpm remove](https://pnpm.io/cli/remove)
- [pipx CLI reference](https://pipx.pypa.io/stable/reference/cli/)
- [uv CLI reference](https://docs.astral.sh/uv/reference/cli/)
- [Cargo uninstall](https://doc.rust-lang.org/cargo/commands/cargo-uninstall.html)
- [Go installation management](https://go.dev/doc/manage-install)
