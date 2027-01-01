# Dijital İkiz Araçları Karşılaştırması (Senaryo 2)

## Nasıl hazırladım

Sekiz aracı görevde istenen beş ölçüte göre karşılaştırdım: kurulum süresi, donanım ihtiyacı, lisans maliyeti, öğrenme eğrisi ve TusCore ile bağlantı kolaylığı. İlk üç ölçütü araçların kendi sayfalarından okudum, linkleri tabloda var. Öğrenme eğrisi ve TusCore bağlantısı benim yorumum, kaynağı yok. Bulamadığım bilgiye "bulunamadı" yazdım, tahmin etmedim.

Araçlar üç seviyeye ayrılıyor: akış simülasyonu (SimPy, FlexSim, AnyLogic), fizik ve 3D (Gazebo, Isaac Sim, Visual Components), filo yönetimi (Open-RMF, Mega Blueprint).

## Tablo 1: Okuduğum bilgiler

| Araç | Lisans ve maliyet | Donanım ve kurulum | Kaynak |
| :--- | :--- | :--- | :--- |
| SimPy | MIT, ücretsiz | Python paketi, GPU gerekmiyor | [SimPy](https://simpy.readthedocs.io/en/latest/) |
| Gazebo + ros_gz | Açık kaynak, ücretsiz | ROS 2 Lyrical ile Gazebo Jetty. Kurulum `apt-get install ros-${ROS_DISTRO}-ros-gz` | [Gazebo ROS kurulumu](https://gazebosim.org/docs/all/ros_installation) |
| Isaac Sim | Eklentileri GitHub'da, çekirdeği kapalı. Lisans adını doğrulamadım | En az RTX 4080 (16 GB VRAM), 32 GB RAM, 50 GB SSD. RT çekirdeği olmayan GPU desteklenmiyor | [Gereksinimler](https://docs.isaacsim.omniverse.nvidia.com/latest/installation/requirements.html) |
| Open-RMF | Apache-2.0, ücretsiz | ROS 2 Humble, Jazzy, Kilted, Rolling. Kurulum `apt install ros-<dağıtım>-rmf-dev` veya Docker. Farklı marka robot için "fleet adapter" yazılıyor | [Open-RMF](https://github.com/open-rmf/rmf/) |
| Mega Blueprint | Bulunamadı | Donanım şartı ve indirme bilgisi bulunamadı. Filo yöneticisi robotlara VDA5050 ile bağlanıyor | [NVIDIA blogu](https://developer.nvidia.com/blog/simulating-robots-in-industrial-facility-digital-twins/) |
| FlexSim | Ticari. Express, Student, Educational ve Enterprise lisansı var. Fiyat yayınlanmamış | Bulunamadı | [Lisans sınırları](https://forums.autodesk.com/t5/flexsim-knowledge-base/flexsim-feature-limitations-by-license-type/ta-p/13530769) |
| AnyLogic | Ücretsiz PLE yalnızca eğitim için. Ticari kullanım Professional'da, fiyat teklifle. Üçüncü taraf bir site "$18.990+ / koltuk" yazıyor, AnyLogic'in kendi fiyatı değil | Bulunamadı | [AnyLogic sürümleri](https://anylogic.help/anylogic/ui/editions.html) |
| Visual Components | Ticari. Girişimlere 3 yıl, en fazla 3 indirimli lisans. Fiyat açıklanmamış | Bulunamadı | [Startup programı](https://www.visualcomponents.com/startup-program/) |

## Tablo 2: Benim yorumum ve denemelerim

| Araç | Öğrenme eğrisi | TusCore bağlantısı | Denedim mi? |
| :--- | :--- | :--- | :--- |
| SimPy | Düşük, Python bilene | Aynı Python arka uçta çalışıyor | Evet. Teklif aracımın simülasyon motoru |
| Gazebo | Orta. SDF ve ROS 2 köprüsü öğrenmek gerekiyor | ROS 2 kanalları üzerinden. Aracım `.world` dosyası üretiyor | Evet. Bir ağır ve bir hafif robotu konumlarını okuyarak (kapalı döngü) sürdüm, video kaydettim |
| Isaac Sim | Yüksek | ROS 2 köprüsü var, GPU gerekiyor | Hayır. GTX 1650'm gereksinimi karşılamıyor |
| Open-RMF | Yüksek. ROS 2 ve adapter yazmak gerekiyor | Çok markalı filo hedefine en yakın açık kaynak seçenek. Lyrical desteği okuduğum sayfada yok, bu yüzden ayrı bir Ubuntu 24.04'e Jazzy kurdum | Evet. Kendi deponla iki robotu (bir ağır, bir hafif) Open-RMF görevleriyle sürdüm, trafik yönetimi çalıştı. TusCore olmadan denedim |
| Mega Blueprint | Belirsiz | Kavramsal olarak TusCore'a yakın. Erişimi doğrulayamadım | Hayır |
| FlexSim, AnyLogic, Visual Components | Orta, arayüz tabanlı | Ek bir köprü gerekebilir, doğrulamadım | Hayır |

## Kurulum süresi hakkında

ROS 2 ve Gazebo kurulumu yaklaşık 3–4 saat sürdü. SimPy `pip` ile kuruluyor, süresini ölçmedim. Open-RMF kurulumunun süresini ölçmedim. Diğer araçları denemediğim için onların kurulum süresini yazmadım.

## Sonuç

Ücretsiz olduğu ve ROS 2 ile uyumlu olduğu için SimPy ve Gazebo'yu seçtim. Filo seviyesi için Open-RMF'i seçtim ve iki robotla denedim (ROS 2 Jazzy). Ticari araçların fiyatları herkese açık olmadığı için maliyet karşılaştırması yapamadım. Bunun için satıcılardan teklif gerekir. Gerekçe için `SECILEN_YOLUN_GEREKCESI.md` dosyasına bakın.