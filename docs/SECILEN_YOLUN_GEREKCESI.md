# Seçilen Yol ve Gerekçesi


## Karar

Her seviye için bir araç seçtim:

- **Akış (ayrık olay):** SimPy. Teklif aracımın içinde çalışıyor.
- **Fizik ve robot hareketi:** Gazebo, ROS 2 ile. İki robotu ROS 2 ile sürdüm ve videoya aldım.
- **Filo yönetimi:** Open-RMF'i seçtim ama denemedim.

NVIDIA Mega Blueprint'i yalnızca okudum.

## Neden bu araçlar

**SimPy.** Python'la yazılmış, MIT lisanslı ve GPU istemiyor. Teklifin kapasite hesabını bununla yapıyorum. Üç örnek senaryo bilgisayarımda 3–10 saniyede çalışıyor.

**Gazebo.** NVIDIA Isaac Sim en az RTX 4080 (16 GB VRAM) ve 32 GB RAM istiyor, RT çekirdeği olmayan ekran kartlarını da desteklemiyor. Bilgisayarımın ekran kartı (GTX 1650) bu şartı karşılamadığı için Isaac Sim'i deneyemedim. Gazebo ise bu bilgisayarda ROS 2 Lyrical ile sorunsuz çalıştı. Aracım Gazebo'nun açabileceği bir `.world` dosyası üretiyor. Bir ağır ve bir hafif robotu `rclpy` ile yazdığım bir betikle (`scripts/gazebo_fleet_demo.py`) `ros_gz_bridge` üzerinden sürdüm.

**Open-RMF.** Farklı marka robotları tek filo yöneticisinde birleştirmek için tasarlanmış ve Apache-2.0 lisanslı. Tusmec'in üreticiden bağımsız hedefine en yakın açık kaynak seçenek bu. Ama okuduğum README'de desteklenen ROS 2 sürümleri Humble, Jazzy, Kilted ve Rolling olarak sayılmış. Benim kurulumum Lyrical, yani bu bilgisayarda çalışıp çalışmayacağını bilmiyorum.

**Ticari araçlar.** FlexSim, AnyLogic ve Visual Components'ın ücretsiz sürümleri öğrenci ya da değerlendirme amaçlı. Ticari kullanım için lisans gerekiyor ve fiyatları sitelerinde yok. Bu yüzden ilk adım olarak seçmedim.

## Yapılanlar ve yapılmayanlar

Yapıldı: SimPy modeli, Gazebo sahnesi, iki robotun ROS 2 ile sürülmesi, ekran kaydı.

Yapılmadı: Open-RMF, Isaac Sim ve Mega Blueprint denemesi. Robotlar arasında çarpışma kaçınma da yok. Sürüş açık döngü, yani betik hızı belirli bir süre uyguluyor, robotun gerçek konumunu okumuyor.

TusCore'un gerçek API'sini bilmiyorum. Aracımın ürettiği topoloji TusCore'a bağlanabilecek bir veri veriyor ama gerçek bir TusCore bağlantısını test etmedim.
