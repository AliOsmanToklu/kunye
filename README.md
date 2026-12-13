# Künye

[Türkçe](README.tr.md)

Künye finds personal data in an organisation's files and databases and writes an
inventory a KVKK officer can work from: which field holds which kind of personal data,
roughly how many records, and how sure the finding is. It runs on your own machine and
network. Nothing it reads leaves the organisation, and its reports never contain the
values themselves.

> **Status: early development (phase 0).** The detectors and their tests exist. Scanning
> files arrives with version 0.1.0 and databases with 0.2.0; the commands below are
> planned, not yet available.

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

These are the rules Künye is built to; the ones about reports, databases and
connections take effect as those features arrive.

- Reports show locations, counts, ratios, confidence and **masked** samples
  (`12*******90`); at most four characters of a value are ever visible.
  `--no-samples` removes samples altogether.
- No raw value is written to any output, log or error message.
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

## Planned usage

```
kunye scan [SOURCE ...] [--db-env VARIABLE ...]
           [--format text|json|html|pdf|csv|xlsx] [--output FILE]
           [--sample-size N] [--no-samples] [--fail-on high|medium|low]
           [--exclude PATTERN ...] [--quiet]
kunye --version
```

```
kunye scan ./paylasim --format csv --output envanter.csv
DB_URL=postgresql://kunye@db.local/crm kunye scan --db-env DB_URL --fail-on high
```

The command's messages and reports are in Turkish; the CSV inventory opens directly in
Turkish Excel.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Scan finished; nothing at or above `--fail-on` (or no `--fail-on`). |
| 1 | `--fail-on` threshold reached. |
| 2 | Usage or configuration error (bad option, missing environment variable, a database URL given as an argument, missing extra for a format). |
| 3 | At least one source could not be read at all (connection failed, path missing). Files skipped inside a source do not count. |
| 130 | Interrupted (Ctrl+C). |

If several apply, 2 takes precedence over 3, and 3 over 1; the report still lists
everything.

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

Test data is generated at run time from seeded generators (`kunye.synthetic`). Never
commit real personal data, and never commit a checksum-valid identity number, IBAN or
card number either: it may belong to a real person. A test fails if one appears in the
repository.

## License

MIT, see [LICENSE](LICENSE).
