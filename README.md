# Künye

[Türkçe](README.tr.md)

Künye finds personal data in an organisation's files, databases and S3 buckets and writes an
inventory a KVKK officer can work from: which field holds which kind of personal data,
roughly how many records, and how sure the finding is. It runs on your own machine and
network. Nothing it reads leaves the organisation, and its reports never contain the
values themselves.

> **Status: 0.3.0.** Künye scans files and folders, SQLite files, S3 buckets, and
> PostgreSQL, MySQL and MariaDB databases. It reports as text, JSON, HTML or PDF, writes
> a VERBİS-oriented inventory as CSV or XLSX, and compares two scans.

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

### Special categories (KVKK article 6)

Künye also reads field *names*: a column called `kan_grubu`, `hastalik`, `sendika_uyeligi`
or `$.calisan.engellilik_durumu` is reported as pointing at a special category (health,
religion, union membership, criminal record, biometric and genetic data, and the rest).
Values are not examined, so such a finding is always low confidence, never carries a
sample (not even a masked one) and never trips `--fail-on high` or `medium`; it reads
"düşük (yalnızca alan adı)" in the inventory, which lists these findings whatever their
confidence, with "Özel Nitelikli Kişisel Veri" = "Evet". Free text is not searched for
such words. Gender, nationality and marital status are not special categories and are not
reported.

## Privacy principles

These are the rules Künye is built to.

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
- The HTML report is one file with no script and no external resource.
- Künye writes nothing but that report. It never follows a symbolic link and never
  opens a cloud file that is not on the disk, since that would start a download.
- No cache and no temporary files holding data; values are held in memory only as long
  as needed (the XLSX writer uses a temporary file for the inventory, which holds no
  values).
- Databases are read in read-only transactions with statement and lock timeouts and
  sampling, never by fetching whole tables. Künye sends nothing but `SELECT` and its
  own session settings.
- Database URLs, which carry passwords, come from environment variables only
  (`--db-env`), never from command-line arguments, which would stay in the shell
  history. Every output shows a URL with its password as `***` and without its query
  string; driver error messages, which can quote a URL or SQL, are never shown.
- No network calls other than to your own databases and your own S3 buckets.

## Not legal advice

Künye helps you find where personal data lives. It does not tell you whether that
processing is lawful, and it fills in only the technical columns of a VERBİS inventory
(category, location, count). The purpose of processing, legal basis, retention period
and recipients are left for you to fill in. Its output is not legal advice.

## Usage

```
pip install "kunye[xlsx]"     # the xlsx extra reads and writes Excel workbooks
kunye scan klasor/
kunye scan klasor/ ortak/musteriler.csv --format json --output rapor.json
kunye scan klasor/ --fail-on high --quiet    # in CI: exit code 1 on a high finding
kunye scan uygulama/veri.db                  # a SQLite file

pip install "kunye[pdf]"       # or kunye[html]; csv and json need nothing
kunye scan klasor/ --format pdf --output rapor.pdf
kunye scan klasor/ --format csv --output envanter.csv
kunye compare onceki.json simdiki.json --fail-on high   # two --format json reports

pip install "kunye[s3]"
kunye scan s3://kova-adi/onek/

pip install "kunye[postgres]"  # or kunye[mysql], or kunye[all] for every extra
read -rs KUNYE_CRM && export KUNYE_CRM   # paste postgresql://kunye_okur:…@db.example.local/crm
kunye scan --db-env KUNYE_CRM --format json --output crm.json
```

| Option | Meaning |
|---|---|
| `SOURCE ...` | Files or folders to scan, SQLite files included (folders are walked recursively), or `s3://bucket/prefix`. |
| `--db-env VARIABLE` | The name of an environment variable holding a database URL; repeatable. Databases are scanned after the files and folders. |
| `--format text\|json\|html\|pdf\|csv\|xlsx` | The report format: Turkish text (default), JSON (`schemas/report.v1.json`), HTML or PDF for people, CSV or XLSX for the inventory (see Reports). `pdf` and `xlsx` need `--output`. |
| `--output FILE` | Write the report to FILE instead of the screen. |
| `--sample-size N` | Rows examined per file, sheet or table, 1–100,000 (default 1,000). |
| `--no-samples` | Leave masked samples out of the report. |
| `--fail-on high\|medium\|low` | Exit with code 1 when a finding at or above this confidence exists. |
| `--exclude PATTERN` | Skip files and folders matching this glob; repeatable. `.git`, `.hg` and `.svn` are always skipped. |
| `--quiet` | No progress messages. |

The command's messages and reports are in Turkish.

## Reports

| Format | Extra | What it is |
|---|---|---|
| `text` | none | The full report: findings by confidence, what was skipped, what could not be read. |
| `json` | none | The same as data (`schemas/report.v1.json`); the input of `kunye compare`. |
| `html` | `html` | The full report as one self-contained page. |
| `pdf` | `pdf` | The full report as A4 pages (DejaVu Sans is bundled for ğ, ş, ı and İ). |
| `csv` | none | The inventory: one row per finding, for Turkish Excel (`;`, UTF-8 with BOM, integers only). |
| `xlsx` | `xlsx` | The inventory as a workbook. |

The inventory has the columns of the KVKK Authority's sample personal-data inventory, in
its order (Departman, Faaliyet, Veri Kategorisi, Kişisel Veri, … Teknik Tedbirler),
followed by Kaynak, Dosya/Tablo, Alan, Tahmini Kayıt Sayısı, Güven and Tarama Tarihi.
Künye fills in the category, the data type and the technical columns; the columns that
only your organisation can answer are left empty. It lists findings of high and medium
confidence; the full reports keep the low ones too. A CSV cell that a spreadsheet would
read as a formula starts with `'`.

### Comparing two scans

```
kunye scan klasor/ --format json --output 2026-11.json
kunye scan klasor/ --format json --output 2026-12.json
kunye compare 2026-11.json 2026-12.json
```

The comparison lists findings that are new, whose confidence changed, and that no longer
appear (`--format json`: `schemas/compare.v1.json`). A finding is identified by its
source, file or table, field and data type, so scan the same sources written the same
way. A finding that disappears was not necessarily deleted: check what the new scan
skipped. With `--fail-on`, the exit code is 1 when a finding at or above that confidence
is new or rose to it.

## Supported files

| Format | Extensions | How it is read |
|---|---|---|
| CSV | `.csv`, `.tsv` | delimiter (`,` `;` tab `\|`) and header row detected |
| Text | `.txt`, `.log` | each line as free text |
| JSON | `.json` | nested keys become paths such as `$.musteri.eposta` |
| JSON Lines | `.jsonl`, `.ndjson` | one object per line |
| Excel | `.xlsx`, `.xlsm` | each sheet on its own; needs the `xlsx` extra |
| SQLite | no extension, `.db`, `.sqlite`, `.sqlite3`, `.db3`, `.s3db`, `.sl3` | recognised by its header, not its name; each table on its own (see Databases) |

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

## S3

```
pip install "kunye[s3]"
kunye scan s3://bucket/prefix/
```

Credentials and region come from boto3's usual places (environment variables, the
shared config and credentials files, a single sign-on profile, an instance role); they
are never given to Künye. It calls only `ListObjectsV2` and `GetObject`. This IAM
policy is all it needs:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"},
    {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::BUCKET/*"}
  ]
}
```

A bucket encrypted with your own KMS key (SSE-KMS) also needs `kms:Decrypt` on that key;
without it every object is skipped as not permitted.

Objects are read into memory, never onto the disk, with the limits of files (see
Supported files); a text object over 200 MiB is read in part, a JSON or Excel object over
its limit is skipped without being downloaded. `--exclude` and `.git`, `.hg`, `.svn` work
on key folders as on folders, and `max_files` bounds the listing. SQLite objects are not
read (that would need the whole file on disk), and archived (Glacier) objects are listed
as not available. Reading objects costs what S3 charges for requests and transfer.

## Databases

| Database | URL | Extra |
|---|---|---|
| SQLite | a file path, given directly or found in a folder | none |
| PostgreSQL | `postgresql://user:password@host:5432/database` (or `postgres://`) | `postgres` (psycopg) |
| MySQL, MariaDB | `mysql://user:password@host:3306/database` (or `mariadb://`) | `mysql` (PyMySQL) |

Put the URL in an environment variable and pass the variable's name with `--db-env`;
a URL given as an argument is refused, because the shell history would keep the
password. For the same reason, do not type the URL into an `export` line: read it
without echo, as above (`read -rs` in bash; in PowerShell,
`$env:KUNYE_CRM = [Net.NetworkCredential]::new('', (Read-Host -AsSecureString)).Password`),
or set it from a secrets manager or a file only you can read. Percent-encode special characters in the password (`@` as `%40`). A MySQL URL
without a database scans every schema except the system ones; a PostgreSQL URL scans
every schema of its database except `pg_catalog`, `information_schema` and the
temporary and TOAST schemas.

Give Künye a user that can only read. It opens read-only sessions anyway, but a
read-only user is the guarantee:

```sql
-- PostgreSQL 14 or newer: read every table of the database
CREATE ROLE kunye_okur LOGIN PASSWORD '…';
GRANT pg_read_all_data TO kunye_okur;
-- or per schema
GRANT USAGE ON SCHEMA public TO kunye_okur;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO kunye_okur;

-- MySQL and MariaDB
CREATE USER 'kunye_okur'@'%' IDENTIFIED BY '…';
GRANT SELECT ON crm.* TO 'kunye_okur'@'%';
```

How tables are read:

- Every query runs in a read-only transaction whose statement timeout (30 seconds) and
  lock timeout (2 seconds) are set before its first query. The connection itself
  times out after 10 seconds. Up to 1,000 tables are read per database URL (a MySQL
  URL without a database counts the whole server).
- Only tables: views, materialized views, foreign tables and SQLite virtual tables are
  not read. A partitioned PostgreSQL table is read through its partitions.
- Values are cut to 10,000 characters by the database, so a huge value never crosses
  the network whole. Binary and spatial columns (`bytea`, `BLOB`, `VARBINARY`,
  `geometry`, …) are skipped and listed.
- Large tables are sampled: PostgreSQL with `TABLESAMPLE SYSTEM … REPEATABLE` when the
  table has statistics (`ANALYZE`), MySQL and MariaDB by ranges of a single-column
  integer primary key, SQLite by ranges of its rowid. A table without these, or whose
  keys are so uneven that the ranges would find little but its first rows, is sampled
  from its first rows, and the report says so: such a sample may not represent the
  whole table.
- A SQLite file in WAL mode is opened so that no `-wal` or `-shm` file appears beside
  it. A PostgreSQL database in `SQL_ASCII` is read as UTF-8, with bytes that are not
  UTF-8 replaced.
- A table that times out, is locked, is dropped during the scan or cannot be read
  without a permission is skipped and listed, and the scan goes on (the source is
  reported as read in part). A database that cannot be reached, refuses the login or
  whose table list cannot be read is reported as failed (`connection_failed`,
  `auth_failed`, `read_error`).

TLS. PostgreSQL URL parameters go to libpq unchanged: `sslmode` defaults to `prefer`;
use `?sslmode=verify-full&sslrootcert=/path/ca.pem` for a verified connection. MySQL
URLs accept the parameters of the `mysql` client and no others:
`?ssl-mode=DISABLED|REQUIRED|VERIFY_CA|VERIFY_IDENTITY&ssl-ca=/path/ca.pem`. Without
`ssl-mode`, PyMySQL's own default applies, which depends on its version (1.2 tries TLS
without verifying the certificate); use `ssl-mode=VERIFY_IDENTITY` with `ssl-ca` for a
verified connection.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Scan finished; nothing at or above `--fail-on` (or no `--fail-on`). |
| 1 | `--fail-on` threshold reached. |
| 2 | Usage or configuration error (bad option, a `--db-env` variable that is not set or holds no database URL, a database URL given as an argument, a bad `s3://` URL, a missing extra, `pdf` or `xlsx` without `--output`, a file `compare` cannot read as a report). |
| 3 | At least one source could not be read at all (path missing, connection failed, login refused, table list unreadable), or an unexpected error stopped Künye. Files and tables skipped inside a source do not count. |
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

`samples/` is git-ignored (it holds a SQLite file, `crm.db`, too). Its `expected.json`
lists every finding a scan must report, and `tests/test_samples.py` holds the scan to
it. The classification benchmark of the design document (§7.5, field-level precision and recall on a synthetic corpus) runs
with the tests: `pytest tests/test_benchmark.py`.

The tests in `tests/db` need PostgreSQL, MySQL and MariaDB servers on this machine; they
are skipped unless their URLs are set, and refuse any host but `127.0.0.1`, `::1` and
`localhost`. With Docker:

```
docker run -d --name kunye-pg -e POSTGRES_PASSWORD=kunye-local -p 127.0.0.1:55432:5432 postgres:17
docker run -d --name kunye-my -e MYSQL_ROOT_PASSWORD=kunye-local -p 127.0.0.1:53306:3306 mysql:8.4
docker run -d --name kunye-maria -e MARIADB_ROOT_PASSWORD=kunye-local -p 127.0.0.1:53307:3306 mariadb:11.4
export KUNYE_TEST_POSTGRES_URL=postgresql://postgres:kunye-local@127.0.0.1:55432/postgres
export KUNYE_TEST_MYSQL_URL=mysql://root:kunye-local@127.0.0.1:53306/
export KUNYE_TEST_MARIADB_URL=mariadb://root:kunye-local@127.0.0.1:53307/
pytest tests/db
```

CI runs them against the same three servers.

Test data is generated at run time from seeded generators (`kunye.synthetic`). Never
commit real personal data, and never commit a checksum-valid identity number, IBAN or
card number either: it may belong to a real person. A test fails if one appears in the
repository.

## License

MIT, see [LICENSE](LICENSE).
