# Pantalla Nextion «EA Station» · 3,2" (400×240)

Diseño propio para pantallas Nextion de **3,2"** (**400×240**: NX4024T032 Basic, NX4024K032 Enhanced y TJC equivalentes). Lo maneja el panel de EA Station (y EA Station Multi) con la plantilla **«EA Station 3,2" (400×240)»** (Pantalla Nextion → botón de plantilla → Guardar). Hay versión de 3,5" en `../ea-station-480x320`.

**Proyecto listo:** `EA_Station_400x240.HMI` (montado para NX4024T032). Ábrelo en **Nextion Editor** (Windows, gratuito), elige tu modelo en *Device* si es otro de 400×240 (p. ej. NX4024K032), pulsa *Compile* y *File → TFT file output*. Las secciones de abajo explican cómo está hecho; en el proyecto el reloj usa la fuente 4 (48 negrita).

![voz](ejemplos/voz.png) ![reposo](ejemplos/reposo.png)

## 1. Proyecto

- *File → New*, tu modelo (mira la pegatina de atrás: **NX4024T032** o **NX4024K032**), orientación **horizontal 90°**, codificación **iso-8859-1**.
- **5 páginas** con sus nombres: `page0` reposo, `page1` voz, `page2` vacía, `page3` emergencia, `page4` SDS.

## 2. Imágenes (el orden importa)

En *Picture* → **+**, selecciona **todas** las de `imagenes/` a la vez: cada una tiene que quedar con el número de su nombre.

| Nº | Imagen |
|---|---|
| 0 | globo (país desconocido) |
| 1-84 | banderas 24×16 (`001_es` = España…) — el panel envía `p_flag.pic=N` |
| 85 | fondo reposo → `page0.pic` |
| 86 | fondo voz → `page1.pic` |
| 87 | fondo emergencia → `page3.pic` |
| 88 | fondo SDS → `page4.pic` |

En cada página: *sta* = **image**, *pic* = su fondo.

## 3. Fuentes

*Tools → Font Generator*, codificación **iso-8859-1**, en este orden:

| Nº | Altura | Tipo |
|---|---|---|
| 0 | 16 | normal |
| 1 | 24 | negrita |
| 2 | 48 | negrita (solo reloj) |

## 4. Objetos

Todos los textos: *sta* = **crop image**, *picc* = el fondo de su página, *ycen* = 1, *isbr* = False, *txt_maxl* = 60. *xcen*: 0 izquierda · 2 derecha.

### page0 · reposo (picc = 85)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_hora` | 14 | 38 | 240 | 48 | 2 | 65535 | 0 | 12:34 |
| `t_fecha` | 14 | 90 | 372 | 16 | 0 | 40508 | 0 | Martes, 9 de diciembre |
| `t_ip` | 232 | 6 | 162 | 16 | 0 | 32155 | 2 | IP 192.168.0.107 |
| `t_mcc` | 16 | 138 | 176 | 20 | 0 | 12054 | 0 | DMR+YSF · CC1 |
| `t_temp` | 212 | 134 | 90 | 24 | 1 | 64936 | 0 | 45°C |
| `t_volt` | 300 | 138 | 86 | 16 | 0 | 40508 | 2 | 1.25V |
| `t_hist1` | 16 | 190 | 370 | 18 | 0 | 48797 | 0 | 12:33 DMR EA5OY TG214 12s |
| `t_hist2` | 16 | 212 | 370 | 18 | 0 | 27765 | 0 | 12:31 YSF EA6WQ EUROPELINK 4s |

### page1 · voz (picc = 86)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_hora` | 220 | 5 | 174 | 16 | 0 | 40508 | 2 | 12:34:56  15 s  45°C |
| `t_freq` | 8 | 30 | 250 | 16 | 0 | 32155 | 0 | DL 438.0000  UL 430.4000 |
| `t_ip` | 258 | 30 | 136 | 16 | 0 | 23605 | 2 | IP 192.168.0.107 |
| `t_main` | 14 | 64 | 372 | 24 | 1 | 65535 | 0 | EA7BW  Juan Carlos |
| `t_pais` | 44 | 93 | 120 | 16 | 0 | 11967 | 0 | España |
| `t_provincia` | 166 | 93 | 220 | 16 | 0 | 48797 | 0 | Andalucía · Córdoba |
| `t_tg` | 16 | 134 | 176 | 24 | 1 | 64936 | 0 | TG: 214 |
| `t_tipo` | 212 | 125 | 176 | 16 | 0 | 12054 | 0 | Grupo · RF |
| `t_mcc_p1` | 212 | 142 | 176 | 16 | 0 | 32155 | 0 | MCC:214 MNC:1 |
| `t_log1` | 16 | 180 | 370 | 17 | 0 | 40508 | 0 | 12:33 EA5OY TG214 12s |
| `t_log2` | 16 | 198 | 370 | 17 | 0 | 27765 | 0 | 12:31 EA6WQ TG91 4s |
| `t_log3` | 16 | 216 | 370 | 17 | 0 | 27765 | 0 | 12:30 EA7JKU TG214 30s |
| `p_flag` (**Picture**) | 14 | 93 | 24 | 16 | — | — | — | pic = 0 |

### page3 · emergencia (picc = 87)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_emerg_hora` | 210 | 6 | 184 | 16 | 0 | 64920 | 2 | 09/12 12:34:56 |
| `t_emerg_call` | 14 | 50 | 372 | 24 | 1 | 65535 | 0 | EA7BW Juan Carlos |
| `t_emerg_issi` | 44 | 82 | 250 | 16 | 0 | 64920 | 0 | ISSI: 2147001 |
| `t_emerg_tg` | 16 | 130 | 176 | 24 | 1 | 64936 | 0 | TG: 91 |
| `t_emerg_gps` | 212 | 132 | 176 | 16 | 0 | 65535 | 0 | GPS: -- |
| `t_ecalle` | 16 | 186 | 370 | 16 | 0 | 65535 | 0 | C/ Ejemplo 1 |
| `t_epob` | 16 | 208 | 370 | 16 | 0 | 64920 | 0 | Andalucía · Córdoba |
| `p_flag` (**Picture**) | 14 | 82 | 24 | 16 | — | — | — | pic = 0 |

### page4 · sds (picc = 88)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_hora` | 220 | 6 | 174 | 16 | 0 | 40508 | 2 | 09/12 12:34 |
| `t_sfreq` | 8 | 30 | 384 | 16 | 0 | 32155 | 0 | DL 438.0000  UL 430.4000 MHz |
| `t_sds` | 44 | 64 | 342 | 24 | 1 | 65535 | 0 | EA7BW Juan Carlos |
| `t_smg` | 14 | 116 | 372 | 20 | 0 | 61215 | 0 | Hola, ¿me copias por el 214? |
| `t_smg2` | 14 | 139 | 372 | 20 | 0 | 61215 | 0 | Estoy en el coche, llego en |
| `t_smg3` | 14 | 162 | 372 | 20 | 0 | 61215 | 0 | diez minutos. |
| `t_smg4` | 14 | 185 | 372 | 20 | 0 | 61215 | 0 |  |
| `t_smg5` | 14 | 208 | 372 | 20 | 0 | 61215 | 0 |  |
| `p_flag` (**Picture**) | 14 | 68 | 24 | 16 | — | — | — | pic = 0 |

## 5. Compilar y cargar

*Compile* → *File → TFT file output* → copia el `.tft` a una microSD (FAT32, solo ese fichero), métela en la pantalla y dale corriente; al terminar quita la tarjeta.

En el panel: **Pantalla Nextion** → activa, puerto `/dev/serial0` (o `/dev/ttyUSB0` con adaptador), 9600 baudios → **Plantilla EA Station 3,2"** → **Guardar** → **Probar**.

Banderas: fuente Noto Color Emoji (licencia OFL). Diseño: EA7BW · EA Station.