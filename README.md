# Künye

[Türkçe](README.tr.md)

Künye finds personal data in an organisation's files and databases and writes an
inventory a KVKK officer can work from: which field holds which kind of personal data,
roughly how many records, and how sure the finding is. It runs on your own machine and
network. Nothing it reads leaves the organisation, and its reports never contain the
values themselves.

> **Status: 0.1.0.** Künye scans files and folders. Databases arrive with 0.2.0; HTML,
> PDF, CSV and XLSX reports come after that.

## What it detects

| Data | How a match is confirmed |
|---|---|
| T.C. Kimlik Numarası (and YKN, foreigners' numbers starting with 99) | 11 digits, first digit not 0, both check digits verified |
| IBAN (Turkish) | `TR` + 24 digits, spaces allowed; reserve digit and ISO 13616 mod-97 check |
| Phone number | mobile and landline, with `+90`, `0090`, `0` or none; prefix checked against BTK's numbering plan; 0850/0800/0900 service numbers reported separately |
| E-mail address | a pragmatic address pattern; documentation domains such as `example.com` ignored |
| Vehicle plate | city code 01–81 and the letter/digit groups of the traffic regulation |
| Payment card number | Luhn check **and** a known issuer prefix and length (Visa, Mastercard, Troy, Amex, …), so IMEI and SIM serials are not mistaken for cards |

A single matching value is not a finding. Künye judges whole fields: the field name,
the share of values that pass validation and how varied they are, so an order-number
column full of 11-digit numbers does not turn into an identity-number column. Each
finding carries a confidence level (high, medium, low) and the reason for it.

## Privacy principles

These are the rules Künye is built to. Those about files and reports apply from 0.1.0;
those about databases and connections take effect with 0.2.0.

- Reports show locations, counts, ratios, confidence and **masked** samples
  (`12*******90`); at most four characters of a value are ever visible.
  `--no-samples` removes samples altogether.
- No raw value is written to any output, log or error message. Error messages do not
  repeat what you typed either: an argument may be a password pasted in the wrong place.
- Names can hold values too (a CV saved under its owner's identity number, a JSON map
  keyed by identity numbers): values found in file, folder, sheet and column names are
  masked, and a JSON key that is a value is shown as `*` (`$.personel.*.eposta`).
- A report written with `--output` is readable by its owner only (mode 0600 on Linux
  and macOS): it says where personal data is.
- Künye writes nothing but that report. It never follows a symbolic link and never
  opens a cloud file that is not on the disk, since that would start a download.
- No cache and no temporary files; values are held in memory only as long as needed.
- Databases are read in read-only transactions with a statement timeout and sampling,
  never by fetching whole tables.
- Credentials come from environment variables only, never from command-line arguments,
  which would stay in the shell history. Connection strings are logged with the
  password masked.
- No network calls other than to your own databases and your own S3 buckets.

## Not legal advice

Künye helps you find where personal data lives. It does not tell you whether that
processing is lawful, and it fills in only the technical columns of a VERBİS inventory
(category, location, count). The purpose of processing, legal basis, retention period
and recipients are left for you to fill in. Its output is not legal advice.

## Usage

```
pip install "kunye[xlsx]"     # the xlsx extra reads Excel workbooks
kunye scan klasor/
kunye scan klasor/ ortak/musteriler.csv --format json --output rapor.json
kunye scan klasor/ --fail-on high --quiet    # in CI: exit code 1 on a high finding
```

| Option | Meaning |
|---|---|
| `SOURCE ...` | Files or folders to scan; folders are walked recursively. |
| `--format text\|json` | The report format: Turkish text (default) or JSON (`schemas/report.v1.json`). |
| `--output FILE` | Write the report to FILE instead of the screen. |
| `--sample-size N` | Rows examined per file or sheet, 1–100,000 (default 1,000). |
| `--no-samples` | Leave masked samples out of the report. |
| `--fail-on high\|medium\|low` | Exit with code 1 when a finding at or above this confidence exists. |
| `--exclude PATTERN` | Skip files and folders matching this glob; repeatable. `.git`, `.hg` and `.svn` are always skipped. |
| `--quiet` | No progress messages. |

The command's messages and reports are in Turkish. Planned: database sources through
`--db-env VARIABLE` (0.2.0), and HTML, PDF, CSV and XLSX reports.

## Supported files

| Format | Extensions | How it is read |
|---|---|---|
| CSV | `.csv`, `.tsv` | delimiter (`,` `;` tab `\|`) and header row detected |
| Text | `.txt`, `.log` | each line as free text |
| JSON | `.json` | nested keys become paths such as `$.musteri.eposta` |
| JSON Lines | `.jsonl`, `.ndjson` | one object per line |
| Excel | `.xlsx`, `.xlsm` | each sheet on its own; needs the `xlsx` extra |

Text is read as UTF-8, or as UTF-16 or UTF-32 when the file starts with a byte order
mark (PowerShell and Notepad's "Unicode" write UTF-16), otherwise as Windows-1254, the
encoding Turkish Windows and Excel export. A large file is sampled: up to 1,000,000 rows are
counted and `--sample-size` rows spread over them are examined; the record counts in
the report are estimates scaled from the sample.

The report lists everything skipped, and why: other file types (`.xls`, `.docx`,
`.pdf`, …), symbolic links and junctions, devices and pipes, cloud files that are not
on the disk, files without read permission, and files over a limit. The limits:
200 MiB for CSV, text and JSON files; 50 MiB for an XLSX file, which is also checked
against zip bombs (10,000 members, 500 MiB unpacked, compression ratio 100); JSON
nested 64 levels deep; 100,000 files and 64 folder levels per source; 1,000 fields per
file or sheet; 10,000 characters per cell. A file that hits a row, field or cell limit
or a line it cannot parse is reported as read in part.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Scan finished; nothing at or above `--fail-on` (or no `--fail-on`). |
| 1 | `--fail-on` threshold reached. |
| 2 | Usage or configuration error (bad option, missing environment variable, a database URL given as an argument, missing extra for a format). |
| 3 | At least one source could not be read at all (connection failed, path missing), or an unexpected error stopped Künye. Files skipped inside a source do not count. |
| 130 | Interrupted (Ctrl+C). |

If several apply, 2 takes precedence over 3, and 3 over 1; the report still lists
everything. An unexpected error prints only its type, never its message, which could
quote data; set `KUNYE_DEBUG=1` to see the file, line and function of each frame.

## Development

Requires Python 3.11 or newer and [uv](https://docs.astral.sh/uv/).

```
uv venv .venv
uv pip install -e ".[dev]"
```

Quality gate, run before every commit:

```
ruff format --check . && ruff check . && mypy && pytest --cov --cov-fail-under=90
```

pytest runs with `--assert=plain`, so a failing test cannot print a generated value into
a CI log; add `--assert=rewrite` locally when you need detailed comparisons.

Sample files to try the command on:

```
python scripts/make_samples.py --seed 1 --out samples
kunye scan samples
```

`samples/` is git-ignored. Its `expected.json` lists every finding a scan must report,
and `tests/test_samples.py` holds the scan to it. The classification benchmark of the
design document (§7.5, field-level precision and recall on a synthetic corpus) runs
with the tests: `pytest tests/test_benchmark.py`.

Test data is generated at run time from seeded generators (`kunye.synthetic`). Never
commit real personal data, and never commit a checksum-valid identity number, IBAN or
card number either: it may belong to a real person. A test fails if one appears in the
repository.

## License

MIT, see [LICENSE](LICENSE).
