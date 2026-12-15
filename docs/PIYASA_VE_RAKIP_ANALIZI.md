# Piyasa Notu: 3PL Depo Teklif Araçları

## Sorun

3PL firmaları yeni bir müşteri için depo yerleşimini, raf ve konveyör ihtiyacını, robot sayısını ve yatırım maliyetini çıkarmak zorunda. Görev tanımına göre bu iş elle yapılınca haftalar sürüyor. Bir müşteri talebini değiştirince hesap baştan yapılıyor.

## İncelediğim dört araç

Aşağıdaki bilgiyi her aracın kendi sayfasından ya da haber sayfasından okudum.

| Araç | Ne yapıyor | Sınırı | Fiyat |
| :--- | :--- | :--- | :--- |
| [GreyOrange GreyMatter Foundry](https://roboticsandautomationnews.com/2026/05/14/greyorange-launches-ai-warehouse-simulator-to-model-automation-performance-and-costs/101559/) | Yapay zeka ile depo simülasyonu. Verim, işgücü, 3D görünüm ve kurulum maliyeti tahmini veriyor. | Haberde hangi donanımı desteklediği yazmıyor. | Yayınlanmamış |
| [AutoStore Grid Designer](https://www.autostoresystem.com/insights/discover-grid-designer-advanced-3d-warehouse-design-simulation) | Alan ve sipariş verisinden küp depolama düzeni, 3D görünüm ve canlı simülasyon üretiyor. | Yalnızca AutoStore sistemi için. | Tasarım ücretsiz |
| [Addverb Layout Generator](https://addverb.com/warehouse-layout-generator/) | Bina ve palet ölçüsünden 2D yerleşim ve tahmini verim veriyor. | Addverb'in kendi sistemleri için. Sonuç e-postayla 24 saatte geliyor ve ön tahmin. | Ücretsiz |
| [Fraunhofer IML WarehouseDesigner](https://www.iml.fraunhofer.de/en/projects/2025/warehouse-design-software.html) | El çizimi veya fotoğraftan 2D yerleşim varyantı ve CAD çıktısı üretiyor. | Geliştirme aşamasında, erişim için iletişime geçmek gerekiyor. | Belirtilmemiş |

## Bizim aracın yeri

İncelediğim sayfalarda dört aracın dördü de yerleşim ve verim tahmini gösteriyor. Hiçbirinin sayfasında kalem kalem fiyatlı bir teklif (BOM, CAPEX, OPEX, PDF) ya da müşterinin kendi fiyat listesini yüklemesi anlatılmıyor. AutoStore ve Addverb araçları kendi ürünleriyle sınırlı.

Benim yaptığım araç selektif raf, konveyör, hafif ve ağır AMR ile reach truck'ı üreticiden bağımsız fiyatlıyor. Sonucu SimPy ile kontrol ediyor ve PDF teklif ile Gazebo sahnesi çıkarıyor.

## Sınırlarım

Bu sonuç yalnızca yukarıdaki dört sayfaya dayanıyor. Bu araçları kendim denemedim ve Türkiye'deki yerel araçlara bakmadım. Pazarın tamamını taradığımı söyleyemem.