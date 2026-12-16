# Künye: personal-data discovery for KVKK inventories

Status: draft for review, 2026-12-13. Covers the whole product; phases 0–3 in detail,
phase 4 in outline (each phase-4 item gets its own short design before it starts).

## 1. Purpose

Turkish organisations that process personal data must keep a *kişisel veri işleme
envanteri* (processing inventory) and, above the thresholds, register it in VERBİS. The
first question in both is technical: **where is personal data, what kind, how much?** In
a small business the person who must answer it (the KVKK officer or the IT manager)
usually finds out by opening spreadsheets and databases by hand.

Künye answers that question automatically. It is a command-line tool and a Python
library that the organisation runs **on its own machine, inside its own network**. It
scans files, databases and S3 buckets, finds the fields that hold personal data, and
writes a plain-Turkish inventory report. Nothing leaves the organisation: the only
network connections are to the databases and the S3 account the user points it at.

It is also a portfolio project for Python/backend roles, so code quality, tests,
packaging and a clean git history weigh as much as features.

## 2. Goals, non-goals, anti-goals

**Goals**

- Find six kinds of personal data with low noise: T.C. kimlik numarası (TCKN) and
  yabancı kimlik numarası (YKN), Turkish IBAN, phone numbers, e-mail addresses, vehicle
  plates, payment card numbers.
- Decide **per field** (column, JSON path, sheet column), not per value, and say why, in
  a sentence a non-engineer understands.
- Fill the technical half of the inventory (category, location, record count) and leave
  the legal half (purpose, legal basis, retention, recipients) as empty columns for the
  user.
- Make the false-positive problem measurable: a synthetic benchmark with
  precision/recall targets that runs in CI.
- Be safe to run against production data: read-only, bounded, no copies, no leaks.

**Non-goals (this design)**

- Legal advice. The README says so in both languages.
- Names, addresses, birth dates, free-form health data, images, OCR. (Special-category
  *field-name hints* come in phase 4.)
- Changing data: no deletion, masking or encryption of what is found.
- Exhaustive search. Künye samples; it can miss rare values, and the report says it
  sampled.
- A hosted service, telemetry, update checks or any network call beyond the user's own
  sources.

**Anti-goals: failure even if everything "works"**

- The tool leaks the data it is meant to inventory: into a report, a log, an error
  message, a temp file, a test snapshot, CI output or the git repo.
- A scan slows down or locks a production database.
- Reports so noisy that the real findings drown (the 1-in-100 TCKN false-pass rate on
  an order-number column, multiplied by a million rows).

## 3. Constraints

- Python ≥ 3.11 (CI: 3.11–3.14 on Linux and Windows; local development on 3.14).
- Core package has **no runtime dependencies**. Connectors and heavy formats are extras.
- User-facing text is Turkish and lives in one catalog so that English can be added
  later. Code, identifiers, docstrings, `README.md` and this document are English;
  `README.tr.md` is the Turkish README.
- No real personal data ever enters the repository (see §10.4).
- Künye will later be wrapped as kale's `data.discover` module. Its output must map
  cleanly onto kale's contract, but Künye does not depend on kale (§9.5).

## 4. Approaches considered

### 4.1 How a field is classified

| Approach | Trade-off | Verdict |
|---|---|---|
| **Rule table over a few field statistics** (validity rate, match ratio, diversity, name hint, format) | Every rule maps to one sentence of the report's reasoning; thresholds are named constants the benchmark measures. Less smooth at the edges. | **Chosen.** |
| Weighted score 0–100 from the same signals | Smoother, but the reasoning becomes "score 73"; weights are arbitrary and tuning one shifts every data type. | Rejected. |
| Classifier trained on synthetic data | Learns the generator rather than real data; opaque; adds dependencies. | Rejected. |

### 4.2 Sampling and memory

| Approach | Trade-off | Verdict |
|---|---|---|
| **Streaming accumulators**: each sampled value passes through the detectors once and is dropped; per field only counters, keyed digests (for distinct counts) and at most three *masked* samples remain. | Slightly more code (the field's mode is decided at the end from statistics gathered in the same pass). | **Chosen.** Raw values are never buffered. |
| Buffer a sample of rows, then classify | Simpler code, but holds `sample_size × fields` raw values in memory at once. | Rejected. |

### 4.3 Data models

| Approach | Trade-off | Verdict |
|---|---|---|
| **Frozen stdlib dataclasses** + a hand-written JSON Schema (`schemas/report.v1.json`) checked in tests | No runtime dependency; schema written once. | **Chosen.** |
| pydantic (as in kale) | Validation and schema generation for free, but a runtime dependency in a tool that runs inside other people's networks, where every dependency is an audit item. | Rejected for the core. |

## 5. Architecture

### 5.1 Layout

```
src/kunye/
  __init__.py        __version__, public API: scan(), ScanOptions, Limits
  __main__.py        python -m kunye
  cli.py             argparse front end, exit codes
  scan.py            orchestration: sources → classify → ScanReport
  models.py          frozen dataclasses, FORMAT_VERSION = "1", to_dict/from_dict
  limits.py          Limits (frozen dataclass, see §8.3)
  i18n.py            message lookup and formatting
  locale/tr.json     every user-facing string, keyed by stable ids
  detectors/
    __init__.py      Detector, Candidate, DETECTORS (the six, in a fixed order)
    _text.py         shared normalisation and masking helpers
    tckn.py  iban.py  phone.py  email.py  plate.py  card.py
    hints.py         field-name tokeniser; name hints, contrary hints, context words
  classify.py        per-field accumulators and the rule table (§7)
  sources/
    __init__.py      Source / Container protocols, SkipReason codes
    files/           walk.py, csv_.py, xlsx.py, json_.py, text.py, zipguard.py
    sqlite.py  postgres.py  mysql.py  s3.py
    dsn.py           env lookup, password masking
  report/
    text.py  json_.py  html.py  pdf.py  inventory.py  compare.py
    templates/  fonts/ (DejaVu, as in kalkan)
  synthetic.py       seeded synthetic data generator (tests, samples, benchmark)
schemas/report.v1.json
scripts/make_samples.py
tests/
docs/design/
```

### 5.2 Data flow

```
Source ──containers()──▶ Container ──rows(sample)──▶ values
                                                       │
                              detectors (normalise → find → validate → mask)
                                                       │
                                            FieldAccumulator (counts only)
                                                       │
                                     classify: rule table → Detection | none
                                                       │
                                ScanReport ──▶ text / json / html / pdf / inventory
```

### 5.3 Source interface

```python
class Source(Protocol):            # a context manager; closes connections
    kind: SourceKind               # files | sqlite | postgres | mysql | s3
    location: str                  # display-safe: relative path, masked DSN, s3://b/prefix
    def containers(self) -> Iterator[Container | Skipped]: ...

class Container(Protocol):
    name: str                      # "musteriler.xlsx › Sayfa1", "public.customers"
    fields: tuple[str, ...]
    row_estimate: int | None       # exact for small files, statistics for databases
    def rows(self, sample_size: int) -> Iterator[Sequence[str | None]]: ...
```

`rows()` yields an already sampled, bounded stream of string cells. Every source turns
its native types into text the same way (integral floats without ".0", `None` for
NULL), so detectors never see source-specific types.

Sampling is **deterministic**: the same data gives the same sample (fixed seed derived
from the container name; PostgreSQL `TABLESAMPLE … REPEATABLE`). Phase 3's scan
comparison depends on it.

### 5.4 Library API

`kunye.scan(sources: Sequence[str | Path], options: ScanOptions) -> ScanReport` is
synchronous and has no global state. The CLI and the future kale adapter are thin layers
over it.

## 6. Detectors

### 6.1 Contract

Each detector is a module of pure functions plus a frozen `Detector` record:

```python
@dataclass(frozen=True, slots=True)
class Candidate:
    start: int          # span in the normalised text (find and the context window both use it)
    end: int
    value: str          # normalised candidate

@dataclass(frozen=True, slots=True)
class Detector:
    id: DataType                     # "tckn" | "iban" | "phone" | "email" | "plate" | "card"
    category: VerbisCategory         # §11
    strength: Strength               # CHECKSUM or STRUCTURE
    find: Callable[[str], Iterator[Candidate]]     # normalise + candidates
    validate: Callable[[str], Validity]            # VALID | INVALID | PLACEHOLDER
    mask: Callable[[str], str]
    name_hints: Hints                # §7.2
    context_words: frozenset[str]
```

Order inside every detector: **normalise → find candidates → validate**. `fullmatch`
(the whole cell is one value) and `search` (values inside free text) share the same
normalisation and validation.

Shared normalisation: Unicode NFKC (full-width digits become ASCII), every dash variant
to "-", NBSP and other spaces to " ". All patterns use `[0-9]`, never `\d`, which in
Python also matches Arabic-Indic and other Unicode digits.

`PLACEHOLDER` means "valid by the algorithm but obviously fake" (repeated digits,
reserved e-mail domains). Placeholders are counted separately and never count as
matches. The rule is generic so that the test suite never needs a literal valid number.

### 6.2 Rules per type

| Type | Candidate | Validation | Placeholder | Strength | Chance pass* |
|---|---|---|---|---|---|
| **TCKN / YKN** | 11 ASCII digits, not adjacent to other digits | d1 ≠ 0; d10 = ((d1+d3+d5+d7+d9)·7 − (d2+d4+d6+d8)) mod 10; d11 = (d1+…+d10) mod 10. Prefix `99` is a YKN (same algorithm), counted as a variant. | first nine digits use ≤ 2 distinct digits | CHECKSUM | ≈ 1 % |
| **IBAN (TR)** | `TR` (any case) + 24 digits, spaces allowed between groups; exactly 26 characters once spaces are removed | layout TR kk BBBBB 0 C×16 (5-digit bank code, reserve digit `0`); ISO 13616 mod-97 = 1 | account part uses ≤ 2 distinct digits | CHECKSUM | ≈ 0.1 % |
| **Phone** | optional `+90` / `0090` / `90`, or trunk `0`; 10-digit national number; separators space, `-`, `.`, parentheses around the area code | first three digits are a geographic area code (2xx–4xx) or a mobile prefix (5xx) from BTK's national numbering plan; 8xx/9xx service numbers (0800, 0850, 0900) are businesses, counted as `service_numbers`, not matches | ≤ 2 distinct digits in the subscriber part | STRUCTURE | high, depends on prefix |
| **E-mail** | pragmatic pattern: local part `[A-Za-z0-9._%+-]{1,64}`, `@`, LDH labels, alphabetic or `xn--` TLD, ≤ 254 chars | no leading/trailing/double dots; labels do not start or end with `-` | RFC 2606/6761 names: `example.com/.net/.org`, `.test`, `.example`, `.invalid`, `.localhost` | STRUCTURE | ≈ 0 |
| **Plate** | after uppercasing (`ı`/`i` → `I`) and removing spaces/dashes, optional leading `TR` dropped | plate's `TR_PLATE_RE`: city code 01–81 + `A 1234(5)` / `AB 123(4)` / `ABC 12(3)` | – | STRUCTURE | high for codes like SKUs |
| **Card** | 13–19 digits, contiguous or in groups split by single spaces/dashes | Luhn, **and** issuer prefix + length from a table: Visa 4 (13/16/19), Mastercard 51–55 and 2221–2720 (16), Amex 34/37 (15), Troy 9792 and 2205 (16), Discover, JCB, Diners, UnionPay, Maestro, Mir (full table and sources in `card.py`) | account part uses ≤ 2 distinct digits | CHECKSUM | ≈ 3 % of random 16-digit numbers |

\* share of random candidates of the right shape that pass validation; what the field
rules (§7) must overcome.

Notes:

- **Plate, from the `plate` project.** Künye reuses the city-code/letter/digit grammar
  of `TR_PLATE_RE` and the `TR` prefix drop from `fix_turkish`, but **not** its
  letter→digit OCR corrections (O→0, S→5…): Künye reads typed text, and "repairing" it
  would turn non-plates into plates. The letter/digit groups match Karayolları Trafik
  Yönetmeliği art. 55 as amended in the Resmî Gazete of 19.02.2014; the letters
  themselves come from Emniyet Genel Müdürlüğü lists the regulation does not publish,
  so `[A-Z]` is kept as in `plate`.
- **Card issuer table.** IMEIs (15 digits, Luhn-valid, usually starting `35`) and SIM
  ICCIDs (`89…`, Luhn-valid) fail the prefix/length check, which is why it exists. The
  ranges are checked against the schemes' public documentation in phase 0.
- **Phone prefix lists** (`detectors/_btk.py`): BTK, Ulusal Numaralandırma Planı,
  https://www.btk.gov.tr/ulusal-numaralandirma-plani: the `CN<code>.xls` files (82
  geographic area codes), `MN.xls` (Mobil Numaralar) and `SMSH.xls` (Sanal Mobil Şebeke
  Hizmet Numaraları), report date 12.12.2026, retrieved 2026-12-13; blocks marked
  "Kullanılıyor" only. Refresh when BTK allocates new blocks.
- Card numbers stored as numbers in Excel are already corrupted (15 significant
  digits); the report cannot fix that and does not try.
- **Card followed by a short number.** In `<4 groups> 12/27` or `<4 groups> 123` the
  short number is an expiry date or a CVV: a fifth group is kept only when the longer
  number validates (17–19 digit cards), otherwise the four groups are the candidate.
- **Dotted phones and IPv4.** `aaa.bbb.cc.dd` without a prefix, all four groups ≤ 255,
  is an IPv4 address (area codes 212–252 fit), not a phone; with a trunk `0` or `+90`,
  or with a group above 255, it is read as a phone.
- **E-mail look-alikes.** A last label that is a common file extension (`logo@2x.png`,
  `bundle@1.2.js`) makes the value invalid. A candidate inside the user-information part
  of a URL (`scheme://user:password@host`) is not an address and is skipped, so a
  connection string never shows up as an e-mail sample.

### 6.3 Masking

At most **four characters of a value are ever shown**, and only distinct values are
sampled (≤ 3 per field). `--no-samples` removes samples from every output.

| Type | Example of the masked form | Shown |
|---|---|---|
| TCKN / YKN | `12*******90` | first 2, last 2 (`99` reveals a YKN) |
| IBAN | `TR** **** **** **** **** **** 90` | country, last 2 |
| Phone | `+90 5** *** ** 67` | first digit of the national number, last 2 |
| E-mail | `a***@***.com` | first character, plus the top-level domain when it is a two-letter country code or a common generic TLD (not counted: it identifies no one); any other last label is shown as `***` |
| Plate | `34 *****` | city code |
| Card | `**** **** **** 1234` | last 4 (stricter than PCI DSS's first-6/last-4) |

The brief suggested `123******90` for TCKN; this design shows one digit fewer because the
last two digits are check digits derived from the first nine, so every visible digit
narrows the hidden part.

## 7. Classification

### 7.1 Per-field statistics

For every (field, detector) pair the accumulator collects, over the sampled values:

- `non_empty`: values that are not empty, whitespace or a null marker (`NULL`, `null`,
  `-`, `N/A`)
- `candidates`: values that are one candidate as a whole (structured view)
- `valid`, `placeholders`, and for phones `formatted` (has a `+90`/`0` prefix or
  separators) and `service_numbers`
- `distinct_valid`: size of a set of 8-byte BLAKE2b digests keyed with a random per-run
  key, capped at the sample size. Digests stay in memory and are discarded with the
  accumulator: an unkeyed hash of a TCKN could be brute-forced (the space is ~10⁹).
- free-text view: per candidate found inside the value, whether a context word or a
  contrary word occurs within ±40 characters (§7.4)
- `avg_length` and `whitespace_share`, to pick the field's mode at the end

Derived: **validity** `v = valid / candidates`, **ratio** `r = valid / non_empty`,
**diversity** `d = distinct_valid / valid`. A field can hold more values than sampled
rows (arrays inside a JSON row): once the digest set reaches its cap, `d` is only a
lower bound, so it counts as 1 in the rules (no low-diversity step, plate diversity
met) and `distinct_ratio` is left out of the report's stats.

### 7.2 Field-name hints

The name is case-folded, Turkish letters are folded (ç→c, ğ→g, ı/İ→i, ö→o, ş→s, ü→u) and
split on non-alphanumerics, camelCase and letter/digit boundaries: `TCKimlikNo` →
`tc kimlik no`. Single letters joined by dots become one word first (`T.C. No` →
`tc no`). A hint matches as a whole token, or as a substring of the joined name when it
has at least 5 letters (`tckimlikno`, `musteritelefon`, `kartnumarasi`).

| Type | Positive hints (Turkish and English) |
|---|---|
| tckn | tc, tckn, tcno, tckno, tc kimlik, kimlik no, kimlik, vatandaslik no, ykn, yabanci kimlik, national id, citizen id, identity number, id number |
| iban | iban, bank account, account number, hesap no, hesap numara |
| phone | telefon, tel, gsm, cep, cep tel, faks, fax, phone, mobile, msisdn |
| email | eposta, e posta, email, e mail, mail |
| plate | plaka, arac plaka, plate, license plate, licence plate, vehicle plate |
| card | kart no, kart numara, kredi karti, kk no, card number, cc number, pan |

**Contrary hints** (any type): siparis, order, fatura, invoice, ref, referans, takip,
tracking, kargo, barkod, barcode, sku, stok, urun, product, seri, serial, imei, iccid,
hash, uuid, guid, token.

**Free-text hints** (mode): not, notlar, aciklama, yorum, mesaj, icerik, metin, comment,
description, note, notes, remarks, body, text.

### 7.3 Rules for structured fields

A field is **free text** if its name has a free-text hint; or if at least 30 % of its
values contain whitespace *and* their average length is ≥ 30 characters; or if at least
30 % of its values *contain* a candidate without *being* one (a short `iletisim` cell
holding "0532 … / ali@…"). A value that is one candidate as a whole counts towards
neither share: a column of IBANs printed in groups of four is 32 characters with spaces,
but it is data, not prose. Otherwise it is **structured** and the table below applies.
A text file's one field is free text by its source, unless at least 50 % of its lines
are each one candidate (`VALUE_LIST_SHARE`): a list of numbers saved as `.txt` is then
judged as a column.
A field is judged by one rule set only: applying the free-text rules to an
order-number column would turn its 1 % chance passes into detections. Thresholds are named constants in
`classify.py`, fixed in phase 1 by the benchmark (§7.5, 2026-12-14) and changed only
together with this document.

| Constant | Value |
|---|---|
| `MIN_VALID` (evidence needed above "low") | 5 |
| `HIGH_VALIDITY` | 0.90 |
| `MEDIUM_VALIDITY` | 0.50 |
| `MIN_RATIO` (for "high") | 0.50 |
| `HINT_MIN_VALIDITY` | 0.30 |
| `MIXED_MIN_VALID`, `MIXED_FACTOR` | 3, 10 |
| `EMAIL_MEDIUM_RATIO` | 0.20 |
| `PHONE_FORMATTED_SHARE`, `PHONE_MEDIUM_VALIDITY` | 0.50, 0.80 |
| `PLATE_HIGH_VALIDITY`, `PLATE_MEDIUM_VALIDITY`, `PLATE_MIN_DIVERSITY` | 0.80, 0.80 (was 0.90), 0.50 |
| `LOW_DIVERSITY`, `LOW_DIVERSITY_MIN_VALID` | 0.20, 20 |
| `FREE_TEXT_SHARE`, `PROSE_MIN_LENGTH` (mode) | 0.30, 30 characters |
| `VALUE_LIST_SHARE` (mode of a text file's lines) | 0.50 |
| `CONTEXT_WINDOW` (free text) | 40 characters |
| `TEXT_MIN_CONFIRMED`, `TEXT_MIN_PROBABLE`, `TEXT_MIN_VALID_SHARE` | 3, 3, 0.50 |

**Checksum types (TCKN, IBAN, card)**

- **high**: `v ≥ 0.90`, `r ≥ 0.50`, `valid ≥ 5`. A checksum is strong evidence on its
  own: with a chance pass rate of 1 %, five valid values out of five candidates by
  chance has a probability of 10⁻¹⁰.
- **medium**: `v ≥ 0.50` and `valid ≥ 5`; or a positive name hint with `v ≥ 0.30` and
  `valid ≥ 1`.
- **low**: a positive name hint whose values do not validate (empty, encrypted, hashed
  or masked: worth a look, and the report says so); or `valid ≥ 3` and `v ≥ 10 ×` the
  chance pass rate (a mixed column).

**E-mail**: **high** `v ≥ 0.90`, `r ≥ 0.50`, `valid ≥ 5`; **medium** `r ≥ 0.20`,
`valid ≥ 5`; **low** name hint, or `valid ≥ 1`.

**Phone**: **high** `v ≥ 0.90`, `r ≥ 0.50`, `valid ≥ 5` and (positive hint or
`formatted ≥ 50 %`); **medium** `v ≥ 0.80`, `r ≥ 0.50`, `valid ≥ 5` (bare 10-digit
numbers without a hint); **low** name hint.

**Plate**: **high** positive hint, `v ≥ 0.80`, `r ≥ 0.50`; **medium** `v ≥ 0.80`,
`r ≥ 0.50`, `valid ≥ 5`, `d ≥ 0.50` (no hint: product codes can look like plates);
**low** name hint.

**Adjustments**, applied after the table:

- Contrary name hint: high becomes medium; medium and low stay. When at least half the
  values validate, a name cannot make them a coincidence (set by the benchmark: lowering
  medium too lost every `ref_` column).
- No positive hint and `d < 0.20` with `valid ≥ 20`: down one level, never below low
  ("the same few values repeat: test or default data?"). An adjustment never removes a
  detection, and its reason is given only when it lowered the level.
- A field may carry several detections (e.g. `iletisim` holding phones and e-mails);
  each detection that reaches low or above is reported.

Why the order-number column stays quiet: a million random 11-digit numbers give
`v ≈ 0.01`, far below every threshold, so the field gets no detection however many
absolute matches it has.

### 7.4 Rules for free-text fields

Each candidate inside a value is judged with its surroundings (±40 characters, same
cell, folded like names):

- **confirmed**: valid and a context word of its type nearby, or a valid e-mail.
- **probable**: valid TCKN/IBAN/card without context; a formatted phone without context.
- **ignored**: plates and bare phone numbers without context; anything with a contrary
  word nearby (sipariş, fatura, order, ref, takip, kargo, barkod, seri no, imei)
  unless a context word is also present.

Context words: tckn: tc, t.c., tckn, kimlik, kimliği, vatandaşlık, ykn · iban: iban, hesap,
banka, havale, eft · phone: tel, telefon, gsm, cep, whatsapp, faks · plate: plaka, araç,
araba, otopark · card: kart, kredi kartı, visa, mastercard, troy.

A context word matches where a word starts, so Turkish suffixes still count ("telefonu",
"kartı"). Words of up to three letters (`tc`, `tel`, `gsm`, `cep`, `ykn`, `eft`) must stand
alone, so "TCDD" and "televizyon" do not match, and a word cut by the edge of the ±40
window does not count ("Otel" cut to "tel"). "numara" is not a phone context word (settled
in phase 1): "Sipariş numarası: 5xx…" would otherwise confirm an order number as a phone.
Words of four letters or more can still match a longer word ("Kartal", "aracılık"); the
benchmark measures what that costs.

Field confidence: **high** `confirmed ≥ 3`; **medium** `confirmed ≥ 1`, or `probable ≥ 3`
with at least half of that type's candidates in the field valid (a notes field full of
random order numbers has 1 % valid candidates and stays below it); **low**
`probable ≥ 1`. The counts (`confirmed`, `probable`, `ignored`) go into the detection's
`stats`.

### 7.5 Measuring it: the benchmark

`kunye.synthetic` generates, from a fixed seed, a labelled set of columns:

- **Positives**: each of the 6 types × 3 naming regimes (positive hint, neutral name
  like `alan_7`, contrary name like `ref`) × 3 noise levels (clean; 15 % empty + 10 %
  malformed; 40 % empty + 20 % malformed) × 2 sizes (20 and 1 000 rows) = 108 columns.
  Malformed values are near misses: one digit changed, wrong length, broken separators.
- **Decoys** (~60 columns): random 11-digit order numbers (also under the name `tc_no`),
  `TR` + 24 random digits, random 16-digit tracking numbers, random 10-digit numbers
  starting with 5, product codes, Luhn-valid IMEIs and ICCIDs, epoch milliseconds,
  UUIDs, amounts, postal codes, e-mail placeholders on reserved domains, repeated test
  values.
- **Free text**: notes with embedded PII with and without context words, and notes with
  order and tracking numbers.

Ground truth: a column is positive for type T when at least half of its non-empty values
are valid T. A prediction is positive when the detection is **medium or high**. A
name-only decoy such as `tc_no` full of order numbers is expected to come out **low**,
which counts as negative.

**Targets** (field level, the test fails below them):

| Metric | Target |
|---|---|
| Precision, medium + high, all types | ≥ 0.95 |
| Recall, medium + high, all types | ≥ 0.90 |
| Recall per type | ≥ 0.80 |
| High-confidence detections on decoys | 0 |
| Free text: precision of confirmed candidates | ≥ 0.95 |

The test prints a per-type precision/recall table (numbers only). Phase 1 runs the
benchmark, sets the final thresholds, and records both the thresholds and the measured
scores in this section.

**Measured** (2026-12-14, seed 2026; `kunye.corpus`: 108 positive columns, 50 decoy
columns, 15 free-text columns of 30 notes). With the initial values, recall was 0.889 for
tckn, iban, phone and card (the `ref_` columns at 40 % empty fell from medium to low) and
0.556 for plate (also the neutral columns at 40 % empty: `v = 0.80` against 0.90); overall
recall 0.852. Two rule changes followed: a contrary name lowers high only, and
`PLATE_MEDIUM_VALIDITY` is 0.80. Final scores:

| Type | Precision | Recall | TP | FP | FN |
|---|---|---|---|---|---|
| tckn | 1.000 | 1.000 | 18 | 0 | 0 |
| iban | 1.000 | 1.000 | 18 | 0 | 0 |
| phone | 1.000 | 1.000 | 18 | 0 | 0 |
| email | 1.000 | 1.000 | 18 | 0 | 0 |
| plate | 1.000 | 1.000 | 18 | 0 | 0 |
| card | 1.000 | 1.000 | 18 | 0 | 0 |
| all | 1.000 | 1.000 | 108 | 0 | 0 |

High-confidence detections on decoys: 0. Of the 50 decoy columns, 44 give no detection and
6 give low (`tc_no` holding order numbers, `eposta` holding `example.com` addresses, `tc`
holding placeholder numbers: name only). Free text: precision of confirmed candidates
1.000 (210 confirmed). Notes with a context word come out high for every type; without
one, tckn, iban, phone and card come out medium, e-mail high, and plates are not
reported (a plate needs a context word); order and tracking notes give nothing.

The corpus is synthetic: perfect scores mean the rules separate what the generator
makes, not that real data will score the same. Real exports add noise the generator does
not (mixed columns, legacy formats); the corpus grows when such cases are found.

## 8. Threat model

### 8.1 Assets

1. The personal data being scanned.
2. Database and cloud credentials.
3. The report itself: it is a map of where personal data lives.

### 8.2 Threats and controls

| # | Threat | Control |
|---|---|---|
| T1 | Raw values reach an output: report, log, stderr, exception text, traceback, CI log | Reports hold only locations, counts, ratios, confidence, reason codes and masked samples. Reasons are codes with numeric parameters, rendered through the catalog. Exceptions become error *codes*; their messages are never printed, because parser messages quote input (`invalid literal for int(): '…'`). `KUNYE_DEBUG=1` prints the frame list without messages or locals. Names come from the data and can hold values (a CV saved as "<TCKN>_ozgecmis.pdf", a sheet or a folder named after a customer number, a JSON map keyed by identity numbers): every valid candidate in a source location, container, field or skipped-item name is masked before it enters the report model, and a JSON key that is itself a value becomes `*` (§12.1). **Canary test**: scan synthetic data in every format and assert that no generated value (raw or digits-only) appears in any output, `stderr` or captured logs. |
| T2 | Copies on disk | No cache and no temp files: files are streamed, S3 objects are read into bounded memory. Hypothesis runs with `database=None`. Python cannot wipe strings, so "not kept longer than needed" means streaming and dropping references; documented as a limitation. |
| T3 | Hashes in outputs reversed by brute force | No value hashes in any output. Distinct counts use per-run keyed digests that stay in memory (§7.1). |
| T4 | Hostile or broken files: zip bombs, XML entity bombs, huge cells, deep JSON, endless lines | `Limits` (§8.3) on size, rows, cells, members and depth. XLSX/DOCX: the zip central directory is checked before parsing (member count, total and per-member uncompressed size, compression ratio); CPython's `ZipExtFile` never returns more than a member's declared size, so the check bounds what the parser can receive. `defusedxml` is installed with the `xlsx` extra (openpyxl uses it when present; verified in phase 1). JSON depth is capped and `RecursionError` is caught. `csv.field_size_limit` is not changed: it is process-wide, and the library keeps no global state (§5.4). A field above its default of 131 072 characters ends the container's read with `parse_error`; cells are clipped to `max_cell_chars` after parsing. CSV lines are read with a bound of `max_fields × (max_cell_chars + 1)` characters, the longest row the limits allow; a longer line ends the read with `parse_error`. A table (CSV, sheet) keeps at most `max_fields` columns, the rest marks the container `max_fields`. |
| T5 | Path tricks: symlinks, Windows junctions, FIFOs and devices | Symlinks and junctions are not followed (`os.walk(followlinks=False)`, `lstat`; junctions via the reparse-point attribute on 3.11, `os.path.isjunction` on 3.12+). Only regular files are opened: a FIFO would block forever. |
| T6 | Terminal and document injection through names (file names, column names, sheet names are attacker-controlled) | Control characters, bidi overrides and isolates (U+202A–202E, U+2066–2069), the LRM, RLM and ALM marks (U+200E, U+200F, U+061C), the line and paragraph separators (U+2028, U+2029) and lone surrogates are replaced with U+FFFD in every rendering; a lone surrogate (a JSON `\ud800` escape, a Linux file name that is not UTF-8) is also replaced in names before they enter the model, and a report is encoded before its file is opened, so a failed write never truncates an old report. HTML is autoescaped. In the inventory CSV, cells starting with `=`, `+`, `-`, `@`, tab or CR get a leading `'` (CSV formula injection). |
| T7 | Harm to a production database: writes, locks, load | Read-only transaction; statement and lock timeouts; sampling instead of full reads; values cut to 10 000 characters in SQL; tables and columns quoted as identifiers; at most `max_tables`. The README recommends a dedicated read-only user. |
| T8 | Credential exposure | Credentials come from environment variables only (`--db-env NAME`). A DSN given as a positional argument is refused with a hint, because it would stay in shell history. Every displayed DSN has its password replaced by `***`; driver errors are reduced to codes. |
| T9 | Unexpected network traffic | No network code outside `postgres`, `mysql` and `s3`. Tests block sockets (pytest-socket); only the database integration tests may reach `localhost`. S3 tests use moto, never AWS. |
| T10 | Report left readable by others | On POSIX the report is created with mode `0600`; on Windows it inherits the folder's ACL (documented). Every report starts with a line saying it is confidential. |
| T11 | Real personal data committed to the repo | Test data is generated at run time; `samples/` is produced by a script and ignored by git; a repo-hygiene test runs the detectors over every tracked text file and fails on a valid TCKN, IBAN or card number. |

Out of scope: a malicious operator of the tool; memory inspection on the scanning
machine; data the user exports from the tool and shares on purpose.

### 8.3 Limits (defaults)

`Limits` is a frozen dataclass, like malware-static-analyzer's. When a limit stops work,
the item is skipped or marked `truncated` in the report, with the limit's name. Field
names carry their unit; a table that hits a timeout is skipped as
`timeout {limit: "statement_timeout_ms"}` (or `lock_timeout_ms`).

| Limit | Default |
|---|---|
| `max_file_bytes` (CSV, TXT, JSON) | 200 MB |
| `max_zip_bytes` (XLSX/DOCX on disk) | 50 MB |
| `max_zip_members` / `max_zip_uncompressed` / `max_zip_ratio` | 10 000 / 500 MB / 100 : 1 (for members > 1 MB) |
| `max_files` per scan / `max_depth` | 100 000 / 64 |
| `max_rows_read` per container | 1 000 000 |
| `max_fields` per container | 1 000 |
| `max_cell_chars` | 10 000 |
| `max_json_depth` | 64 |
| `sample_size` (`--sample-size`) | 1 000 rows per container (1–100 000) |
| DB: `statement_timeout_ms` / `lock_timeout_ms` / `connect_timeout_s` / `max_tables` (per database) | 30 000 / 2 000 / 10 / 1 000 |
| S3: `max_objects` | 10 000 (object size uses the file limits) |

## 9. Output

### 9.1 Report model (`format_version` "1")

```
ScanReport
  format_version   "1"
  tool             {name: "kunye", version}
  started_at, finished_at        ISO 8601, UTC
  settings         {sample_size, samples_included, limits}
  summary          {sources, containers, fields_scanned, fields_with_detections,
                    detections: {high, medium, low}, skipped}
  sources[]        SourceResult

SourceResult
  kind             files | sqlite | postgres | mysql | s3
  location         display-safe string (relative path, masked DSN, s3://bucket/prefix)
  status           ok | partial | failed
  error            {code} | null   e.g. path_missing; phase 2 adds connection_failed,
                                   auth_failed, read_error (the catalog could not be
                                   read) and missing_extra (driver not installed)
  containers[]     ContainerResult
  skipped[]        {item, code, params}      e.g. {"eski.xls", "unsupported_type", {"ext": ".xls"}}

ContainerResult
  name             relative path, "file › sheet", "schema.table", S3 key
  kind             csv | xlsx_sheet | json | jsonl | text | table | ...
  rows_read, rows_sampled, row_estimate
  truncated        null, or why only part was read: a limit's name
                   (max_rows_read, max_file_bytes, ...) or parse_error
  first_rows       true when the sample is a table's first rows and the table was
                   not read whole (phase 2; optional in the schema, default false)
  fields_scanned
  fields[]         FieldResult (only fields with a detection)

FieldResult
  name             column, JSON path ("$.customers[].phone") or "(text)"
  mode             structured | free_text
  non_empty
  detections[]     Detection

Detection
  data_type        tckn | iban | phone | email | plate | card
  category         kimlik | iletisim | finans          (§11)
  special          false                               (phase 4 adds special categories)
  confidence       high | medium | low
  reasons[]        {code, params}          rendered through the catalog
  stats            {candidates, valid, placeholders, ratio, validity, distinct_ratio, ...}
  estimated_records   exact when the container fit in the sample, else ratio × row_estimate
  samples[]        masked; empty with --no-samples
```

Phase 2 adds two skip codes: `timeout {limit}` and `unsupported_column {type}`, whose
item is `"<container> › <column>"`. An unsupported column is a harmless skip: it does
not make the source `partial`. A container with `first_rows` is never `exact`, and the
text report notes under its detections that the sample may not represent the table.

JSON keys and enum values are English ASCII identifiers; display text comes from the
catalog. Times are whole seconds in UTC (`2026-12-13T11:05:00Z`). The JSON report carries no
confidentiality line: it is a data format, and the text report keeps the line (T10). `schemas/report.v1.json` describes this shape and every JSON report produced in
the tests is validated against it. A breaking change bumps `format_version`.

### 9.2 Formats

| Format | Phase | Notes |
|---|---|---|
| `text` | 1 | Default; stdout unless `--output`. |
| `json` | 1 | The model above. |
| `html` | 3 | Self-contained page, autoescaped templates (`html` extra: jinja2). |
| `pdf` | 3 | fpdf2 with bundled DejaVu fonts for ğ, ş, ı, İ (`pdf` extra), as in kalkan. |
| `csv` | 3 | VERBİS-oriented inventory (§11.2): `;` separator, UTF-8 BOM, integers only, so Turkish Excel opens it directly (the `PlateLog` convention). |
| `xlsx` | 3 | The same inventory as a workbook (`xlsx` extra). |

Text report sketch (values are placeholders):

```
Künye kişisel veri envanteri · 13.12.2026 14:05
Bu rapor gizlidir: kişisel verinin nerede olduğunu gösterir, ham değer içermez.
Hukuki tavsiye değildir.

Özet: 2 kaynak, 9 dosya/tablo, 148 alan tarandı. 5 alanda kişisel veri bulundu
(3 yüksek, 1 orta, 1 düşük güven). 2 dosya atlandı.

YÜKSEK GÜVEN
  musteriler.xlsx › Müşteriler › "TC Kimlik No"
    T.C. kimlik numarası · VERBİS kategorisi: Kimlik
    1.000 örnekten 982'si geçerli (%98) · tahmini 41.230 kayıt
    Gerekçe: Alan adı kimlik numarasına işaret ediyor. Değerlerin %98'i kontrol
    hanelerinden geçti.
    Örnekler: 12*******90, 45*******13
...
DÜŞÜK GÜVEN
  public.siparisler › "tc_no"
    Alan adı T.C. kimlik numarasına işaret ediyor ama değerler doğrulanmadı
    (şifreli, maskeli ya da başka bir veri olabilir). Elle kontrol edin.

ATLANANLAR
  arsiv/eski.xls: desteklenmeyen dosya türü (.xls)
```

### 9.3 CLI

```
kunye scan [KAYNAK ...] [--db-env DEĞİŞKEN ...]
           [--format text|json|html|pdf|csv|xlsx] [--output DOSYA]
           [--sample-size N] [--no-samples] [--fail-on high|medium|low]
           [--exclude DESEN ...] [--quiet]
kunye --version
```

- `KAYNAK`: a file, a directory (recursive) or `s3://bucket/prefix`. SQLite files are
  recognised by their header (`SQLite format 3\0`), not their extension.
- `--db-env NAME` (repeatable): the environment variable holding a
  `postgresql://…` or `mysql://…` URL.
- Binary formats (`pdf`, `xlsx`) require `--output`.
- `--exclude` takes glob patterns; `.git`, `.hg` and `.svn` are always skipped.
- Progress goes to stderr in Turkish; `--quiet` silences it.
- Sources may follow options (`kunye scan a --quiet b`): `scan` parses its arguments
  intermixed.
- Phase 3 adds `--format html|pdf|csv|xlsx`, `s3://bucket/prefix` sources and
  `kunye compare OLD NEW [--format text|json] [--output FILE] [--fail-on LEVEL]`
  (`schemas/compare.v1.json`); any other URL, and an `s3://` URL with user info, a port,
  a query or a fragment, is a usage error (2) that does not repeat it.
- Phase 1 ships `--format text|json` and file and folder sources; a source written as a
  URL is a usage error (2) that does not repeat it. Phase 2 adds SQLite files and
  `--db-env`: positional sources are scanned first, then the databases in `--db-env`
  order. A positional source with a database scheme gets its own message (the password
  would stay in the shell history); an `--db-env` value that is not a variable name, an
  unset or empty variable, a value that is not a supported database URL and a missing
  driver extra are usage errors (2) that name the option by its position, never by its
  value or the variable's name. `--output` is created with mode
  0600 (owner only) and must sit in an existing folder; `KUNYE_DEBUG=1` adds one
  "file:line, function" line per frame to an internal error, never its message.

### 9.4 Exit codes (documented in both READMEs)

| Code | Meaning |
|---|---|
| 0 | Scan finished; nothing at or above `--fail-on` (or no `--fail-on`). |
| 1 | `--fail-on` threshold reached. |
| 2 | Usage or configuration error (bad option, a `--db-env` variable unset or not a database URL, refused positional DSN or connection string, missing driver extra). |
| 3 | At least one source could not be read at all (path missing, connection failed, login refused, catalog unreadable). Files and tables skipped inside a source do not count. |
| 130 | Interrupted (Ctrl+C). |

If several apply, 2 takes precedence over 3, and 3 over 1; the report still lists
everything. `kunye scan` with neither a source nor `--db-env` is a usage error (2).

Exit code 3 also covers an unexpected internal error. Such a crash prints the
exception's type only, never a traceback, whose message could quote data (T1). For the
same reason a usage error never repeats an argument's value: an unknown long option is
named up to its `=`, an unknown short option by its letter (`-pPASSWORD` shows `-p`),
anything else as `…`, and a bad value by its option's name only.

### 9.5 Fit with kale (`data.discover`, phase 4)

kale's contract (`kale.core.models`): a module returns findings with a dotted `rule_id`,
a `Severity`, text, `evidence: dict[str, JsonValue]` and optional observables. The
mapping, done by an adapter in the kale repository:

- one kale `Finding` per `Detection`, `rule_id = "data.discover.<data_type>"` (matches
  kale's rule-id pattern);
- `evidence` = container, field, confidence, stats, masked samples: all JSON-safe;
- **no observables**: kale would pass an `Observable(kind=EMAIL, …)` on to other modules,
  and that would be a raw value;
- severity proposal: special category + high → HIGH, high → MEDIUM, medium → LOW,
  low → INFO.

Two things are kale-side changes, decided in phase 4: kale's `Kind` has no value for a
database or bucket target (files work today through `Kind.FILE`), and its `Category`
enum has nothing for privacy/compliance. kale requires Python ≥ 3.12; Künye's 3.11
floor does not conflict because the adapter lives in kale.

## 10. Engineering

### 10.1 Packaging

- `pyproject.toml`, setuptools ≥ 77, `src/` layout, version from `kunye.__version__`,
  `requires-python = ">=3.11"`, MIT, console script `kunye = "kunye.cli:main"`,
  `py.typed`.
- Core: no dependencies. Extras: `xlsx` (openpyxl, defusedxml), `postgres`
  (`psycopg[binary]` 3), `mysql` (PyMySQL: pure Python, no compiler on Windows), `s3`
  (boto3), `html` (jinja2), `pdf` (fpdf2), `all`. `dev` adds pytest, pytest-cov,
  hypothesis, pytest-socket, jsonschema, moto, ruff, mypy and the type stubs.
- A missing extra is a clean exit-2 error naming the `pip install "kunye[…]"` command.

### 10.2 Quality gate (before every commit)

```
ruff format --check . && ruff check . && mypy && pytest --cov --cov-fail-under=90
```

- ruff: kalkan's rule set (`E F W I UP B SIM RUF S`), line length 100, target py311,
  RUF001–003 ignored for Turkish text.
- mypy: `strict = true` over `src`, `tests`, `scripts`.
- pytest: `filterwarnings = ["error::ResourceWarning"]`, `--disable-socket` and
  `--assert=plain` by default (a failing assert must not print a generated value into a
  public CI log), branch coverage ≥ 90 %.
- Hypothesis property tests, at least: generated valid numbers validate; every
  single-digit substitution of a valid TCKN, IBAN or card number fails validation (a
  property of all three algorithms); masks never show more than four characters of the
  value; normalisation is idempotent; detectors never raise on arbitrary text.

### 10.3 CI (GitHub Actions)

- `permissions: contents: read`; triggers: pull requests and pushes to `main`.
- `lint` job (Ubuntu, 3.14): format check, lint, mypy.
- `test` matrix: `ubuntu-latest` and `windows-latest` × Python 3.11, 3.12, 3.13, 3.14.
  `defaults.run.shell: bash` on every job, so a multi-line `run` fails on its first
  failing command on Windows too.
- `test-db` (phase 2): `ubuntu-latest` × Python 3.11 and 3.14 with `postgres:17`,
  `mysql:8.4` and `mariadb:11.4` service containers (health-checked, test-only
  passwords). `KUNYE_TEST_POSTGRES_URL`, `KUNYE_TEST_MYSQL_URL` and
  `KUNYE_TEST_MARIADB_URL` point the tests in `tests/db` at them; elsewhere those tests
  skip. A last step fails the job if any of them was skipped. MariaDB runs so that the
  `max_statement_time` branch of §12.2 is exercised.
- Smoke test: `kunye --version` and a scan of generated samples.

### 10.4 Repository hygiene

- `.gitignore`: virtualenvs, caches, `.hypothesis/`, coverage, build output,
  `samples/`, generated reports, `*.db`.
- Local working notes and tool settings are excluded through `.git/info/exclude`, so no
  tracked file names them.
- Test data comes from `kunye.synthetic` at run time with fixed seeds;
  `scripts/make_samples.py --seed N --out samples/` writes CSV, XLSX, JSON, JSONL and
  TXT samples (and a legacy `.xls` that must be skipped) plus an `expected.json`
  manifest of every finding a scan must report; `tests/test_samples.py` holds the scan
  to it. Since phase 2 it also writes a SQLite file, `crm.db`, with a binary column
  that must be skipped.
- No valid identity number, IBAN or card number, and no real-looking phone number, is
  written into a tracked file, even in tests; the repo-hygiene test (T11) enforces it
  over every file git would commit (`git ls-files --cached --others --exclude-standard`).
  Invalid near-misses and placeholders (`0555 111 00 00`) are fine.
- Commits are small and carry only the author's name.

### 10.5 i18n

Messages are looked up by stable keys (`reason.name_hint`, `skip.unsupported_type`,
`cli.help.sample_size`, …) in `locale/tr.json`, the single place for Turkish text.
Parameters are named (`{field}`, `{ratio}`); plural forms use `{"one": …, "other": …}`
as in kalkan. A test checks that every key used in the code exists in the catalog and
that each entry's placeholders match the call. Unlike kalkan, where Turkish source
strings are spread through the code and only translations live in a catalog, all
Turkish text lives in the catalog: adding English is then adding `en.json`. argparse's
own built-in strings ("usage:", "error:") are routed through the catalog as well.

## 11. KVKK and VERBİS mapping

### 11.1 Categories

| Data type | "Kişisel Veri" label | VERBİS category | Basis |
|---|---|---|---|
| tckn | T.C. Kimlik Numarası (YKN dahil) | Kimlik | Envanter Rehberi sample inventory: "Kimlik / T.C. Kimlik Numarası" |
| phone | Telefon Numarası | İletişim | Envanter Rehberi: "İletişim / Telefon Numarası" |
| email | E-Posta Adresi | İletişim | Envanter Rehberi: "İletişim / E-Posta" |
| iban | IBAN | Finans | Envanter Rehberi: "Finans / Banka IBAN Bilgisi" |
| card | Kredi Kartı Numarası | Finans | *Inference*: the sources do not list card numbers; same kind of financial account data as IBAN. |
| plate | Araç Plakası | Kimlik | *Inference*: Sorularla VERBİS (answer 18) puts name, phone, TCKN and plate under "kimlik kategorisi" and "iletişim kategorisi" without saying which is which; a plate identifies, it is not a way of contacting someone. |

The two inferences are marked as such in the code; the inventory column is editable.

The complete category list, as the Authority's breach-notification form (item 12)
prints it, used for validation of category names and for phase 4's special-category
hints:

- **Kişisel veri:** Kimlik, İletişim, Lokasyon, Özlük, Hukuki İşlem, Müşteri İşlem,
  Fiziksel Mekan Güvenliği, İşlem Güvenliği, Risk Yönetimi, Finans, Mesleki Deneyim,
  Pazarlama, Görsel ve İşitsel Kayıtlar, Diğer.
- **Özel nitelikli kişisel veri:** Irk ve Etnik Köken, Siyasi Düşünce, Felsefi İnanç,
  Din, Mezhep ve Diğer İnançlar, Kılık ve Kıyafet, Dernek Üyeliği, Vakıf Üyeliği,
  Sendika Üyeliği, Sağlık Bilgileri, Cinsel Hayat, Ceza Mahkumiyeti ve Güvenlik
  Tedbirleri, Biyometrik Veri, Genetik Veri.

VERBİS's own selection screens are behind a login. Sorularla VERBİS (answer 69) confirms
that the categories are headings set by the Board and that a missing one can be added
under "Diğer Bilgiler".

### 11.2 Inventory export columns

The column set of the Authority's sample inventory, in its order, then Künye's
technical columns:

| Column | Filled by |
|---|---|
| Departman, Faaliyet | user (empty) |
| Veri Kategorisi | Künye |
| Kişisel Veri | Künye (label from §11.1) |
| Özel Nitelikli Kişisel Veri | Künye ("Evet" for special-category findings, which are name-only and listed at any confidence; otherwise "Hayır") |
| İşleme Amacı, Veri Konusu Kişi Grubu, Hukuki Sebebi, Saklama Süresi, Alıcı / Alıcı Grupları, Yabancı Ülkelere Aktarılan Veriler, İdari Tedbirler, Teknik Tedbirler | user (empty) |
| Kaynak, Dosya/Tablo, Alan, Tahmini Kayıt Sayısı, Güven, Tarama Tarihi | Künye |

By default the inventory lists medium- and high-confidence detections; low ones stay in
the full report.

### 11.3 References (retrieved 2026-12-13)

- KVKK, *Kişisel Veri İşleme Envanteri Hazırlama Rehberi*, KVKK Yayınları No: 61, Mart
  2025, sample inventory on printed pages 33–34:
  https://www.kvkk.gov.tr/SharedFolderServer/CMSFiles/14a17049-71da-4417-a07b-961f75a0070e.PDF
- KVKK, *Sorularla VERBİS*, KVKK Yayınları No: 111, Ekim 2025, answers 17–18 (pp. 32–33)
  and 69 (p. 55): https://verbis.kvkk.gov.tr/sharedFolder/sorularla-verbis.pdf
- KVKK, *Kişisel Veri İhlali Bildirimi* form, item 12:
  https://www.kvkk.gov.tr/SharedFolderServer/CMSFiles/8217d07e-5af7-43f0-ad02-a48cb1e23cd7.pdf

## 12. Data sources in detail

### 12.1 Files (phase 1)

- Directory walk: no symlinks or junctions, regular files only, `--exclude` globs,
  `max_files` and `max_depth`. Unsupported files are listed as skipped; past 50 per
  extension they are summarised as a count.
  Offline cloud files (OneDrive "files on demand": the OFFLINE and RECALL_ON_* attributes)
  are skipped with `offline_file`: reading one would start a download, a network side effect.
- Type by extension, confirmed by content where it matters (XLSX is a zip with
  `[Content_Types].xml`; `.xls` is reported as unsupported).
- **CSV/TSV**: the delimiter, among `;` `,` tab `|`, is the one that splits most of the
  first 20 rows (parsed with quoting) to one width above one; ties go to the wider split,
  then to `;` (Turkish Excel; a decimal comma also splits evenly). `csv.Sniffer` is not
  used: it prefers `,` on ties and its quote regex is quadratic on some inputs. The
  encoding is the one a byte order mark names (UTF-8, UTF-16 or UTF-32: PowerShell 5.1
  and Notepad's "Unicode" write UTF-16 LE), else UTF-8, falling back to CP1254, the
  encoding of files exported by Turkish Windows/Excel. TXT reads the same way; JSON and
  JSONL use the byte order mark or UTF-8.
  A first row that looks like data gives generic names (`Sütun 1`, …).
- **XLSX**: openpyxl `read_only=True, data_only=True` (cached values, no formula
  evaluation); one container per sheet; header = first non-empty row.
- **JSON / JSONL**: a top-level array of objects or one object per line gives rows, and
  so does an object whose only member is an array (`{"data": [...]}`, same paths); an
  object with other members beside its array stays one row. A `.json` file holding one
  document per line (mongoexport, BigQuery) is read as JSONL;
  nested keys flatten to paths with array indices collapsed (`$.orders[].phone`);
  arrays of scalars give one value per element. Keys that are not identifiers are
  quoted (`$["ad soyad"]`); Unicode letters stay in the short form (`$.müşteri_adı`).
  A key that is data rather than a name (digits only, a UUID, or one valid candidate
  such as a TCKN or an e-mail address) becomes `*`: `{"personel": {"<TCKN>": {"eposta":
  …}}}` gives one field `$.personel.*.eposta` instead of one per person, and the path
  never shows the key. A key spelt `*` is quoted (`$["*"]`), so the two cannot meet.
  Name hints read a path's last key, so `$.siparisler[].telefon` is a phone field and
  not a contrary "siparis" field. A JSON file is parsed whole, so one above
  `max_file_bytes` is skipped (`too_large`); a JSONL line that does not parse is
  skipped and the container is marked `parse_error`.
- **TXT** (and `.log`): one container, one field, rows are lines. The field is free
  text unless at least half its lines are each one value (§7.3): a phone list saved as
  `.txt` is judged as a column.
- Sampling: a cheap first pass counts rows (bounded by the size limit); the second pass
  takes every k-th row from a seeded offset. Containers no larger than the sample are
  read whole, and their counts are exact.

### 12.2 Databases (phase 2)

A database is a source whose containers are tables. Only tables are read: views,
materialized views, foreign tables, SQLite virtual tables and PostgreSQL partitioned
parents (relkind `p`) are not; leaf partitions are ordinary tables and are. Container
names are `schema.table` (PostgreSQL, MySQL) and `<file> › <table>` (SQLite, like XLSX
sheets). Kunye sends `SELECT` and its session settings only: no DDL, no DML, no
temporary tables. Values are bound; identifiers pass through the dialect's quoting only
(`psycopg.sql.Identifier`, `quote_mysql`, `quote_sqlite`); cells are cut in SQL to
`max_cell_chars + 1` characters. Binary, spatial and large-object columns are skipped
as `unsupported_column {type}`. Driver modules are imported on demand, so the core has
no dependency; a missing driver is `missing_extra`.

**Sampling** (`sources/tables.py`, shared). Each dialect gives an estimate, the first
rows, and a spread sample when it can.

- When the estimate is missing or at most `sample_size`, the first `sample_size + 1`
  rows are read; if they fit, the table was read whole and its counts are exact.
- Otherwise the spread sample is taken and cut to `sample_size`. If it comes back
  short and the table turns out to fit in `sample_size + 1` rows, the table was read
  whole after all.
- A table without a spread (no integer key, no statistics, SQLite `WITHOUT ROWID`)
  gives its first rows, flagged `first_rows`.
- Key ranges: up to 10 starts between the lowest and highest key, picked by
  `sampling.pick` seeded with the table name, each reading the next
  `⌈sample_size / 10⌉` rows from its start. A range starts after the last key of the
  one before, the walk stops past the highest key, and a short sample is topped up
  from the keys before the first range. When the top-up would be most of the sample,
  the keys are too uneven to spread over, and the table gives its first rows,
  flagged. The sample never exceeds `sample_size`, never holds a row twice, and is the
  same on every scan.

**SQLite.**

- Recognised by its 16-byte header (`SQLite format 3\0`), checked only for files with
  no extension or with `.db .sqlite .sqlite3 .db3 .s3db .sl3`, so a tree of unrelated
  files is not opened file by file. A `.db` that is not SQLite stays
  `unsupported_type`.
- A file given directly makes a `sqlite` source; one found in a folder is part of the
  `files` source.
- Opened as a `file:…?mode=ro` URI (a UNC path as `file:////host/share/…`) with
  `PRAGMA query_only = ON` and a busy timeout of `lock_timeout_ms`. A file in WAL mode
  with no `-wal` beside it is also opened `immutable=1`, so that no `-wal` or `-shm`
  appears; with a `-wal` present (a writer has it open) it is read as it is. A
  progress handler, checked every 1 000 VM steps, aborts a statement at its deadline.
- Tables from `sqlite_master` (not `sqlite_%`, not virtual); columns from
  `pragma_table_info`, a declared type containing `BLOB` skipped. Values are selected
  as `substr` of text, with blobs as NULL.
- Rows are counted up to `max_rows_read`; past it, the rowid span is scaled by the
  density of the first `max_rows_read` rowids, since rowids can be sparse.
- Sampled by rowid ranges, through an alias (`rowid`, `_rowid_`, `oid`) no column
  hides.

**PostgreSQL** (psycopg 3).

- The connection is `read_only` (every transaction it begins is `READ ONLY`), named
  `kunye`, with `connect_timeout_s`.
- Each transaction first runs `set_config('statement_timeout', …, true)` and
  `set_config('lock_timeout', …, true)`, the transaction-local `SET LOCAL`.
- Tables from `pg_class` (relkind `r`, with `reltuples` and `relpages`) outside
  `pg_catalog`, `information_schema`, `pg_toast*` and `pg_temp*`; columns from
  `information_schema.columns` in one query. `bytea`, `geometry`, `geography`,
  `raster`, `lo` and arrays of them are skipped.
- Values are read as `left(col::text, N + 1)`.
- A table with statistics (`reltuples > 0`) is sampled with
  `TABLESAMPLE SYSTEM (p) REPEATABLE (seed)`:
  - `p = min(100, max(300 · n / reltuples, 100 · 10 / relpages))`: about three times
    the sample, and at least ten blocks, so that a small share of a small table does
    not come back empty;
  - the seed is a BLAKE2b hash of the table's name;
  - the sampled rows are ordered by `md5(ctid::text)` before the `LIMIT`, so the sample
    spans the sampled blocks rather than being one block's neighbours.

  A table never analysed gives its first rows, flagged.
- URL query parameters go to libpq unchanged (`sslmode` defaults to `prefer`).
- A `SQL_ASCII` database holds bytes in no declared encoding: its text is decoded as
  UTF-8 with invalid bytes replaced, and table queries are sent as UTF-8 bytes.
- Errors become codes:
  - `QueryCanceled` → `timeout` (statement);
  - `LockNotAvailable` → `timeout` (lock);
  - `InsufficientPrivilege` → `permission_denied`;
  - `UndefinedTable` → `not_found` (dropped since the catalog was read).

  A refused login is `auth_failed`. libpq gives no SQLSTATE for it, so it is
  recognised by `needs_password` or libpq's message.

**MySQL / MariaDB** (PyMySQL).

- An autocommit connection with `connect_timeout_s`, read and write timeouts of the
  statement timeout plus the connect timeout, `utf8mb4` and `local_infile` off.
- The session's limits are set once, chosen from `VERSION()`:
  - `max_statement_time` (MariaDB, seconds) or `max_execution_time` (MySQL, ms);
  - `innodb_lock_wait_timeout` and `lock_wait_timeout` at the lock timeout in whole
    seconds (at least 1).

  Both statement limits also interrupt a metadata-lock wait.
- Every read runs in `START TRANSACTION READ ONLY`.
- Tables come from `information_schema.TABLES`:
  - types `BASE TABLE` and MariaDB's `SYSTEM VERSIONED`;
  - outside `mysql`, `information_schema`, `performance_schema` and `sys`;
  - only the URL's database when it names one;
  - `TABLE_ROWS` is the estimate.
- Binary, blob and spatial types are skipped. Values are read as
  ``LEFT(CAST(`c` AS CHAR), N + 1)``; identifiers are quoted with backticks.
- A single-column integer primary key gives key ranges; its MIN/MAX and every range
  run in one transaction. Any other table gives its first rows (in key order when it
  has a key), flagged.
- Errors become codes:
  - 3024 and 1969 → `timeout` (statement);
  - 1205 → `timeout` (lock);
  - 1142 and 1143 → `permission_denied`;
  - 1146 → `not_found`;
  - 1044 and 1045 at login → `auth_failed`.
- TLS follows the `mysql` client's parameters: `ssl-mode=DISABLED|REQUIRED|VERIFY_CA|VERIFY_IDENTITY` and
  `ssl-ca`, and no other query parameter is accepted. Kunye builds the `SSLContext`.
  Without `ssl-mode`, PyMySQL's own default applies; it depends on its version (1.2
  tries TLS without verifying the certificate), and both READMEs say so.

**DSNs** (`sources/dsn.py`). A URL's password lives only in `Dsn.url`
(`field(repr=False)`), which goes to the driver with its user and password
re-encoded. A location shows the scheme, user, host, port and database, with the
password as `***` and without the query string or fragment. A URL with `@` outside its
authority is refused. Connection and catalog failures fail the source:
- `connection_failed`, which also covers a URL that does not parse;
- `auth_failed`;
- `read_error`.

Table failures skip the table, and the source is `partial`. Driver messages, which can
quote a DSN or SQL, are never shown.

### 12.3 S3 (phase 3)

`s3://bucket/prefix` with boto3's default credential chain (environment, shared profile)
and the user's configured region. Only `ListObjectsV2` and `GetObject`; the README gives
the minimal read-only IAM policy. Objects go through the same parsers from bounded
memory buffers. Tests use moto only.

As built (phase 3): containers are named by their keys; keys ending in `/`, VCS folders
and `--exclude` matches are passed over and `max_files` bounds the listing; a text object
is fetched with a range one byte past `max_file_bytes` (read in part above it), a JSON
object above that limit and a workbook above `max_zip_bytes` are skipped unread, and a
workbook is fetched once for all its sheets. SQLite objects are listed as unsupported.
Listing errors fail the source (`not_found`, `permission_denied`, `auth_failed`,
`connection_failed`, `read_error`); a failing `GetObject` skips that object.

## 13. Phases

Each phase is one branch and one pull request with small, focused commits. Creating the
GitHub repository, pushing and merging wait for the owner's go-ahead. This document is
the first commit on `main`; phase 0 branches from it. Versions: `0.1.0.dev0` during
phase 0, `0.1.0` at the end of phase 1 (first usable release), `0.2.0` and `0.3.0` after
phases 2 and 3.

**Phase 0: skeleton and detectors** (`phase-0/skeleton`)
- Repo, `pyproject.toml`, ruff, strict mypy, pytest (+ hypothesis, pytest-socket),
  CI matrix (Linux + Windows × 3.11–3.14), MIT license, `README.md` + `README.tr.md`
  (purpose, not-legal-advice notice, planned usage, exit codes).
- `detectors/` with the six detectors, `hints.py`, masking; `i18n.py` + `tr.json`;
  `kunye.synthetic` generators for valid values (used by the tests); a minimal CLI
  (`kunye --version`) for the CI smoke test.
- Unit tests built from runtime-generated values and invalid near-misses; the property
  tests of §10.2; repo-hygiene test.
- Verify and cite: BTK prefix lists, card issuer ranges, plate letter set.
- Exit: quality gate green locally and on all CI jobs.

**Phase 1: files** (`phase-1/files`)
- File sources (CSV, XLSX, JSON/JSONL, TXT) with limits and zip-bomb protection;
  `classify.py`; `models.py` + `schemas/report.v1.json`; text and JSON reports; CLI
  `kunye scan` with `--format text|json`, `--output`, `--sample-size`, `--no-samples`,
  `--fail-on`, `--exclude`; `scripts/make_samples.py`.
- Benchmark (§7.5); canary leak test for text and JSON; hostile-input tests (zip bomb,
  entity bomb, deep JSON, huge cell, symlink, FIFO on Linux).
- Exit: the generated samples give exactly the expected findings; benchmark targets
  met; thresholds and scores written into §7.
- **Exit met on 2026-12-14**, released as `0.1.0`: the samples give exactly the
  findings of their `expected.json`; the benchmark targets are met (§7.5); thresholds
  and measured scores are in §7; the canary leak test passes for text and JSON, with
  and without samples. SQLite samples moved to phase 2 with the SQLite source (§10.4).

**Phase 2: databases** (`phase-2/databases`)
- SQLite, PostgreSQL, MySQL/MariaDB sources; `--db-env`; DSN masking.
- Tests prove: a write inside the scan session fails; a slow query hits the timeout and
  is reported as such; the sample never exceeds `sample_size`; no password appears in
  any output.
- CI service containers for PostgreSQL and MySQL.
- **Exit met locally on 2026-12-14**, released as `0.2.0`, with MariaDB as a third
  CI service. Tests against PostgreSQL 17, MySQL 8.4 and MariaDB 11.4 prove that:
  - a write inside the scan session fails;
  - a held lock and a slow statement hit their timeouts and are reported as such;
  - the sample never exceeds `sample_size`;
  - no password reaches any output, the command line included.

  The samples (now with `crm.db`) give exactly the findings of their `expected.json`.
  The CI jobs on the pushed branch wait for the owner's go-ahead to push.

**Phase 3: reports and S3** (`phase-3/reports-s3`)
- HTML and PDF reports; inventory CSV and XLSX (§11.2); comparison of two JSON reports
  (new, gone and changed detections, keyed by source/container/field/type); S3 source
  with moto tests.
- Canary test extended to every format; CSV-injection test; manual check that the CSV
  opens correctly in Turkish Excel.
- **Exit met locally on 2026-12-15**, released as `0.3.0`: the canary covers text, JSON,
  HTML, PDF, CSV, XLSX and the scan of a folder of samples; the CSV-injection test passes;
  the samples (without `crm.db`) give the same findings from moto S3 as from disk. The
  manual Turkish Excel check is the owner's, and the CI jobs wait for a push.

**Phase 4: integration** (one short design each)
- kale `data.discover` adapter, in the kale repository (§9.5).
- Special-category field-name hints (sağlık, din, kan grubu, sendika…) mapped to the
  özel nitelikli categories of §11.1.
- DOCX and PDF inputs (DOCX under the same zip guard).
- Optional API service.

## 14. Calls made in this design

Decisions the brief left open, taken here; each can be overruled:

1. Masks show at most four characters; TCKN shows 2+2 rather than the brief's 3+2 (§6.3).
2. Zero runtime dependencies in the core; HTML moved to an `html` extra (jinja2); the
   `xlsx` extra also installs `defusedxml`.
3. MySQL driver: PyMySQL.
4. Models: stdlib frozen dataclasses with a JSON Schema, not pydantic.
5. i18n: stable keys and a single `tr.json`, not kalkan's Turkish-source-string scheme.
6. Plate → Kimlik and card → Finans are inferences, marked as such (§11.1).
7. Exit codes as in §9.4, including 3 for an unreadable source.
8. Record counts are estimated from the sample unless the container fits in it.
9. The synthetic generator ships inside the package (`kunye.synthetic`) so tests,
   samples and the benchmark share one implementation.
10. `plate`'s OCR letter→digit corrections are not used.
11. Service numbers (0800, 0850, 0900) are not personal data and do not count as phones.
12. Positional database URLs are refused.
13. The inventory export lists medium and high confidence by default.
