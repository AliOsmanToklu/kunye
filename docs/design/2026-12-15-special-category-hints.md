# Special-category field-name hints (phase 4, item 1)

Status: implemented 2026-12-15 on the owner's repeated "continue", with the
recommended defaults of §6 (not explicitly approved); see the deviations at the end. Short design required by §13 of
`2026-12-13-kunye-design.md`; it extends §7.2, §9 and §11. The kale adapter lives in the
kale repository, DOCX/PDF inputs and the API get their own short designs later.

## 1. What and why

KVKK article 6 gives special protection to health, religion, union membership, criminal
records, biometric and genetic data and the rest of the twelve special categories
(§11.1). Künye cannot recognise such *values* the way it recognises an identity number:
there is no checksum. It can recognise a *field name*: a column called `kan_grubu`,
`hastalik`, `sendika_uyeligi` or `$.calisan.engellilik_durumu`. A KVKK officer needs
exactly that pointer, because these are the fields whose security measures the Board
checks first (VERBİS column "Özel Nitelikli Kişisel Veri").

## 2. Decisions proposed

1. **A name-only finding is never above LOW.** The content is not verified, so the
   report says so in its reason (`reason.special_name_only`). It never trips
   `--fail-on high` or `medium`.
2. **Hints apply to structured fields only** (CSV columns, table columns, JSON paths,
   sheets). Free-text fields are not searched for health or religion words: that is a
   different, error-prone problem (benchmark first) and out of scope here.
3. **No samples, not even masked.** A masked value of a health field still tells a
   story; a special finding carries `samples = ()` whatever `--no-samples` says. Counts
   and ratios stay.
4. **Its own data type.** `DataType.SPECIAL` ("special"); the Detection's `category`
   (one of the twelve) says which. `special` is true, as the model already has it.
   Report format stays "1": a new enum value is additive, and `compare` reads old
   reports unchanged.
5. **Comparison key gains the category.** Today a finding is
   (source, container, field, data type); two special categories on one field (a column
   `saglik_ve_din`) would otherwise merge. Only `special` findings add the category to
   the key, so existing comparisons keep their keys.
6. **The inventory lists special findings whatever their confidence.** The default
   threshold (medium) would hide every one of them, defeating the purpose. Their
   "Özel Nitelikli Kişisel Veri" cell is "Evet" and their "Güven" cell "düşük (yalnızca
   alan adı)". The "Hayır until phase 4" note in §11.2 goes.
7. **Hints are folded tokens, as §7.2**, matched as whole tokens, or as substrings of
   the joined name from 5 letters up. Words of three letters or fewer (`din`, `irk`,
   `dna`) must stand alone as a token. The existing contrary hints (§7.2: siparis,
   order, fatura, … ) veto a special hint too; special-specific contrary words are
   added where a hint has a common non-personal meaning (`parti no`, `ceza tutari` in
   an invoice, `rapor tarihi`).
8. **A name may hold a value** (§8, T-names): hints run on the displayed, already
   redacted name, as everything else.

## 3. Hint table (first version, to be tuned on the benchmark)

| Category | Tokens (folded) |
|---|---|
| Sağlık Bilgileri | saglik, hastalik, hasta, teshis, tani, ilac, kan grubu, engelli, engellilik, ameliyat, alerji, health, diagnosis, disease, medication, blood type, disability |
| Din, Mezhep ve Diğer İnançlar | din, dini, mezhep, inanc, religion, faith |
| Irk ve Etnik Köken | irk, etnik, ethnicity, race |
| Siyasi Düşünce | siyasi, siyasi gorus, parti uyeligi, political |
| Sendika Üyeliği | sendika, union membership, trade union |
| Dernek Üyeliği / Vakıf Üyeliği | dernek, dernek uyeligi, vakif, vakif uyeligi |
| Ceza Mahkumiyeti ve Güvenlik Tedbirleri | sabika, mahkumiyet, adli sicil, criminal record, conviction |
| Biyometrik Veri | biyometrik, parmak izi, yuz tanima, iris, fingerprint, biometric, faceid |
| Genetik Veri | genetik, dna, genetic |
| Cinsel Hayat | cinsel, cinsiyet kimligi, sexual |
| Kılık ve Kıyafet | kilik kiyafet, dress code |
| Felsefi İnanç | felsefi inanc, philosophical |

`cinsiyet` (gender) and `uyruk`/`milliyet` (nationality) are **not** special categories
and are not hinted; `medeni hal` likewise.

## 4. Measuring it

The benchmark (§7.5) gets a name-only corpus: positive names per category, in Turkish
and English, with casing styles, and a negative set of look-alikes (`dinlenme_suresi`,
`parti_no`, `ceza_tutari`, `hasta_yatak_sayisi` in a hospital's bed table is *still*
about health and stays a finding). Targets: every positive hint found, at most 2 % of
negatives hit. Failures tune the table, not the thresholds.

## 5. Out of scope

Value-based checks (blood-group vocabulary `A Rh+`, ICD-10 codes), free text, images,
the kale mapping (§9.5 gives it special + high → HIGH; with name-only findings capped at
LOW the mapping yields LOW, which kale's adapter owner should know).

## 6. For the owner to decide

- Decision 6: inventory shows special findings at any confidence. Recommended.
- Decision 5 changes `compare`'s key for special findings only. Recommended.
- Whether a field named only `rapor` (report) or `not` (note) deserves a hint: proposed
  no.

## 7. As built

- `kunye.detectors.special.special_categories(name)`; `DataType.SPECIAL`;
  `ReasonCode.SPECIAL_NAME_ONLY`; `Detection.label` (the category for a special finding).
- Added to the hint table: `hastalig` (the softened stem of hastalığı); "hasta", "dernek",
  "vakif", "etnik", "iris", "inanc" and "dini" must stand alone as tokens (a hospital's
  `hastane_adi` is not a patient's health).
- The benchmark corpus is unchanged: the name tests of `tests/detectors/test_special.py`
  (25 positives, 13 look-alikes) stand in for §4's name-only corpus, and the detector
  loops of the corpus and benchmark use the six detectors only. The 2 % look-alike bound
  is therefore unmeasured on a larger set.
