# Künye

[English](README.md)

Künye, kurumunuzun dosyalarında ve veritabanlarında kişisel verileri bulur ve KVKK
sorumlusunun üzerinde çalışabileceği bir envanter çıkarır: hangi alanda hangi tür kişisel
veri var, yaklaşık kaç kayıt var ve bulgu ne kadar kesin. Kendi bilgisayarınızda ve kendi
ağınızda çalışır. Okuduğu hiçbir veri kurumun dışına çıkmaz; raporlarda değerlerin
kendisi asla yer almaz.

> **Durum: 0.1.0.** Künye dosya ve klasörleri tarar. Veritabanı taraması 0.2.0 ile,
> HTML, PDF, CSV ve XLSX raporlar daha sonra gelecek.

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

## Gizlilik ilkeleri

Künye bu kurallara göre geliştiriliyor. Dosyalar ve raporlarla ilgili olanlar 0.1.0'dan
beri geçerli; veritabanları ve bağlantılarla ilgili olanlar 0.2.0 ile yürürlüğe girer.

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
- Künye o rapordan başka hiçbir şey yazmaz. Sembolik bağlantıları izlemez ve diskte
  olmayan bulut dosyalarını açmaz, çünkü açmak indirmeyi başlatır.
- Önbellek ve geçici dosya yoktur; değerler bellekte gerektiğinden uzun tutulmaz.
- Veritabanları salt okunur transaction, sorgu zaman aşımı ve örneklemeyle okunur; hiçbir
  tablo bütünüyle çekilmez.
- Kimlik bilgileri yalnızca ortam değişkeninden alınır; komut satırı argümanı olarak
  istenmez, çünkü shell geçmişinde kalır. Bağlantı dizeleri loglanırken şifre maskelenir.
- Kendi veritabanlarınız ve kendi S3 bucket'larınız dışında hiçbir ağ çağrısı yapılmaz.

## Hukuki danışmanlık değildir

Künye kişisel verilerin nerede bulunduğunu bulmanıza yardım eder. Bu işlemenin hukuka
uygun olup olmadığını söylemez ve VERBİS envanterinin yalnızca teknik sütunlarını
(kategori, konum, sayı) doldurur. İşleme amacı, hukuki sebep, saklama süresi ve alıcı
grupları sizin doldurmanız için boş bırakılır. Çıktıları hukuki danışmanlık yerine geçmez.

## Kullanım

```
pip install "kunye[xlsx]"     # xlsx ek paketi Excel dosyalarını okur
kunye scan klasor/
kunye scan klasor/ ortak/musteriler.csv --format json --output rapor.json
kunye scan klasor/ --fail-on high --quiet    # CI'da: yüksek güvenli bulgu varsa çıkış kodu 1
```

| Seçenek | Anlamı |
|---|---|
| `KAYNAK ...` | Taranacak dosya ya da klasörler; klasörler alt klasörleriyle taranır. |
| `--format text\|json` | Rapor biçimi: Türkçe metin (varsayılan) ya da JSON (`schemas/report.v1.json`). |
| `--output DOSYA` | Raporu ekrana değil DOSYA'ya yazar. |
| `--sample-size N` | Her dosya ya da sayfa için incelenecek satır sayısı, 1–100.000 (varsayılan 1.000). |
| `--no-samples` | Rapora maskeli örnek koymaz. |
| `--fail-on high\|medium\|low` | Bu güven seviyesinde ya da üstünde bulgu varsa 1 koduyla çıkar. |
| `--exclude DESEN` | Bu glob desenine uyan dosya ve klasörleri atlar; birden fazla verilebilir. `.git`, `.hg` ve `.svn` her zaman atlanır. |
| `--quiet` | İlerleme mesajlarını göstermez. |

Komut mesajları ve raporlar Türkçedir. Planlananlar: `--db-env DEĞİŞKEN` ile veritabanı
kaynakları (0.2.0); HTML, PDF, CSV ve XLSX raporlar.

## Desteklenen dosyalar

| Biçim | Uzantılar | Nasıl okunur |
|---|---|---|
| CSV | `.csv`, `.tsv` | ayraç (`,` `;` sekme `\|`) ve başlık satırı kendiliğinden bulunur |
| Metin | `.txt`, `.log` | her satır serbest metin olarak |
| JSON | `.json` | iç içe anahtarlar `$.musteri.eposta` gibi yollara dönüşür |
| JSON Lines | `.jsonl`, `.ndjson` | her satırda bir nesne |
| Excel | `.xlsx`, `.xlsm` | her sayfa ayrı ayrı; `xlsx` ek paketi gerekir |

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

## Çıkış kodları

| Kod | Anlamı |
|---|---|
| 0 | Tarama bitti; `--fail-on` eşiğine ulaşan bulgu yok (ya da `--fail-on` verilmedi). |
| 1 | `--fail-on` eşiğine ulaşıldı. |
| 2 | Kullanım veya yapılandırma hatası (hatalı seçenek, eksik ortam değişkeni, argüman olarak verilmiş veritabanı adresi, bir format için eksik ek paket). |
| 3 | En az bir kaynak hiç okunamadı (bağlantı kurulamadı, yol yok) ya da beklenmeyen bir hata Künye'yi durdurdu. Bir kaynağın içinde atlanan dosyalar sayılmaz. |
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

`samples/` git tarafından yok sayılır. İçindeki `expected.json` taramanın bildirmesi
gereken her bulguyu listeler; `tests/test_samples.py` taramayı buna göre denetler.
Tasarım belgesindeki sınıflandırma benchmark'ı (§7.5, sentetik bir derlem üzerinde alan
düzeyinde kesinlik ve duyarlılık) testlerle birlikte çalışır:
`pytest tests/test_benchmark.py`.

Test verisi çalışma anında, sabit seed'li üreteçlerle (`kunye.synthetic`) üretilir. Repoya
asla gerçek kişisel veri koymayın; kontrol hanesi geçerli bir kimlik numarası, IBAN veya
kart numarası da koymayın, çünkü gerçek bir kişiye ait olabilir. Repoda böyle bir değer
bulunursa bir test başarısız olur.

## Lisans

MIT, bkz. [LICENSE](LICENSE).
