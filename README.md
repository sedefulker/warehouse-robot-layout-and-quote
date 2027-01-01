# Tusmec 3PL Depo Teklif ve Dijital İkiz Aracı

Bu proje, Tusmec Karma Robot Teknolojileri A.Ş. staj görevi için hazırlandı. Bir 3PL müşterisinin depo talebinden (form, serbest metin, RFQ dosyası veya kroki) başlayıp şunları üretir:

- 3 farklı 2D yerleşim varyantı ve basit bir 3D görünüm
- Malzeme listesi (BOM), CAPEX ve yıllık OPEX tahmini
- SimPy ile kapasite ve darboğaz analizi
- PDF teklif (kurumsal başlık, teklif numarası, geçerlilik süresi)
- TL karşılığı (TCMB kuru veya elle girilen kur) ve kayıtlı tekliflerin karşılaştırılması
- Gazebo için `.world` sahne dosyası (dijital ikiz çıktısı)

> **Not:** Projedeki kodun, raporların ve yazıların büyük bölümü yapay zeka araçlarıyla (Claude, Gemini) üretildi ve benim tarafımdan gözden geçirilip test edildi.

## Neler Çalışıyor

- **Girdi:** Form, serbest metin RFQ, `.txt` / `.pdf` RFQ dosyası, kroki (`.png`, `.jpg`, `.webp`, `.pdf`, `.dxf`). `.dwg` desteklenmez; DXF veya PDF olarak dışa aktarın.
- **Yerleşim:** `balanced` (2,8 m koridor), `high_density` (2,2 m koridor), `high_throughput` (3,4 m koridor) olmak üzere 3 varyant. Kabul, depolama, toplama, paketleme, sevkiyat, şarj alanları ve şematik bir konveyör şeridi çizilir.
- **Boyutlandırma:** Her varyant için ekipman adedi hesaplanır, SimPy ile test edilir, darboğaz çıkarsa ilgili ekipman artırılır (en fazla 4 tur).
- **Simülasyon:** SimPy, 8 saatlik tek vardiya, varsayılan 25 tekrar. Çok yoğun senaryolarda süre uzamasın diye tekrar sayısı 5 veya 10'a düşer. Kuyruk bekleme hedefi P95 ≤ 180 sn, ekipman doluluk hedefi ≤ %85.
- **Maliyet:** Fiyatlar `backend/data/equipment_prices.csv` dosyasından okunur. Arayüzden kendi `.csv` / `.xlsx` fiyat listenizi yükleyebilirsiniz. Palet gözü için %5 tampon hesaba katılır.
- **Para birimi:** Hesaplar USD bazlıdır. TL karşılığı TCMB günlük USD/TL satış kuru (`GET /api/v1/fx-rate`) ya da elle girilen kurla gösterilir. Hafta sonu ve tatilde en fazla 7 gün geriye gidilir; ağ yoksa son başarılı kur kullanılır ve `stale` işaretlenir.
- **Kayıtlı teklifler:** Teklif kaydedilir, listelenir, yeniden açılır, silinir ve iki teklif yan yana karşılaştırılır (`/api/v1/quotes`). Kayıtlar `backend/data/saved_quotes/` altında JSON olarak durur (Git'e eklenmez).
- **Kurumsal PDF:** Teklif numarası (`TSM-YYYYAAGG-NNNN`), geçerlilik süresi (30 gün) ve logo `backend/data/company.json` ile ayarlanır. Ödeme ve teslim koşulları **taslaktır** ("belirlenecektir" yazar); gerçek metinler Tusmec'ten gelince bu dosyada güncellenir. `logo.png` dosyası yoksa metin başlıkla devam eder.
- **Çıktılar:** PDF teklif ve Gazebo `.world` dosyası.
- **Üç hazır senaryo** (`GET /api/v1/presets`): küçük e-ticaret deposu (40×30 m), orta ölçekli perakende dağıtım (80×50 m), palet ağırlıklı lojistik merkezi (120×70 m, tam otomasyon).

## Kurulum

Gereksinimler: Python 3.12 ve Node.js 22 (GitHub Actions'ta bu sürümlerle test edilir). (Gazebo ve Open-RMF demoları için ayrıca Linux/WSL, ROS 2 ve Gazebo gerekir; aşağıya bakın.)

### Backend

```bash
cd backend
python -m venv venv
venv\Scripts\Activate.ps1      # Windows PowerShell
# source venv/bin/activate     # Linux / WSL / macOS
pip install -r requirements.txt
```

`backend/.env` dosyası oluşturun (örnek: `.env.example`):

```env
GEMINI_API_KEY=anahtarınız
LLM_MODEL=gemini-3.5-flash-lite
```

Anahtar yoksa veya LLM çağrısı başarısız olursa metin okuma, yerleşik kural tabanlı (regex) yönteme döner. Bu yöntem yaygın yazımları okur ("3 vardiya", "%60 palet", "palet (%80)", "yüzde 20'si palet", "günde / gün başına / her gün N sipariş", "sipariş başına N satır"); yalnızca alan verilirse ("5000 m2") boy/en oranını 3:2 varsayar ve bunu belirtir. Başka yazımlar okunamaz; okunamayan her alan "varsayılan" listesinde görünür. Kroki görselini okumak LLM gerektirir.

```bash
uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Arayüz `http://localhost:5173` adresinde açılır. `npm run build` sonrası `frontend/dist` oluşursa backend bunu `http://localhost:8000` adresinden de sunar.

## Testler

```bash
cd backend
pytest
```

Testlerin çalışması yaklaşık 1–3 dakika sürer (simülasyon içerir). Testler 3 hazır senaryoyu, simülasyonun aynı girdide aynı sonucu vermesini, konveyör şeridini, PDF ve Gazebo çıktısını, DXF okumayı ve `.dwg` reddini, kayıtlı teklifleri, kur servisini, yerleşimdeki yolların robot için sürülebilir olmasını, kapalı döngü denetleyicisini ve Open-RMF araçlarını (harita üretimi, yol izleme, yakınlık freni) kontrol eder. GitHub Actions'ta her push'ta backend testleri ve frontend derlemesi (`npm run build`) çalışır.

## Raporlar

Görevde istenen belgeler `docs/` klasöründedir:

- `PIYASA_VE_RAKIP_ANALIZI.md`: piyasa notu
- `DIJITAL_IKIZ_KARSILASTIRMA_RAPORU.md`: sekiz dijital ikiz aracının karşılaştırması
- `SECILEN_YOLUN_GEREKCESI.md`: seçilen yolun gerekçesi

## Demo Videosu

Open-RMF demosunun ekran kaydı `docs/gazebo_rmf_videosu.mp4` dosyasındadır: aracın ürettiği depoda, Open-RMF ile sürülen bir ağır ve bir hafif robot. Çalıştırma adımları aşağıdaki "Gazebo ve Open-RMF Demoları" bölümündedir.

## Referans Teklif Karşılaştırması

Görevdeki "elle hazırlanmış referansa göre ±%20" hedefi için `docs/referans_teklif.xlsx` dosyasında, aracın BOM'undan bağımsız basit kurallarla ve yayınlanmış fiyat aralıklarıyla bir referans hazırlandı. Bu bir tedarikçi teklifi değildir, bir tahmindir.

```bash
python scripts/compare_reference.py     # backend çalışırken, proje kök dizininden
```

Son sonuç (CAPEX, araç ile referans):

| Senaryo | Araç | Referans | Sapma |
| :--- | ---: | ---: | ---: |
| 1 | 474.242 USD | 505.939 USD | -%6,3 |
| 2 | 2.833.818 USD | 3.578.918 USD | -%20,8 |
| 3 | 3.979.203 USD | 7.446.530 USD | -%46,6 |

Yıllık OPEX (araç ve referans):

| Senaryo | Araç | Referans | Sapma |
| :--- | ---: | ---: | ---: |
| 1 | 382.848 USD | 462.287 USD | -%17,2 |
| 2 | 1.097.765 USD | 1.760.973 USD | -%37,7 |
| 3 | 783.911 USD | 755.734 USD | +%3,7 |

USD sonuçları kurdan bağımsızdır; kur yalnızca TL gösterimini değiştirir.

CAPEX'te yalnızca Senaryo 1 ±%20 bandının içinde; Senaryo 2 bandın hemen dışında (-%20,8), Senaryo 3 çok dışında. OPEX'te Senaryo 1 ve 3 bandın içinde, Senaryo 2 dışında. Senaryo 3'te ağır AMR sayısı araçta 39, referansta 118'dir. Fark iki varsayım farkından gelir: (1) referans giriş (inbound) akışını tam sayar, araç SimPy'de giriş akışını çıkış akışının %35'i kadar modeller (yaklaşık ×2); (2) referans robot başına saatte yaklaşık 10, araç yaklaşık 15 taşıma varsayar (yaklaşık ×1,5). İki tarafın da değeri ölçüm değil varsayımdır; hangisinin doğru olduğunu ancak gerçek bir tedarikçi teklifi gösterir. İşçilik maliyeti varsayımı doğrulanmamıştır. Referansı araca uydurmak için değiştirmedim; sapmalar olduğu gibi bırakıldı. Kesin sonuç için gerçek bir tedarikçi veya Tusmec örnek teklifi gerekir.

## Gazebo ve Open-RMF Demoları

Test ortamı: Windows + WSL Ubuntu 24.04, ROS 2 Jazzy, Open-RMF (`rmf_demos`, `~/rmf_ws` altında derlenmiş), Gazebo (`gz sim`) 8.x.

Araç, seçilen varyant için `.world` dosyası üretir ve Gazebo'da açılır. Robotların `cmd_vel` kanalları oluşur (`gz topic -l | grep cmd_vel`). Robotlar iki şekilde sürülür:

### 1) Kapalı döngü demosu (`scripts/gazebo_closed_loop_demo.py`)

Her adımda robotun konumuna bakılır ve hedefe göre hız komutu üretilir; hedefe varış ölçülür. Ön koşullar ve kullanım betiğin başındaki açıklamadadır. Engelden kaçınma yoktur.

### 2) Open-RMF ile filo yönetimi (`scripts/rmf/`)

Aracın ürettiği teklif ve `.world` dosyasından Open-RMF harita ve filo ayarı otomatik üretilir; iki robot (bir ağır, bir hafif) Open-RMF görevleriyle sürülür. Robotlara komutu Open-RMF (traffic schedule, fleet adapter, task dispatcher) verir; `rmf_gz_bridge.py` bu komutları Gazebo robotlarının kapalı döngü denetleyicisine çevirir ve konumu Gazebo'nun gerçek konumundan okur.

Ön koşul: arayüzde teklifi hesaplayıp **Kaydet**'e basmak ve `.world` dosyasını indirmek (`run_demo.sh` en son kayıtlı teklifi kullanır).

```bash
cd scripts/rmf
bash run_demo.sh prepare        # harita + filo ayarı üretir
bash run_demo.sh start          # Gazebo ve Open-RMF parçalarını başlatır
bash run_demo.sh patrol         # iki robot aynı yöne, farklı hedeflere
bash run_demo.sh patrol-karsi   # karşılaşma testi: ters yönlü görevler
bash run_demo.sh stop           # hepsini kapatır
```

Kayıtlar `~/rmf_logs` altındadır. Dünya dosyası yolu `WORLD` ortam değişkeniyle değiştirilebilir.

Gözlemlenenler (bilgisayarımdaki denemelerde): iki robot görevlerini bitirip şarj noktasına döndü; çarpışma görülmedi; Open-RMF trafik yönetimi ikinci robotu bekletti ya da dolaştırdı (adaptör günlüğünde "waiting for traffic", "Failed negotiation… Requesting replan"). İki robotun aynı anda başlaması garanti değildir; tek koridor ortak kullanıldığında biri bekletilir. Bu bir hata değil, trafik yönetimidir.

Bilinen sınırlar:

- **Sensör yok.** Robotlar önceden hazırlanmış, kontrol edilmiş rota ağını izler; duvar, raf ya da insanı algılamaz. Lidar eklenmedi. `rmf_gz_bridge.py` içindeki yakınlık freni yalnızca köprünün sürdüğü diğer robotları bilir, lidar yerine geçmez.
- Yalnızca 2 robot Open-RMF ile sürülür; `.world` dosyasında en fazla 6 robot vardır, kalanı park halindedir.
- Robotların konumu Gazebo'nun adsız konum mesajından, en yakın önceki konumla eşleştirilerek izlenir. 0,5 m'den yakın duran robotlar karışabilir.
- Pil simüle edilmez; görev dağıtımı basittir (sabit görevler).
- **TusCore denenmedi:** gerçek API dokümanı elimde yok.
- Rota ağı `.world` içindeki çarpışmalı nesnelere göre denetlenir; sığmayan yollar çıkarılır ve rapor yazılır.

## API Uç Noktaları

| Metot | Uç Nokta | Açıklama |
| :--- | :--- | :--- |
| GET | `/api/v1/health` | Servis durumu, özel fiyat listesi aktif mi |
| GET | `/api/v1/presets` | 3 hazır senaryo |
| POST | `/api/v1/parse-rfq` | Serbest metinden depo girdisi çıkarır |
| POST | `/api/v1/parse-rfq-file` | `.txt` / `.pdf` RFQ dosyasından girdi çıkarır |
| POST | `/api/v1/parse-floorplan` | Kroki dosyasından ölçü çıkarır |
| POST | `/api/v1/generate-quote` | 3 varyant için BOM, CAPEX/OPEX, yerleşim, simülasyon sonucu |
| POST / DELETE | `/api/v1/upload-prices` | Özel fiyat listesi yükler / siler |
| GET | `/api/v1/fx-rate` | TCMB günlük USD/TL satış kuru (alınamazsa 503, kur elle girilir) |
| POST / GET | `/api/v1/quotes` | Teklifi kaydeder / kayıtlı teklifleri listeler |
| GET | `/api/v1/quotes/compare?a=...&b=...` | İki kayıtlı teklifi karşılaştırır |
| GET / DELETE | `/api/v1/quotes/{id}` | Kayıtlı teklifi açar / siler |
| POST | `/api/v1/export-pdf` | Seçili varyant için PDF teklif |
| POST | `/api/v1/export-gazebo` | Seçili varyant için Gazebo `.world` |

## Bilinen Sınırlar

- **Fiyatlar kısmen doğrulandı.**
  - `equipment_prices.csv` içinde `price_status` sütunu her satırın durumunu gösterir (`listing_verified`, `range_source`, `derived_from_listing`, `unverified`). 4 satır kaynaklı, 4 satır (şarj istasyonu, paketleme istasyonu, reach truck, TusCore lisansı) varsayımdır. Varsayılan fiyatlar uluslararası (USD) ve Türkiye'ye uyarlanmadı.
  - Fiyat listesi `unit_price` ve `currency` sütunlarıyla yazılır; her satır kendi para biriminde (`TRY` ya da `USD`) olabilir, aynı dosyada karışık kullanılabilir. TRY satırları girilen kurla USD'ye çevrilir, kur yoksa açık bir hata verilir. EUR henüz desteklenmiyor. Eski biçim (`unit_price_usd` / `unit_price_try`) da çalışır.
  - `backend/data/turkiye_fiyat_sablonu.csv` boş şablondur. `backend/data/turkiye_fiyat_listesi.csv` web sayfalarından alınan 3 TL fiyatı içerir: palet rafı (Rafex, KDV belirtilmemiş), ağır AMR (Akinoid, KDV dahil mi belli değil) ve paketleme istasyonu (Ares, KDV hariç); diğer satırlar USD kalır.
  - Bunlar liste/başlangıç fiyatlarıdır, teklif değildir ve uygulama bunları kendiliğinden kullanmaz; arayüzden yüklenir. Gerçek TL fiyatları tedarikçi teklifi ya da Tusmec listesinden gelmelidir. Kaynak linkleri aynı dosyadaki `source_url` sütunundadır.
  - **İşçilik:** yıllık operatör maliyeti 14.500 USD varsayılır (kaynaksız varsayım, kurdan bağımsız). Karşılaştırma için: 2026 asgari ücretin işveren maliyeti yıllık 482.568 TL'dir (PwC Türkiye) ve 45 TL/USD kurunda yaklaşık 10.700 USD eder; varsayım bunun üstündedir. Gerçek değer Tusmec'ten alınmalıdır.
  - **Güvenlik:** sunucu yalnızca `localhost` kaynaklı tarayıcı isteklerine izin verir (başka adresler için `CORS_ORIGINS` ortam değişkeni, virgülle ayrılmış liste). Yüklenen dosyalar en fazla 10 MB olabilir.
- **Simülasyon modeli basit:** kabul akışında kalite kontrol ve tasnif yok, konveyör sabit gecikmeyle modellenir, operatörler simülasyonda kaynak değildir, forklift AMR'li senaryolarda dahil değildir, robot çarpışması ve şarj çevrimi modellenmez.
- **TusCore:** gerçek API'si bilinmiyor. Araç yalnızca robot ve rota bilgisini içeren bir topoloji alanı üretir (`docs/MIMARI.md`).
- **Kroki ve LLM yolları** gerçek kroki dosyalarıyla sınırlı denendi.
- **Ortalama taşıma mesafesi** hesabında sabit çarpanlar (0,85 / 1,06) kullanılıyor.
- **Gazebo ve Open-RMF:** sensör (lidar) yok, yalnızca 2 robot Open-RMF ile sürülüyor, pil simüle edilmiyor, TusCore denenmedi. Ayrıntı yukarıdaki bölümde.

## Dizin Yapısı

```text
tusmec_staj/
├── backend/        FastAPI uygulaması (app/), testler (tests/), fiyat listesi (data/)
├── frontend/       React + TypeScript arayüzü
├── docs/           Raporlar, mimari notu, referans teklif (xlsx), demo videosu
└── scripts/        Referans karşılaştırma, Gazebo kapalı döngü demosu, rmf/ (Open-RMF harita üretici, köprü, run_demo.sh)
```

## Kullanılan Teknolojiler

Backend: Python, FastAPI, Pydantic, SimPy, NumPy, Pandas, fpdf2, ezdxf, PyMuPDF, pypdf, openpyxl, OpenAI SDK (Gemini'ye bağlanmak için), Pytest.
Frontend: React, TypeScript, Vite, Tailwind CSS, Three.js.
Simülasyon: Gazebo (`gz sim`), ROS 2 (Jazzy), Open-RMF.