# Künye

[English](README.md)

Künye, kurumunuzun dosyalarında, veritabanlarında ve S3 bucket'larında kişisel verileri bulur ve KVKK
sorumlusunun üzerinde çalışabileceği bir envanter çıkarır: hangi alanda hangi tür kişisel
veri var, yaklaşık kaç kayıt var ve bulgu ne kadar kesin. Kendi bilgisayarınızda ve kendi
ağınızda çalışır. Okuduğu hiçbir veri kurumun dışına çıkmaz; raporlarda değerlerin
kendisi asla yer almaz.

> **Durum: 0.3.0.** Künye dosya ve klasörleri, SQLite dosyalarını, S3 bucket'larını ve
> PostgreSQL, MySQL ve MariaDB veritabanlarını tarar. Raporu metin, JSON, HTML ya da PDF
> olarak verir, VERBİS'e yönelik envanteri CSV ya da XLSX olarak yazar ve iki taramayı
> karşılaştırır.

## Neleri bulur

| Veri | Eşleşme nasıl doğrulanır |
|---|---|
| T.C. Kimlik Numarası (ve 99 ile başlayan yabancı kimlik numarası, YKN) | 11 hane, ilk hane 0 değil, iki kontrol hanesi doğrulanır |
| IBAN (TR) | `TR` + 24 hane, boşluklu yazım da tanınır; rezerv hane ve ISO 13616 mod-97 kontrolü |
| Telefon numarası | cep ve sabit hat; `+90`, `0090`, `0` ile ya da öneksiz; önek BTK numaralandırma planına göre kontrol edilir; 0850/0800/0900 hizmet numaraları ayrı sayılır |
| E-posta adresi | pratik bir adres kalıbı; `example.com` gibi örnek alan adları dikkate alınmaz |
| Araç plakası | 01–81 il kodu ve trafik yönetmeliğindeki harf/rakam grupları |
| Kredi kartı numarası | Luhn kontrolü **ve** bilinen bir kart şeması öneki ile uzunluğu (Visa, Mastercard, Troy, Amex, …); böylece IMEI ve SIM seri numaraları kart sanılmaz |

Tek bir eşleşen değer bulgu sayılmaz. Künye alanın bütününe bakar: alan adına, değerlerin
ne kadarının doğrulamadan geçtiğine ve ne kadar çeşitli olduklarına. Böylece 11 haneli
sayılarla dolu bir sipariş numarası sütunu kimlik numarası sütunu sanılmaz. Her bulgu bir
güven seviyesi (yüksek, orta, düşük) ve bu seviyenin gerekçesiyle gelir.

### Özel nitelikli veriler (KVKK madde 6)

Künye alan *adlarını* da okur: `kan_grubu`, `hastalik`, `sendika_uyeligi` ya da
`$.calisan.engellilik_durumu` gibi bir alan, bir özel nitelikli kategoriyi (sağlık, din,
sendika üyeliği, sabıka, biyometrik ve genetik veri vb.) gösteren alan olarak raporlanır.
Değerler incelenmediğinden bu bulgu her zaman düşük güvenlidir, hiçbir örnek taşımaz
(maskeli bile değil) ve `--fail-on high` ya da `medium` eşiğini tetiklemez; envanterde
"düşük (yalnızca alan adı)" yazar ve güven seviyesine bakılmadan "Özel Nitelikli Kişisel
Veri" = "Evet" ile listelenir. Serbest metinde bu sözcükler aranmaz. Cinsiyet, uyruk ve
medeni hal özel nitelikli değildir, raporlanmaz.

## Gizlilik ilkeleri

Künye bu kurallara göre geliştiriliyor.

- Raporlarda yalnızca konum, sayı, oran, güven seviyesi ve **maskeli** örnek
  (`12*******90`) yer alır; bir değerin en fazla dört karakteri görünür. `--no-samples`
  örnekleri tamamen kaldırır.
- Ham değerler hiçbir çıktıya, loga veya hata mesajına yazılmaz. Hata mesajları
  yazdığınız argümanı da tekrarlamaz: yanlış yere yapıştırılmış bir parola olabilir.
- Adlar da değer taşıyabilir (sahibinin T.C. kimlik numarasıyla kaydedilmiş bir
  özgeçmiş, kimlik numaralarıyla anahtarlanmış bir JSON haritası): dosya, klasör, sayfa
  ve sütun adlarında bulunan değerler maskelenir, değer olan bir JSON anahtarı `*`
  olarak gösterilir (`$.personel.*.eposta`).
- `--output` ile yazılan raporu yalnızca sahibi okuyabilir (Linux ve macOS'ta 0600
  izni): kişisel verinin nerede olduğunu gösterir.
- HTML rapor, betik ve dış kaynak içermeyen tek bir dosyadır.
- Künye o rapordan başka hiçbir şey yazmaz. Sembolik bağlantıları izlemez ve diskte
  olmayan bulut dosyalarını açmaz, çünkü açmak indirmeyi başlatır.
- Veri tutan önbellek ve geçici dosya yoktur; değerler bellekte gerektiğinden uzun
  tutulmaz (XLSX yazıcısı envanter için geçici bir dosya kullanır; envanterde değer yoktur).
- Veritabanları salt okunur transaction, sorgu ve kilit zaman aşımı ve örneklemeyle
  okunur; hiçbir tablo bütünüyle çekilmez. Künye `SELECT` ve kendi oturum ayarları
  dışında hiçbir komut göndermez.
- Parola taşıyan veritabanı adresleri yalnızca ortam değişkeninden alınır (`--db-env`);
  komut satırı argümanı olarak kabul edilmez, çünkü kabuk geçmişinde kalır. Her çıktıda
  adresin parolası `***` olarak, sorgu parametreleri olmadan gösterilir; adresi ya da
  SQL'i içerebilecek sürücü hata mesajları hiç gösterilmez.
- Kendi veritabanlarınız ve kendi S3 bucket'larınız dışında hiçbir ağ çağrısı yapılmaz.

## Hukuki danışmanlık değildir

Künye kişisel verilerin nerede bulunduğunu bulmanıza yardım eder. Bu işlemenin hukuka
uygun olup olmadığını söylemez ve VERBİS envanterinin yalnızca teknik sütunlarını
(kategori, konum, sayı) doldurur. İşleme amacı, hukuki sebep, saklama süresi ve alıcı
grupları sizin doldurmanız için boş bırakılır. Çıktıları hukuki danışmanlık yerine geçmez.

## Kullanım

```
pip install "kunye[xlsx]"     # xlsx ek paketi Excel dosyalarını okur ve yazar
kunye scan klasor/
kunye scan klasor/ ortak/musteriler.csv --format json --output rapor.json
kunye scan klasor/ --fail-on high --quiet    # CI'da: yüksek güvenli bulgu varsa çıkış kodu 1
kunye scan uygulama/veri.db                  # bir SQLite dosyası

pip install "kunye[pdf]"       # ya da kunye[html]; csv ve json ek paket istemez
kunye scan klasor/ --format pdf --output rapor.pdf
kunye scan klasor/ --format csv --output envanter.csv
kunye compare onceki.json simdiki.json --fail-on high   # iki --format json raporu

pip install "kunye[s3]"
kunye scan s3://bucket-adi/onek/

pip install "kunye[postgres]"  # ya da kunye[mysql]; tüm ek paketler için kunye[all]
read -rs KUNYE_CRM && export KUNYE_CRM   # postgresql://kunye_okur:…@db.example.local/crm adresini yapıştırın
kunye scan --db-env KUNYE_CRM --format json --output crm.json
```

| Seçenek | Anlamı |
|---|---|
| `KAYNAK ...` | Taranacak dosya ya da klasörler (SQLite dosyaları dahil; klasörler alt klasörleriyle taranır) ya da `s3://bucket/onek`. |
| `--db-env DEĞİŞKEN` | Veritabanı adresini tutan ortam değişkeninin adı; birden fazla verilebilir. Veritabanları dosya ve klasörlerden sonra taranır. |
| `--format text\|json\|html\|pdf\|csv\|xlsx` | Rapor biçimi: Türkçe metin (varsayılan), JSON (`schemas/report.v1.json`), okumak için HTML ya da PDF, envanter için CSV ya da XLSX (bkz. Raporlar). `pdf` ve `xlsx` için `--output` gerekir. |
| `--output DOSYA` | Raporu ekrana değil DOSYA'ya yazar. |
| `--sample-size N` | Her dosya, sayfa ya da tablo için incelenecek satır sayısı, 1–100.000 (varsayılan 1.000). |
| `--no-samples` | Rapora maskeli örnek koymaz. |
| `--fail-on high\|medium\|low` | Bu güven seviyesinde ya da üstünde bulgu varsa 1 koduyla çıkar. |
| `--exclude DESEN` | Bu glob desenine uyan dosya ve klasörleri atlar; birden fazla verilebilir. `.git`, `.hg` ve `.svn` her zaman atlanır. |
| `--quiet` | İlerleme mesajlarını göstermez. |

Komut mesajları ve raporlar Türkçedir.

## Raporlar

| Biçim | Ek paket | Ne verir |
|---|---|---|
| `text` | gerekmez | Tam rapor: güven seviyesine göre bulgular, atlananlar, okunamayanlar. |
| `json` | gerekmez | Aynısı veri olarak (`schemas/report.v1.json`); `kunye compare` bunu okur. |
| `html` | `html` | Tam rapor, kendi içinde bütün tek bir sayfa. |
| `pdf` | `pdf` | Tam rapor, A4 sayfalar (ğ, ş, ı ve İ için DejaVu Sans pakete dahildir). |
| `csv` | gerekmez | Envanter: bulgu başına bir satır, Türkçe Excel için (`;`, BOM'lu UTF-8, yalnızca tam sayılar). |
| `xlsx` | `xlsx` | Envanter, çalışma kitabı olarak. |

Envanter, KVKK Kurumu'nun örnek kişisel veri envanterindeki sütunları aynı sırayla
(Departman, Faaliyet, Veri Kategorisi, Kişisel Veri, … Teknik Tedbirler), ardından
Kaynak, Dosya/Tablo, Alan, Tahmini Kayıt Sayısı, Güven ve Tarama Tarihi sütunlarını
içerir. Künye kategoriyi, veri türünü ve teknik sütunları doldurur; yalnızca kurumunuzun
yanıtlayabileceği sütunlar boş kalır. Yüksek ve orta güvenli bulguları listeler; düşük
güvenliler tam raporlarda durur. Bir tablolama programının formül sanacağı CSV hücresi
`'` ile başlar.

### İki taramayı karşılaştırmak

```
kunye scan klasor/ --format json --output 2026-11.json
kunye scan klasor/ --format json --output 2026-12.json
kunye compare 2026-11.json 2026-12.json
```

Karşılaştırma yeni, güven seviyesi değişen ve artık görülmeyen bulguları listeler
(`--format json`: `schemas/compare.v1.json`). Bir bulgu kaynağı, dosyası ya da tablosu,
alanı ve veri türüyle tanınır; bu yüzden aynı kaynakları aynı biçimde yazarak tarayın.
Görülmeyen bir bulgu silinmiş olmak zorunda değildir: yeni taramanın neleri atladığına
bakın. `--fail-on` verilirse, o seviyede ya da üstünde yeni ya da güveni yükselen bir
bulgu olduğunda çıkış kodu 1 olur.

## Desteklenen dosyalar

| Biçim | Uzantılar | Nasıl okunur |
|---|---|---|
| CSV | `.csv`, `.tsv` | ayraç (`,` `;` sekme `\|`) ve başlık satırı kendiliğinden bulunur |
| Metin | `.txt`, `.log` | her satır serbest metin olarak |
| JSON | `.json` | iç içe anahtarlar `$.musteri.eposta` gibi yollara dönüşür |
| JSON Lines | `.jsonl`, `.ndjson` | her satırda bir nesne |
| Excel | `.xlsx`, `.xlsm` | her sayfa ayrı ayrı; `xlsx` ek paketi gerekir |
| SQLite | uzantısız, `.db`, `.sqlite`, `.sqlite3`, `.db3`, `.s3db`, `.sl3` | adından değil başlığından tanınır; her tablo ayrı ayrı (bkz. Veritabanları) |

Metin dosyaları UTF-8 olarak, dosya bayt sırası işaretiyle (BOM) başlıyorsa UTF-16 ya
da UTF-32 olarak (PowerShell ve Not Defteri'nin "Unicode" seçeneği UTF-16 yazar), değilse
Türkçe Windows ve Excel'in kullandığı Windows-1254 olarak okunur. Büyük dosyalardan örneklem alınır: en fazla
1.000.000 satır sayılır ve bunlara yayılmış `--sample-size` kadar satır incelenir;
rapordaki kayıt sayıları örneklemden ölçeklenmiş tahminlerdir.

Rapor atlanan her şeyi nedeniyle listeler: diğer dosya türleri (`.xls`, `.docx`, `.pdf`,
…), sembolik bağlantılar ve bağlantı noktaları, aygıt ve kanallar, diskte olmayan bulut
dosyaları, okuma izni olmayan dosyalar ve bir sınırı aşan dosyalar. Sınırlar: CSV, metin
ve JSON dosyaları için 200 MiB; XLSX dosyası için 50 MiB, ayrıca zip bombasına karşı
denetim (10.000 üye, açılmış 500 MiB, sıkıştırma oranı 100); JSON'da 64 iç içe seviye;
kaynak başına 100.000 dosya ve 64 klasör derinliği; dosya ya da sayfa başına 1.000 alan;
hücre başına 10.000 karakter. Satır, alan ya da hücre sınırına ulaşan veya okunamayan
bir satıra gelen dosya "kısmen taranan" olarak bildirilir.

## S3

```
pip install "kunye[s3]"
kunye scan s3://bucket/onek/
```

Kimlik bilgileri ve bölge boto3'ün alışılmış yerlerinden gelir (ortam değişkenleri, ortak
config ve credentials dosyaları, tek oturum açma profili, sunucu rolü); Künye'ye hiç
verilmez. Yalnızca `ListObjectsV2` ve `GetObject` çağrılır. Gereken IAM politikasının
tamamı:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"},
    {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::BUCKET/*"}
  ]
}
```

Kendi KMS anahtarınızla şifrelenen (SSE-KMS) bir bucket için o anahtarda `kms:Decrypt`
izni de gerekir; bu izin olmadan her nesne yetki yok diye atlanır.

Nesneler diske hiç yazılmadan, dosyaların sınırlarıyla (bkz. Desteklenen dosyalar) belleğe
okunur; 200 MiB'ı aşan bir metin nesnesi kısmen okunur, sınırını aşan bir JSON ya da
Excel nesnesi indirilmeden atlanır. `--exclude` ile `.git`, `.hg`, `.svn` anahtar
klasörlerinde de geçerlidir; listeleme `max_files` ile sınırlıdır. SQLite nesneleri
okunmaz (bütün dosyayı diske indirmek gerekirdi), arşivlenmiş (Glacier) nesneler erişilemez
olarak listelenir. Nesne okumak S3'ün istek ve aktarım ücreti kadar maliyetlidir.

## Veritabanları

| Veritabanı | Adres | Ek paket |
|---|---|---|
| SQLite | doğrudan verilen ya da bir klasörde bulunan dosya yolu | gerekmez |
| PostgreSQL | `postgresql://kullanici:parola@sunucu:5432/veritabani` (ya da `postgres://`) | `postgres` (psycopg) |
| MySQL, MariaDB | `mysql://kullanici:parola@sunucu:3306/veritabani` (ya da `mariadb://`) | `mysql` (PyMySQL) |

Adresi bir ortam değişkenine koyun ve değişkenin adını `--db-env` ile verin; argüman
olarak yazılan adres reddedilir, çünkü parola kabuk geçmişinde kalır. Aynı nedenle
adresi bir `export` satırına da yazmayın: yukarıdaki gibi ekranda göstermeden okuyun
(bash'te `read -rs`; PowerShell'de
`$env:KUNYE_CRM = [Net.NetworkCredential]::new('', (Read-Host -AsSecureString)).Password`)
ya da bir parola yöneticisinden veya yalnızca sizin okuyabildiğiniz bir dosyadan alın. Paroladaki özel
karakterleri yüzde kodlamasıyla yazın (`@` yerine `%40`). Veritabanı adı içermeyen bir
MySQL adresi sistem şemaları dışındaki bütün şemaları tarar; bir PostgreSQL adresi
veritabanının `pg_catalog`, `information_schema`, geçici ve TOAST şemaları dışındaki
bütün şemalarını tarar.

Künye'ye yalnızca okuyabilen bir kullanıcı verin. Künye oturumları zaten salt okunur
açar, ama güvenceyi salt okunur kullanıcı sağlar:

```sql
-- PostgreSQL 14 ve sonrası: veritabanındaki bütün tabloları okuma
CREATE ROLE kunye_okur LOGIN PASSWORD '…';
GRANT pg_read_all_data TO kunye_okur;
-- ya da şema şema
GRANT USAGE ON SCHEMA public TO kunye_okur;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO kunye_okur;

-- MySQL ve MariaDB
CREATE USER 'kunye_okur'@'%' IDENTIFIED BY '…';
GRANT SELECT ON crm.* TO 'kunye_okur'@'%';
```

Tablolar nasıl okunur:

- Her sorgu, ilk sorgusundan önce sorgu zaman aşımı (30 saniye) ve kilit bekleme
  zaman aşımı (2 saniye) ayarlanan salt okunur bir transaction içinde çalışır.
  Bağlantının kendisi 10 saniyede zaman aşımına uğrar. Bir veritabanı adresinden en
  fazla 1.000 tablo okunur (veritabanı adı içermeyen bir MySQL adresinde bu sınır
  bütün sunucu içindir).
- Yalnızca tablolar okunur: view, materialized view, foreign table ve SQLite sanal
  tabloları okunmaz. Bölümlenmiş (partitioned) bir PostgreSQL tablosu bölümleri
  üzerinden okunur.
- Değerler veritabanında 10.000 karaktere kısaltılır; çok büyük bir değer ağdan
  bütünüyle geçmez. İkili ve mekânsal sütunlar (`bytea`, `BLOB`, `VARBINARY`,
  `geometry`, …) atlanır ve listelenir.
- Büyük tablolardan örnek alınır: PostgreSQL'de tablonun istatistiği varsa (`ANALYZE`)
  `TABLESAMPLE SYSTEM … REPEATABLE` ile, MySQL ve MariaDB'de tek sütunlu tamsayı birincil
  anahtarın aralıklarıyla, SQLite'ta rowid aralıklarıyla. Bunlar olmayan ya da
  anahtarları aralıkların neredeyse yalnızca ilk satırları bulacağı kadar dengesiz
  dağılmış bir tablonun örneği ilk satırlarından alınır ve rapor bunu belirtir: böyle
  bir örnek tablonun tamamını temsil etmeyebilir.
- WAL kipindeki bir SQLite dosyası, yanında `-wal` ya da `-shm` dosyası oluşmayacak
  biçimde açılır. `SQL_ASCII` kodlamalı bir PostgreSQL veritabanı UTF-8 olarak okunur;
  UTF-8 olmayan baytlar yer tutucu karakterle değiştirilir.
- Zaman aşımına uğrayan, kilitli olan, tarama sırasında silinen ya da yetki olmadan
  okunamayan bir tablo atlanır ve listelenir; tarama sürer (kaynak kısmen okundu
  olarak bildirilir). Ulaşılamayan, girişi reddeden ya da tablo listesi okunamayan bir
  veritabanı başarısız olarak bildirilir (`connection_failed`, `auth_failed`,
  `read_error`).

TLS. PostgreSQL adresindeki parametreler libpq'ya olduğu gibi gider: `sslmode`
varsayılan olarak `prefer`'dır; doğrulanmış bağlantı için
`?sslmode=verify-full&sslrootcert=/yol/ca.pem` kullanın. MySQL adresleri yalnızca
`mysql` istemcisinin parametrelerini kabul eder:
`?ssl-mode=DISABLED|REQUIRED|VERIFY_CA|VERIFY_IDENTITY&ssl-ca=/yol/ca.pem`. `ssl-mode`
verilmezse PyMySQL'in kendi varsayılanı geçerlidir ve bu sürüme göre değişir (1.2,
sertifikayı doğrulamadan TLS dener); doğrulanmış bağlantı için `ssl-ca` ile birlikte
`ssl-mode=VERIFY_IDENTITY` kullanın.

## Çıkış kodları

| Kod | Anlamı |
|---|---|
| 0 | Tarama bitti; `--fail-on` eşiğine ulaşan bulgu yok (ya da `--fail-on` verilmedi). |
| 1 | `--fail-on` eşiğine ulaşıldı. |
| 2 | Kullanım veya yapılandırma hatası (hatalı seçenek, tanımlı olmayan ya da veritabanı adresi tutmayan bir `--db-env` değişkeni, argüman olarak verilmiş veritabanı adresi, hatalı bir `s3://` adresi, eksik ek paket, `--output` olmadan `pdf` ya da `xlsx`, `compare`'ın rapor olarak okuyamadığı bir dosya). |
| 3 | En az bir kaynak hiç okunamadı (yol yok, bağlantı kurulamadı, giriş reddedildi, tablo listesi okunamadı) ya da beklenmeyen bir hata Künye'yi durdurdu. Bir kaynağın içinde atlanan dosya ve tablolar sayılmaz. |
| 130 | Kullanıcı tarafından kesildi (Ctrl+C). |

Birden fazlası geçerliyse 2, 3'ten; 3 de 1'den önce gelir. Rapor yine her şeyi listeler.
Beklenmeyen bir hata yalnızca türünü yazar, veri içerebilecek mesajını asla yazmaz;
her adımın dosya, satır ve fonksiyonunu görmek için `KUNYE_DEBUG=1` ayarlayın.

## Geliştirme

Python 3.11 veya üstü ve [uv](https://docs.astral.sh/uv/) gerekir.

```
uv venv .venv
uv pip install -e ".[dev]"
```

Her committen önce geçmesi gereken kalite kapısı:

```
ruff format --check . && ruff check . && mypy && pytest --cov --cov-fail-under=90
```

pytest `--assert=plain` ile çalışır; böylece başarısız bir test, üretilmiş bir değeri CI
loguna yazamaz. Yerelde ayrıntılı karşılaştırma gerektiğinde `--assert=rewrite` ekleyin.

Komutu denemek için örnek dosyalar:

```
python scripts/make_samples.py --seed 1 --out samples
kunye scan samples
```

`samples/` git tarafından yok sayılır (içinde bir SQLite dosyası, `crm.db` de
vardır). İçindeki `expected.json` taramanın bildirmesi
gereken her bulguyu listeler; `tests/test_samples.py` taramayı buna göre denetler.
Tasarım belgesindeki sınıflandırma benchmark'ı (§7.5, sentetik bir derlem üzerinde alan
düzeyinde kesinlik ve duyarlılık) testlerle birlikte çalışır:
`pytest tests/test_benchmark.py`.

`tests/db` içindeki testler bu makinede PostgreSQL, MySQL ve MariaDB sunucuları ister;
adresleri tanımlı değilse atlanır, `127.0.0.1`, `::1` ve `localhost` dışındaki her
sunucuyu reddeder. Docker ile:

```
docker run -d --name kunye-pg -e POSTGRES_PASSWORD=kunye-local -p 127.0.0.1:55432:5432 postgres:17
docker run -d --name kunye-my -e MYSQL_ROOT_PASSWORD=kunye-local -p 127.0.0.1:53306:3306 mysql:8.4
docker run -d --name kunye-maria -e MARIADB_ROOT_PASSWORD=kunye-local -p 127.0.0.1:53307:3306 mariadb:11.4
export KUNYE_TEST_POSTGRES_URL=postgresql://postgres:kunye-local@127.0.0.1:55432/postgres
export KUNYE_TEST_MYSQL_URL=mysql://root:kunye-local@127.0.0.1:53306/
export KUNYE_TEST_MARIADB_URL=mariadb://root:kunye-local@127.0.0.1:53307/
pytest tests/db
```

CI bu testleri aynı üç sunucuya karşı çalıştırır.

Test verisi çalışma anında, sabit seed'li üreteçlerle (`kunye.synthetic`) üretilir. Repoya
asla gerçek kişisel veri koymayın; kontrol hanesi geçerli bir kimlik numarası, IBAN veya
kart numarası da koymayın, çünkü gerçek bir kişiye ait olabilir. Repoda böyle bir değer
bulunursa bir test başarısız olur.

## Lisans

MIT, bkz. [LICENSE](LICENSE).
