# Klavye Işığı Plus

Bazı MSI dizüstü bilgisayarlardaki bölgesel RGB klavye aydınlatması için bağımsız, açık kaynaklı bir efekt uygulaması.

- Tek dosya, yalnızca Python standart kütüphanesi (tkinter + ctypes); kurulacak ek paket yok.
- Klavyeyle doğrudan HID üzerinden konuşur; üreticinin yazılımına ihtiyaç duymaz.
- 18 efekt: akan dalga, aurora, meteor, yıldızlar, ateş, kalp atışı, siren, tuşa basınca yayılan halka, CPU yük çubuğu ve daha fazlası.

> Bu proje Micro-Star International (MSI) ile bağlantılı değildir; MSI tarafından onaylanmamış veya desteklenmemektedir. "MSI" adı yalnızca uyumlu donanımı belirtmek için kullanılır ve sahibinin ticari markasıdır. **Kullanım riski size aittir.**

## Uyumlu donanım

Windows'ta, aşağıdaki HID kimliklerinden birine sahip klavyeler:

| VID  | PID  | Bölge sayısı |
|------|------|--------------|
| 1462 | 1603 | 24           |
| 1462 | 1601 | 4            |

Emin değilseniz `--list` komutuyla kontrol edin (aşağıda).

## İndir (Python gerekmez)

[Sürümler](https://github.com/gokalpc/klavye-isigi-plus/releases/latest) sayfasından **KlavyeIsigiPlus.exe** dosyasını indirip çift tıklayın. Exe imzasız olduğu için Windows uyarı gösterebilir: **Ek bilgi → Yine de çalıştır**. SHA-256 özeti sürüm notlarındadır.

## Kaynak koddan çalıştırma

1. [Python 3](https://www.python.org/downloads/) kurun (kurulumda "Add Python to PATH" seçili olsun).
2. Bu klasördeki **`Baslat.bat`** dosyasına çift tıklayın.

Komut satırından:

```
python klavye_isigi_plus.py            # arayüz
python klavye_isigi_plus.py --apply    # son kaydedilen ayarı uygula (ör. başlangıçta)
python klavye_isigi_plus.py --off      # ışıkları kapat
python klavye_isigi_plus.py --list     # HID cihazlarını listele (tanı)
python klavye_isigi_plus.py --sim      # donanım olmadan arayüzü dene
```

### Tek dosya .exe üretmek

`Derle.bat` dosyasını çalıştırın; PyInstaller kurulur ve `dist\KlavyeIsigiPlus.exe` oluşur.

## Efekt türleri

- **[HW] donanım:** Komut klavyeye bir kez gönderilir, animasyonu klavyenin kendisi oynatır. Uygulama kapansa da sürer, CPU kullanmaz.
- **[PC] yazılım:** Renkler bilgisayardan sürekli gönderilir (tuşa tepki, CPU çubuğu gibi). Uygulama açık kalmalıdır.

**Klavyeye kalıcı kaydet** düğmesi seçili donanım efektini klavyenin belleğine yazar; **Kayıtlıya dön** kaydedilmemiş değişiklikleri geri alır.

## Kalibrasyon

Tuşa tepki veren efektlerin doğru yerde parlaması için **Kalibrasyon** düğmesine basın: her bölge sırayla yanar, siz de o bölgenin üstündeki bir tuşa basarsınız. Sonuç kaydedilir.

## Sorun giderme

- Klavye bulunamazsa üreticinin klavye aydınlatma yazılımını kapatın ve programı **Yönetici olarak** çalıştırmayı deneyin.
- Hâlâ olmuyorsa `--list` çıktısını sorun bildirirken ekleyin.
- Ayarlar `%APPDATA%\KlavyeIsigiPlus\settings.json` dosyasında tutulur.

## Lisans

MIT — ayrıntılar için [LICENSE](LICENSE).
