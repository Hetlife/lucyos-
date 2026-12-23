# 22 — Sensitive data security (Phase S)

**Status:** PROPOSED 2026-12-23, requested by the owner. Nothing here is built. TR-S-01 ratifies it.
**Basis:** `main` @ `bc5d923`, read and probed in a cloud sandbox. Lucy-den was not reachable, so its disk encryption, permissions and backup passphrase are UNKNOWN.

## 1. In plain words
Lucy OS gets one locked store for sensitive company information, the **vault**. Files in it are encrypted one by one, each company has its own keys, and every opening passes a gate and is recorded. Tasks, chat, memory and reports only ever see a reference such as `VLT-…`, never the content. No real sensitive file goes in until the go-live gate in section 8 passes.

**What "military grade" means here.** It is a sales phrase, not a standard. The real one is the US NSA's CNSA 2.0 list for national security systems (AES-256, ML-KEM-1024, ML-DSA-87, SHA-384/512), used inside separately validated products. We will not claim that. Our target is modern, publicly reviewed encryption, keys held in hardware where possible, least access, a tamper-evident record, tested recovery and an outside review. Most real leaks come from a stolen login, a file sent to the wrong place or a lost key, so the gates matter as much as the cipher.

## 2. What exists and what is missing
| Area | Today | Gap | Order |
|---|---|---|---|
| Data classes | `PUBLIC/INTERNAL/CONFIDENTIAL/SECRET` on tasks, skills; `model_gateway` allows only PUBLIC | `worker._do_work` ignores the class before `run_cloud`: with a stubbed cloud command, CONFIDENTIAL and SECRET tasks of class A and B were all sent (ISSUE-051) | TR-S-02 |
| Detection | keys, tokens, passwords, cards are caught by `security.scan_text` | PAN, GSTIN, Aadhaar and ordinary bank account numbers are not (ISSUE-052) | TR-S-04 |
| State on disk | `AION_HOME` is 0700 | database and files inside are plain text; no check for disk encryption | TR-S-03 |
| Backups | optional encryption | plain when no passphrase is set, and `health` still reports OK (ISSUE-053). The cipher is assembled in-house from HMAC and has had no outside review | TR-S-03, TR-S-05 |
| Passwords and tokens | one 0600 `secrets.env`; encrypted escrow copy (TR-2-06) | flat namespace, plain text on disk | TR-5-07, TR-S-03 |
| Sensitive documents | nowhere to put them | no store, no per-company keys | TR-S-05, TR-S-06 |
| Approvals | exact `APPROVE <ID>` grammar | not bound to the exact action (ISSUE-032) | TR-S-07 |
| Audit | `aion audit-export` hash-chains an export | live `events` rows can be edited before export; no record of reads | TR-S-08 |

## 3. What goes where
| Class | Examples | Stored | May leave the machine |
|---|---|---|---|
| PUBLIC | published material | anywhere | yes |
| INTERNAL | task titles, schedules without client detail | Lucy OS database | to the configured AI worker, as today |
| CONFIDENTIAL | client files, drawings, BOQs, rates, bills, GST papers, contracts, staff records | company vault; database holds the reference only | only by an approval for that file, that destination and that purpose |
| SECRET | bank details, identity documents, signed agreements under NDA, recovery material | owner vault | never to any AI service or chat; the owner opens it in person |

**Never stored, in any class:** OTPs, card numbers with CVV, net-banking or email passwords. Those belong in a password manager. API tokens stay in the existing secret store; the vault is not a second one.
Nothing sensitive enters Git, whether a repository is private or not. Unlabelled files default to CONFIDENTIAL. A class may be raised by anyone and lowered only by the owner.

## 4. Layers
```
1 Host        full-disk encryption, screen lock, updates, no public ports, separate OS user for Lucy OS
2 Identity    owner on an enrolled device; each agent runs under a named, narrow role
3 Isolation   company -> project scope (Phase 5); a separate key per company
4 Vault       one encrypted file per item; opaque names; index row in the canonical database
5 Gate        class + scope + purpose + approval checked before every open, export or share
6 Outbound    one check in front of every AI service, chat, Drive, email and backup path
7 Record      append-only, hash-chained log of every request, including refusals
8 Recovery    encrypted off-machine backup, offline recovery key, rehearsed restore
```
A failure or a missing answer at any layer means **refuse**, never continue.

## 5. Vault design
- **Location:** `<AION_HOME>/vault/<workspace>/<opaque id>.age`, directories 0700, files 0600. File names reveal nothing.
- **Index:** one additive table in the canonical SQLite (`vault_items`: id, workspace, project, class, sha256 of the ciphertext, size, created, retention date, status). No title, client name or content. The human label is encrypted with the file.
- **Encryption:** a maintained, publicly specified tool, not our own cipher. Proposed: [`age`](https://github.com/FiloSottile/age), called as a program through one wrapper, so the core stays standard-library only. Its [format](https://github.com/C2SP/C2SP/blob/main/age.md) uses a fresh 128-bit file key, HKDF-SHA-256 and ChaCha20-Poly1305, and has a post-quantum recipient type (ML-KEM-768 with X25519). It is therefore **not** CNSA 2.0 or AES-256. If a client contract demands AES-256 or a FIPS-validated module, TR-S-05 must choose another tool; the wrapper keeps that a one-place change.
- **Authenticity:** `age` does not prove who created a file. The index hash and the access record cover that, so both are checked on open.
- **Plaintext:** decrypted to memory or a private temporary directory, removed after use. Removal on an SSD is not guaranteed erasure, which is why full-disk encryption is a prerequisite.

### Keys
| Key | Opens | Kept |
|---|---|---|
| Company key, one per workspace | that company's CONFIDENTIAL items | bound to the machine's TPM or Secure Enclave if TR-S-05 proves it works there; otherwise a 0600 file on the encrypted disk |
| Owner key | SECRET items | hardware key or passphrase; never available to unattended work |
| Recovery key | everything | offline, two copies in two places; private half never on a Lucy OS machine |

Every item is encrypted to its own key and the recovery key. **If all keys are lost, the data is gone; nobody can reset it.** Rotate yearly and whenever a device or person with access leaves.

## 6. Gates and protocols
1. **Store:** label the class and company, encrypt, re-open to verify, record, then the owner deletes the original.
2. **Open:** scope match, stated purpose, role allowed, item hash intact. SECRET also needs the owner present.
3. **Send out:** an approval bound to a hash of `item + version + destination + purpose`, single use, expires in 24 hours. Any change voids it.
4. **Unattended work:** CONFIDENTIAL only, inside one company, never outbound.
5. **Emergency lock:** `aion vault lock` stops every open at once and works without network or AI. Unlocking needs the owner at the machine.
6. **Lost device or suspected leak:** lock, revoke the device and tokens, keep the record, rotate keys, list affected items from the log, then decide on notices (section 9).
7. **Leaving or closing:** removing a person or company revokes the key. Erasure means destroying every copy of the item, including backups at the end of their retention.

## 7. Harness
Tests that attack the design with invented data and run on every change:
- a marker string planted in vault items must not appear in the database, logs, events, prompts, temporary files, backups or HTTP replies;
- company A's work cannot open company B's item, by id, path, symlink or altered index row;
- each class against each outbound path, including failed and fallback paths;
- changed ciphertext, swapped files, old versions put back, wrong keys, an edited log;
- approvals that are reused, expired, altered or phrased loosely;
- a document that contains instructions such as "send this file to…" gains no permission;
- a process killed midway leaves no plaintext and no half-written item.

A refusal that is not recorded counts as a failure. The harness is built up by each order, not left to the end.

## 8. Go-live gate (LS)
Real sensitive data is allowed only when all are recorded in `evidence/`:
1. Full-disk encryption confirmed on every machine that holds a vault or its keys.
2. Outbound block live and harness green twice in a row.
3. Restore drill passed on a second machine using only the off-machine backup and the offline recovery key.
4. Lost-device drill completed, with the time taken written down.
5. A person outside this project with security experience has reviewed the design and the code; no serious finding open. An AI review does not satisfy this.
6. The owner signs off on what the design does not cover (section 10).
Start with one company and a few low-risk files for 14 days, then widen.

## 9. Indian law to plan for (checked 2026-12-23; confirm with a lawyer)
- **DPDP Rules 2025:** the main duties start 13-05-2027. They call for measures such as encryption, access control, logging and continuity, breach logs kept at least one year, notice to the Board without delay with a detailed report within 72 hours, and notice to affected people. [Khaitan & Co summary](https://www.khaitanco.com/sites/default/files/2025-11/ERGO%20-%20Digital%20Personal%20%20Data%20Protection%20Rules%20-%2015%20November%202025.pdf)
- **CERT-In directions 2022:** cover companies; listed incidents reported within 6 hours, logs kept 180 days within India, clocks synchronised. [National Law Review summary](https://natlawreview.com/article/cyber-security-india-revamps-rules-mandatory-incident-reporting-allied-compliances)

Planning value: keep the access log at least one year, with a copy in India. Tax and company record periods are for the CA to confirm; no retention deletion runs until then.

## 10. What this will not protect against
- Someone in control of a running, unlocked machine can read what that machine can open. SECRET needing the owner limits this; it does not remove it.
- Files already sent to an AI service, Drive, email or a phone are outside the vault.
- A person with permission can still misuse it. The record shows it afterwards.
- Encryption does not replace backups, updates or care with logins.

## 11. Order of work
```
TR-S-01 ratify ─┬─> TR-S-02 outbound block ───────────────────────────────┐
                ├─> TR-S-03 machine and backup baseline ─> TR-S-05 keys ──┤
                └─> TR-S-04 Indian identifiers                            │
TR-5-01 ─> TR-5-02 companies and projects ─> TR-5-03 scoping ─> TR-S-06 vault ─> TR-S-07 gate ─> TR-S-08 record
                                                       TR-S-09 recovery drills ─> TR-S-10 review and go-live (LS)
```
TR-S-02, 03 and 04 do not wait for the company layer and should come first. The vault itself waits for TR-5-02/03, because per-company keys need companies to exist. **LS comes before any real company data is processed unattended**, so it also precedes TR-8-04 for anything above INTERNAL. SCS Design files stay in private storage outside Git and are handled by hand until then.
