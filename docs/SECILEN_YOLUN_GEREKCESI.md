# Seçilen Yol ve Gerekçesi


## Karar

Her seviye için bir araç seçtim:

- **Akış (ayrık olay):** SimPy. Teklif aracımın içinde çalışıyor.
- **Fizik ve robot hareketi:** Gazebo, ROS 2 ile. Robotları konumlarını okuyarak (kapalı döngü) sürdüm ve videoya aldım.
- **Filo yönetimi:** Open-RMF. Ayrı kurduğum Ubuntu 24.04 ve ROS 2 Jazzy ortamında iki robotla denedim.

NVIDIA Mega Blueprint'i yalnızca okudum.

## Neden bu araçlar

**SimPy.** Python'la yazılmış, MIT lisanslı ve GPU istemiyor. Teklifin kapasite hesabını bununla yapıyorum. Üç örnek senaryo bilgisayarımda 3–10 saniyede çalışıyor.

**Gazebo.** NVIDIA Isaac Sim en az RTX 4080 (16 GB VRAM) ve 32 GB RAM istiyor, RT çekirdeği olmayan ekran kartlarını da desteklemiyor. Bilgisayarımın ekran kartı (GTX 1650) bu şartı karşılamadığı için Isaac Sim'i deneyemedim. Gazebo ise bu bilgisayarda sorunsuz çalıştı. Aracım Gazebo'nun açabileceği bir `.world` dosyası üretiyor. Robotları `rclpy` ile yazdığım kapalı döngü denetleyici (`scripts/gazebo_closed_loop_demo.py`) ve Open-RMF köprüsü (`scripts/rmf/rmf_gz_bridge.py`) ile `ros_gz_bridge` üzerinden sürdüm.

**Open-RMF.** Farklı marka robotları tek filo yöneticisinde birleştirmek için tasarlanmış ve Apache-2.0 lisanslı. Tusmec'in üreticiden bağımsız hedefine en yakın açık kaynak seçenek bu. Ama okuduğum README'de desteklenen ROS 2 sürümleri Humble, Jazzy, Kilted ve Rolling olarak sayılmış. İlk kurulumum Lyrical olduğu için Open-RMF'i ayrı bir Ubuntu 24.04'e Jazzy kurarak denedim.

**Ticari araçlar.** FlexSim, AnyLogic ve Visual Components'ın ücretsiz sürümleri öğrenci ya da değerlendirme amaçlı. Ticari kullanım için lisans gerekiyor ve fiyatları sitelerinde yok. Bu yüzden ilk adım olarak seçmedim.

## Yapılanlar ve yapılmayanlar

Yapıldı: SimPy modeli, Gazebo sahnesi, robotların konumlarını okuyarak sürülmesi (kapalı döngü), Open-RMF ile iki robotun filo yönetimi (trafik yönetimi dahil), ekran kaydı.

Yapılmadı: Isaac Sim ve Mega Blueprint denemesi. Robotlarda sensör (lidar) yok; robotlar önceden kontrol edilmiş yolu izliyor ve duvar ya da engel algılamıyor. Open-RMF ile yalnızca 2 robot sürüldü, pil simüle edilmedi.

TusCore'un gerçek API'sini bilmiyorum. Aracımın ürettiği topoloji TusCore'a bağlanabilecek bir veri veriyor ama gerçek bir TusCore bağlantısını test etmedim.