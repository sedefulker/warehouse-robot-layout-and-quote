# Tusmec 3PL Depo Teklif ve Dijital İkiz Aracı

Bu proje, Tusmec Karma Robot Teknolojileri A.Ş. staj görevi için hazırlandı. Bir 3PL müşterisinin depo talebinden (form, serbest metin, RFQ dosyası veya kroki) başlayıp şunları üretir:

- 3 farklı 2D yerleşim varyantı ve basit bir 3D görünüm
- Malzeme listesi (BOM), CAPEX ve yıllık OPEX tahmini
- SimPy ile kapasite ve darboğaz analizi
- PDF teklif
- Gazebo için `.world` sahne dosyası (dijital ikiz çıktısı)

> **Not:** Projedeki kodun, raporların ve yazıların büyük bölümü yapay zeka araçlarıyla (Claude, Gemini) üretildi ve benim tarafımdan gözden geçirilip test edildi.

## Neler Çalışıyor

- **Girdi:** Form, serbest metin RFQ, `.txt` / `.pdf` RFQ dosyası, kroki (`.png`, `.jpg`, `.webp`, `.pdf`, `.dxf`). `.dwg` desteklenmez; DXF veya PDF olarak dışa aktarın.
- **Yerleşim:** `balanced` (2,8 m koridor), `high_density` (2,2 m koridor), `high_throughput` (3,4 m koridor) olmak üzere 3 varyant. Kabul, depolama, toplama, paketleme, sevkiyat, şarj alanları ve şematik bir konveyör şeridi çizilir.
- **Boyutlandırma:** Her varyant için ekipman adedi hesaplanır, SimPy ile test edilir, darboğaz çıkarsa ilgili ekipman artırılır (en fazla 4 tur).
- **Simülasyon:** SimPy, 8 saatlik tek vardiya, varsayılan 25 tekrar. Çok yoğun senaryolarda süre uzamasın diye tekrar sayısı 5 veya 10'a düşer. Kuyruk bekleme hedefi P95 ≤ 180 sn, ekipman doluluk hedefi ≤ %85.
- **Maliyet:** Fiyatlar `backend/data/equipment_prices.csv` dosyasından okunur. Arayüzden kendi `.csv` / `.xlsx` fiyat listenizi yükleyebilirsiniz. Palet gözü için %5 tampon hesaba katılır.
- **Çıktılar:** PDF teklif ve Gazebo `.world` dosyası.
- **Üç hazır senaryo** (`GET /api/v1/presets`): küçük e-ticaret deposu (40×30 m), orta ölçekli perakende dağıtım (80×50 m), palet ağırlıklı lojistik merkezi (120×70 m, tam otomasyon).

## Kurulum

Gereksinimler: Python 3 ve Node.js. (Gazebo demosu için ayrıca Linux/WSL, ROS 2 ve Gazebo gerekir; aşağıya bakın.)

### Backend

```bash
cd backend
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux / WSL / macOS
pip install -r requirements.txt
```

`backend/.env` dosyası oluşturun (örnek: `.env.example`):

```env
GEMINI_API_KEY=anahtarınız
LLM_MODEL=gemini-3.5-flash-lite
```

Anahtar yoksa veya LLM çağrısı başarısız olursa metin okuma, yerleşik kural tabanlı (regex) yönteme döner. Bu durumda karmaşık cümleler eksik okunabilir. Kroki görselini okumak LLM gerektirir.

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

Testler 3 hazır senaryoyu, simülasyonun aynı girdide aynı sonucu vermesini, konveyör şeridini, PDF ve Gazebo çıktısını, DXF okumayı ve `.dwg` reddini kontrol eder.

## Raporlar

Görevde istenen belgeler `docs/` klasöründedir:

- `PIYASA_VE_RAKIP_ANALIZI.md`: piyasa notu
- `DIJITAL_IKIZ_KARSILASTIRMA_RAPORU.md`: sekiz dijital ikiz aracının karşılaştırması
- `SECILEN_YOLUN_GEREKCESI.md`: seçilen yolun gerekçesi

## Demo Videosu

Gazebo demosunun ekran kaydı `docs/gazebo_videosu.mp4` dosyasındadır (bir depo, bir ağır ve bir hafif robot).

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

Yalnızca Senaryo 1 ±%20 bandının içinde. Senaryo 2 bandın hemen dışında (-%20,8), Senaryo 3 çok dışında. Senaryo 3'te temel neden, referansta kullandığım AMR sayısı kuralının araçtan çok daha fazla robot çıkarmasıdır (118 ağır AMR, araçta 39). Bu kural benim basit varsayımım, bir ölçüm değil. Yıllık OPEX tahmini de üç senaryoda bandın dışındadır (araç %25–57 düşük çıkıyor); işçilik maliyeti varsayımı doğrulanmamıştır. Referansı araca uydurmak için değiştirmedim; sapmalar olduğu gibi bırakıldı. Kesin sonuç için gerçek bir tedarikçi veya Tusmec örnek teklifi gerekir.

## Gazebo Demosu

Test ortamı: Windows + WSL Ubuntu, ROS 2 Lyrical, Gazebo (`gz sim`) 10.5.0.

Yapılanlar:

- Araç, seçilen varyant için `.world` dosyası üretiyor ve Gazebo'da açılıyor.
- Robotların `cmd_vel` kanalları oluşuyor (`gz topic -l | grep cmd_vel`).
- Bir ağır ve bir hafif robot, ROS 2 (`rclpy`) düğümüyle `ros_gz_bridge` üzerinden sürüldü ve ekran kaydı alındı.

Çalıştırma (3 ayrı WSL terminali):

```bash
# Terminal 1: Gazebo
gz sim -r tusmec_warehouse_high_throughput.world

# Terminal 2: ROS 2 - Gazebo köprüsü (açık kalmalı)
source /opt/ros/lyrical/setup.bash
ros2 run ros_gz_bridge parameter_bridge \
  /model/tusmec_heavy_15/cmd_vel@geometry_msgs/msg/Twist@gz.msgs.Twist \
  /model/tusmec_light_03/cmd_vel@geometry_msgs/msg/Twist@gz.msgs.Twist

# Terminal 3: iki robotu sürer
source /opt/ros/lyrical/setup.bash
python3 scripts/gazebo_fleet_demo.py
```

Robot adları `.world` dosyasına göre değişebilir; önce `gz topic -l | grep cmd_vel` ile bakın.

Bilinen durum:

- Sürüş **açık döngüdür**: betik hızı belirli bir süre uygular, robotun gerçek konumunu okumaz. Bu yüzden robotun varış noktası yaklaşıktır.
- Robotlar arasında çarpışma kaçınma yok; bu filo yönetimi katmanının (Open-RMF veya TusCore) işidir ve denenmedi.
- Gazebo sahnesine en fazla 6 robot konuyor; yerleşim planındaki tüm robotlar Gazebo'ya aktarılmıyor.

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
| POST | `/api/v1/export-pdf` | Seçili varyant için PDF teklif |
| POST | `/api/v1/export-gazebo` | Seçili varyant için Gazebo `.world` |

## Bilinen Sınırlar

- **Fiyatlar kısmen doğrulandı.** `equipment_prices.csv` içinde `price_status` sütunu her satırın durumunu gösterir (`listing_verified`, `range_source`, `derived_from_listing`, `unverified`). 4 satır kaynaklı, 4 satır (şarj istasyonu, paketleme istasyonu, reach truck, TusCore lisansı) varsayımdır. Fiyatlar uluslararası (USD) ve Türkiye'ye uyarlanmadı. Kaynak linkleri aynı dosyadaki `source_url` sütunundadır.
- **Simülasyon modeli basit:** kabul akışında kalite kontrol ve tasnif yok, konveyör sabit gecikmeyle modellenir, operatörler simülasyonda kaynak değildir, forklift AMR'li senaryolarda dahil değildir, robot çarpışması ve şarj çevrimi modellenmez.
- **TusCore:** gerçek API'si bilinmiyor. Araç yalnızca robot ve rota bilgisini içeren bir topoloji alanı üretir (`docs/MIMARI.md`).
- **Kroki ve LLM yolları** gerçek kroki dosyalarıyla sınırlı denendi.
- **Ortalama taşıma mesafesi** hesabında sabit çarpanlar (0,85 / 1,06) kullanılıyor.
- **Gazebo:** robotlar için çarpışma kaçınma yok, bu filo yönetimi (Open-RMF veya TusCore) katmanının işidir.

## Dizin Yapısı

```text
tusmec_staj/
├── backend/        FastAPI uygulaması (app/), testler (tests/), fiyat listesi (data/)
├── frontend/       React + TypeScript arayüzü
├── docs/           Raporlar, mimari notu, referans teklif (xlsx), demo videosu
└── scripts/        Referans karşılaştırma betiği, hedef değerleri, Gazebo ROS 2 demo betiği
```

## Kullanılan Teknolojiler

Backend: Python, FastAPI, Pydantic, SimPy, NumPy, Pandas, fpdf2, ezdxf, PyMuPDF, pypdf, openpyxl, OpenAI SDK (Gemini'ye bağlanmak için), Pytest.
Frontend: React, TypeScript, Vite, Tailwind CSS, Three.js.
Simülasyon: Gazebo (`gz sim`), ROS 2.