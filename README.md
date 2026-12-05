# Klavye Işığı Plus

**[English below](#english)**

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

## Gizlilik

Uygulama hiçbir şeyi internete göndermez; ağ bağlantısı kullanmaz.

Tuşa tepki veren efektler (**Tuştan yayılan halka**, **Tuş parıltısı**) ve **Kalibrasyon** yalnızca bir tuşun o anda basılı olup olmadığını sorar (`GetAsyncKeyState`), böylece ışığı o tuşun konumunda yakabilir. Basılan tuşlar **kaydedilmez, saklanmaz, hiçbir yere gönderilmez**; klavye kancası (hook) kurulmaz ve başka programlara müdahale edilmez. Bu efektler seçili değilken tuş takibi hiç çalışmaz. Kaynak kod açıktır, `KeyWatcher` sınıfından kontrol edebilirsiniz.

Bazı antivirüs programları bu tuş sorgulama yöntemi ve PyInstaller paketlemesi yüzünden exe'yi yanlışlıkla işaretleyebilir. Kuşkunuz varsa kaynak koddan çalıştırın.

## Sorun giderme

- Klavye bulunamazsa üreticinin klavye aydınlatma yazılımını kapatın ve programı **Yönetici olarak** çalıştırmayı deneyin.
- Hâlâ olmuyorsa `--list` çıktısını sorun bildirirken ekleyin.
- Ayarlar `%APPDATA%\KlavyeIsigiPlus\settings.json` dosyasında tutulur.

## Lisans

MIT — ayrıntılar için [LICENSE](LICENSE).

---

## English

An independent, open-source lighting app for the per-zone RGB keyboards of some MSI laptops, with 18 effects. The interface is in Turkish for now.

- Single file, Python standard library only (tkinter + ctypes); nothing extra to install.
- Talks to the keyboard directly over HID; the manufacturer's software is not needed.
- Effects include flowing wave, aurora, meteor, twinkling stars, fire, heartbeat, police siren, ripples from the key you press, and a CPU load bar.

> This project is not affiliated with, endorsed or supported by Micro-Star International (MSI). "MSI" is used only to identify compatible hardware and is a trademark of its owner. **Use at your own risk.**

### Compatible hardware

Windows keyboards with VID `1462` and PID `1603` (24 zones) or `1601` (4 zones). Check with `--list` if unsure.

### Download (no Python needed)

Get **KlavyeIsigiPlus.exe** from the [Releases](https://github.com/gokalpc/klavye-isigi-plus/releases/latest) page and double-click it. The exe is unsigned, so Windows may warn you: choose **More info → Run anyway**. The SHA-256 checksum is in the release notes.

### Run from source

Install [Python 3](https://www.python.org/downloads/) and double-click `Baslat.bat`, or:

```
python klavye_isigi_plus.py            # GUI
python klavye_isigi_plus.py --apply    # apply last saved settings (e.g. at startup)
python klavye_isigi_plus.py --off      # turn the lights off
python klavye_isigi_plus.py --list     # list HID devices (diagnostics)
python klavye_isigi_plus.py --sim      # try the GUI without hardware
```

`Derle.bat` builds the single-file exe with PyInstaller.

### Effect types

- **[HW] hardware:** sent once; the keyboard plays the animation itself. Keeps running after the app closes and uses no CPU.
- **[PC] software:** colours are streamed from the PC (key reactions, CPU bar). The app must stay open.

**Klavyeye kalıcı kaydet** (save to keyboard) stores the selected hardware effect in the keyboard's memory; **Kayıtlıya dön** (revert) discards unsaved changes. **Kalibrasyon** (calibration) lights each zone in turn and asks you to press a key above it, so key-reactive effects light up in the right place.

### Privacy

The app sends nothing over the internet and makes no network connections. The key-reactive effects and calibration only ask whether a key is currently held down (`GetAsyncKeyState`) so they can light up that position. Keystrokes are **never logged, stored or transmitted**; no keyboard hook is installed and no other process is touched. Key polling runs only while one of those effects is active. See the `KeyWatcher` class in the source.

Some antivirus products may flag the exe by mistake because of this polling method and PyInstaller packaging. If in doubt, run from source.

### Troubleshooting

- If the keyboard is not found, close the manufacturer's lighting software and try **Run as administrator**.
- When reporting an issue, include the output of `--list`.
- Settings live in `%APPDATA%\KlavyeIsigiPlus\settings.json`.

### License

MIT — see [LICENSE](LICENSE).
