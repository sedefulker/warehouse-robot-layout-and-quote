# Mimari ve Veri Akışı

Bu not, aracın katmanlarını ve TusCore/Gazebo'ya çıkan veriyi anlatır.

## 1. Katmanlar

```
Girdi (form / serbest metin / RFQ dosyası / kroki)
   -> llm_parser.py      : metinden parametre çıkarır (LLM veya regex yedeği). Sayı hesaplamaz.
   -> sizing_engine.py   : kural tabanlı boyutlandırma; BOM, CAPEX, OPEX, ROI (sayıları bu motor üretir)
   -> layout_engine.py   : ızgara tabanlı 2D yerleşim, 3 varyant, yol ağı (düğüm/kenar), robot konumları
   -> simpy_engine.py    : SimPy ayrık olay simülasyonu; kapasite, kuyruk, darboğaz
   -> main.py            : kapalı döngü (BOM -> SimPy -> darboğaz ekipmanı artır -> tekrar) ve REST API
   -> pdf_generator.py   : müşteriye PDF teklif (Türkçe sayı biçimi)
   -> fx_service.py      : TCMB USD/TL kuru (önbellekli)
   -> quote_store.py     : kayıtlı teklifler (JSON); company.py: firma/teklif no ayarları (company.json)
   -> gazebo_exporter.py : Gazebo (gz sim) .world dosyası
Arayüz: React (frontend/) -> 2D Canvas, 3D Three.js, BOM, SimPy sekmeleri
```

LLM yalnızca girdi ayrıştırmada (metin, RFQ dosyası, kroki görüntüsü) kullanılır. Ekipman adetlerini ve maliyeti
LLM değil `sizing_engine.py` üretir. DXF kroki LLM gerektirmez, geometriden okunur.

## 2. API uçları (main.py)

| Uç | Görev |
|---|---|
| GET /api/v1/health | sağlık kontrolü |
| GET /api/v1/presets | 3 hazır örnek senaryo |
| GET /api/v1/fx-rate | TCMB USD/TL kuru (alınamazsa 503) |
| POST/GET /api/v1/quotes, GET /quotes/compare, GET/DELETE /quotes/{id} | teklifi kaydet, listele, karşılaştır, aç, sil |
| POST /api/v1/parse-rfq, /parse-rfq-file | metin / dosya -> WarehouseInput |
| POST /api/v1/parse-floorplan | PNG, JPG, WEBP, PDF, DXF kroki -> WarehouseInput (DWG desteklenmez) |
| POST /api/v1/generate-quote | WarehouseInput -> QuoteResponse |
| POST/DELETE /api/v1/upload-prices | özel fiyat listesi (csv/xlsx) yükle / sıfırla |
| POST /api/v1/export-pdf, /export-gazebo | PDF teklif / Gazebo sahnesi |

## 3. TusCore topoloji JSON'u (`layouts[i].tuscore_topology`)

Koordinat sistemi: `coordinate_frame = "warehouse_origin_bottom_left_m"`: başlangıç noktası binanın sol alt köşesi,
X uzunluk, Y genişlik, birim metre.

| Alan | Anlamı |
|---|---|
| warehouse_bounds_m | `{length_x, width_y}` bina ölçüleri |
| nodes[] | Yol ağı düğümleri: `id`, `x`, `y`, `zone` (picking, packing, charging, aisle, storage_aisle) |
| edges[] | Düğümler arası bağlantı: `from`, `to`, `distance_m` (çift yönlü varsayılır) |
| robots[] | Robot başlangıç konumları: `robot_id`, `robot_type` (light_amr/heavy_amr), `x`, `y`, `theta`, `max_speed_mps`, `payload_kg` |
| aisle_count, rack_block_count | koridor ve raf bloğu sayıları |
| rack_footprint_cells, net_rack_area_m2, rack_tiers, rack_linear_meters | raf geometrisi |
| storage_position_estimate | yerleşimin sağladığı tahmini palet gözü sayısı |
| conveyor_drawn_length_m | çizimdeki şematik konveyör uzunluğu (BOM'daki CONV_BELT metresinden bağımsızdır) |
| receiving_dock_count, shipping_dock_count | kabul ve sevkiyat rampa sayıları |

Her varyant (`balanced`, `high_density`, `high_throughput`) için kendi `bom`, `costs` ve `simulation` nesnesi vardır;
üst düzey `QuoteResponse.bom/costs/simulation` "balanced" varyantın sonucudur.

## 4. Gazebo ve ROS 2

- `export-gazebo` her robotu diferansiyel sürüşlü (gz-sim-diff-drive-system) model olarak yazar. Demo sahnesine
  RAM sınırı nedeniyle en fazla 6 robot (hafif + ağır karışık) konur.
- Sürüş komutu konusu: `/model/<robot_id>/cmd_vel` (Gazebo tarafı, `gz.msgs.Twist`), odometri: `/model/<robot_id>/odom`.
- ROS 2 ile sürmek için `ros_gz_bridge` ile bu konular `geometry_msgs/msg/Twist` ve `nav_msgs/msg/Odometry`
  tiplerine köprülenir. Köprü komutu README'dedir.

## 5. TusCore bağlantısı hakkında

TusCore'un gerçek API/şeması bu projede bilinmemektedir. `tuscore_topology` Tusmec'in kendi filo yazılımına
bağlanmak için tasarlanmış **varsayılan bir şemadır**; gerçek TusCore şeması öğrenildiğinde bir adaptör
(dönüştürücü) yazılması yeterlidir: düğüm/kenar grafı ve robot listesi genel bir filo yönetimi girdisidir
ve mimari bu bağlantıyı kapatmaz.

## 6. Sınırlar

Simülasyon sınırları arayüzde "Model Sınırları" olarak gösterilir (`simpy_engine.MODEL_LIMITATIONS`).
Fiyatların bir kısmı yayınlanmış kaynaklara dayanır (`source_url` dolu), kalanı varsayımdır. Kaynağı boş olan satırlar BOM'da "doğrulanmadı" olarak görünür.