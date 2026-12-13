# Künye

[English](README.md)

Künye, kurumunuzun dosyalarında ve veritabanlarında kişisel verileri bulur ve KVKK
sorumlusunun üzerinde çalışabileceği bir envanter çıkarır: hangi alanda hangi tür kişisel
veri var, yaklaşık kaç kayıt var ve bulgu ne kadar kesin. Kendi bilgisayarınızda ve kendi
ağınızda çalışır. Okuduğu hiçbir veri kurumun dışına çıkmaz; raporlarda değerlerin
kendisi asla yer almaz.

> **Durum: geliştirme aşamasında (faz 0).** Tespit ediciler ve testleri hazır. Dosya
> taraması 0.1.0, veritabanı taraması 0.2.0 sürümüyle gelecek; aşağıdaki komutlar
> planlanan kullanımdır, henüz çalışmaz.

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

Künye bu kurallara göre geliştiriliyor; raporlar, veritabanları ve bağlantılarla ilgili
olanlar bu özellikler geldikçe yürürlüğe girer.

- Raporlarda yalnızca konum, sayı, oran, güven seviyesi ve **maskeli** örnek
  (`12*******90`) yer alır; bir değerin en fazla dört karakteri görünür. `--no-samples`
  örnekleri tamamen kaldırır.
- Ham değerler hiçbir çıktıya, loga veya hata mesajına yazılmaz.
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

## Planlanan kullanım

```
kunye scan [KAYNAK ...] [--db-env DEĞİŞKEN ...]
           [--format text|json|html|pdf|csv|xlsx] [--output DOSYA]
           [--sample-size N] [--no-samples] [--fail-on high|medium|low]
           [--exclude DESEN ...] [--quiet]
kunye --version
```

```
kunye scan ./paylasim --format csv --output envanter.csv
DB_URL=postgresql://kunye@db.local/crm kunye scan --db-env DB_URL --fail-on high
```

Komut mesajları ve raporlar Türkçedir; CSV envanteri Türkçe Excel'de doğrudan açılır.

## Çıkış kodları

| Kod | Anlamı |
|---|---|
| 0 | Tarama bitti; `--fail-on` eşiğine ulaşan bulgu yok (ya da `--fail-on` verilmedi). |
| 1 | `--fail-on` eşiğine ulaşıldı. |
| 2 | Kullanım veya yapılandırma hatası (hatalı seçenek, eksik ortam değişkeni, argüman olarak verilmiş veritabanı adresi, bir format için eksik ek paket). |
| 3 | En az bir kaynak hiç okunamadı (bağlantı kurulamadı, yol yok). Bir kaynağın içinde atlanan dosyalar sayılmaz. |
| 130 | Kullanıcı tarafından kesildi (Ctrl+C). |

Birden fazlası geçerliyse 2, 3'ten; 3 de 1'den önce gelir. Rapor yine her şeyi listeler.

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

Test verisi çalışma anında, sabit seed'li üreteçlerle (`kunye.synthetic`) üretilir. Repoya
asla gerçek kişisel veri koymayın; kontrol hanesi geçerli bir kimlik numarası, IBAN veya
kart numarası da koymayın, çünkü gerçek bir kişiye ait olabilir. Repoda böyle bir değer
bulunursa bir test başarısız olur.

## Lisans

MIT, bkz. [LICENSE](LICENSE).
