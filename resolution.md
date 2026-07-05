# Display-/Auflösungs-Konfiguration (Raspberry Pi)

Ziel: **1920x1080 @60 Hz** auf HDMI-A-1 — überall gesetzt und als Fallback
erzwungen, falls der Monitor nicht erkannt wird (kein/defektes EDID).

Hardware/Umgebung:

- Raspberry Pi 3 Model B Plus, Debian 13 (trixie), Raspberry Pi OS
- Compositor: **labwc** (Wayland), Output-Management via **kanshi**
- Monitor: Dell TLD1280 (unterstützt 1920x1080@60 nativ laut EDID)

## Gesetzte Stellen

| Ebene                                         | Datei                        | Wert                                                                                         |
| --------------------------------------------- | ---------------------------- | -------------------------------------------------------------------------------------------- |
| Kernel-Fallback (auch ohne erkannten Monitor) | `/boot/firmware/cmdline.txt` | `video=HDMI-A-1:1920x1080@60D`                                                               |
| Firmware/Legacy-HDMI                          | `/boot/firmware/config.txt`  | `hdmi_force_hotplug=1`, `hdmi_group=1`, `hdmi_mode=16` (1080p60 CEA); `hdmi_cvt` deaktiviert |
| Compositor bei Connect                        | `~/.config/kanshi/config`    | `output HDMI-A-1 enable mode 1920x1080@60.000 position 0,0 transform normal`                 |

Das `D`-Flag in der `cmdline.txt` erzwingt den HDMI-Connector aktiv, auch wenn
kein Monitor/EDID erkannt wird — das ist der eigentliche „Default falls nicht
erkannt"-Mechanismus unter dem KMS-Treiber (`vc4-kms-v3d`, `disable_fw_kms_setup=1`).

## Live anwenden (ohne Reboot)

```bash
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0
wlr-randr --output HDMI-A-1 --mode 1920x1080@60
```

## Aktuellen Zustand prüfen

```bash
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0
wlr-randr                                   # aktive Modi/Output
cat /sys/class/drm/card0-HDMI-A-1/status    # connected / disconnected
grep -o 'video=[^ ]*' /boot/firmware/cmdline.txt
```

## Auf eine andere Auflösung ändern

`WxH` überall gleich ersetzen (Beispiel 1024x600):

- `cmdline.txt` → `video=HDMI-A-1:1024x600M@60D` (`M` = CVT-Timings für Non-Standard-Modi)
- `config.txt` → `hdmi_group=2`, `hdmi_mode=87`, `hdmi_cvt=1024 600 60 6 0 0 0`
- `~/.config/kanshi/config` → `mode 1024x600@60.000`
- Live: `wlr-randr --output HDMI-A-1 --mode 1024x600@60`

Backups der Original-Configs liegen als `*.bak-<timestamp>` neben den jeweiligen Dateien.
