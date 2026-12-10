# Pantalla Nextion «EA Station» · 480×320

Diseño propio para pantallas Nextion de **480×320** (pensado para la **NX4832K035**; vale para cualquier 480×320 cambiando el *Device*). Lo maneja el panel de EA Station (y EA Station Multi) con la plantilla **«EA Station 480×320»** (Pantalla Nextion → botón de plantilla → Guardar).

**Proyecto listo:** `EA_Station_480x320.HMI` (montado para NX4832K035). Ábrelo en **Nextion Editor** (Windows, gratuito), elige tu modelo en *Device* si es otro de 480×320, pulsa *Compile* y *File → TFT file output*. Las secciones de abajo explican cómo está hecho, por si quieres montarlo desde cero o adaptarlo.

![voz](ejemplos/voz.png) ![reposo](ejemplos/reposo.png)

## 1. Proyecto

- *File → New*, modelo de tu pantalla (p. ej. **NX4832K035**), orientación **horizontal 90°**, codificación **iso-8859-1** (para ñ, tildes y °).
- Crea **5 páginas** y deja sus nombres: `page0` (reposo), `page1` (voz), `page2` (vacía, no se usa), `page3` (emergencia), `page4` (SDS).

## 2. Imágenes (el orden importa)

En *Picture* → **+**, selecciona **todas** las imágenes de `imagenes/` a la vez: tienen que quedar con el número de su nombre.

| Nº | Imagen |
|---|---|
| 0 | globo (país desconocido) |
| 1-84 | banderas (`001_es` = España…) — el panel envía `p_flag.pic=N` |
| 85 | fondo reposo → `page0.pic` |
| 86 | fondo voz → `page1.pic` |
| 87 | fondo emergencia → `page3.pic` |
| 88 | fondo SDS → `page4.pic` |

En cada página: *sta* = **image**, *pic* = su fondo.

## 3. Fuentes

*Tools → Font Generator*, codificación **iso-8859-1**, añádelas en este orden:

| Nº | Altura | Tipo |
|---|---|---|
| 0 | 16 | normal |
| 1 | 24 | negrita |
| 2 | 32 | negrita |
| 3 | 56 | negrita (solo reloj) |

## 4. Objetos de texto

Para **todos** los textos: *sta* = **crop image**, *picc* = el fondo de su página, *ycen* = 1, *isbr* = False, *txt_maxl* = 60. Columna *xcen*: 0 izquierda · 2 derecha. El texto de ejemplo es solo para probar en el simulador.

### page0 · reposo (picc = 85)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_hora` | 20 | 56 | 300 | 56 | 3 | 65535 | 0 | 12:34 |
| `t_fecha` | 20 | 120 | 440 | 22 | 0 | 40508 | 0 | Martes, 9 de diciembre |
| `t_ip` | 280 | 10 | 192 | 18 | 0 | 32155 | 2 | IP 192.168.0.107 |
| `t_mcc` | 20 | 186 | 210 | 30 | 0 | 12054 | 0 | DMR+YSF · CC1 |
| `t_temp` | 254 | 186 | 100 | 30 | 1 | 64936 | 0 | 45°C |
| `t_volt` | 356 | 190 | 108 | 24 | 0 | 40508 | 2 | 1.25V |
| `t_hist1` | 20 | 256 | 440 | 22 | 0 | 48797 | 0 | 12:33 DMR EA5OY TG214 12s |
| `t_hist2` | 20 | 282 | 440 | 22 | 0 | 27765 | 0 | 12:31 YSF EA6WQ EUROPELINK 4s |

### page1 · voz (picc = 86)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_hora` | 300 | 8 | 172 | 20 | 0 | 40508 | 2 | 12:34:56  15 s  45°C |
| `t_freq` | 12 | 40 | 300 | 18 | 0 | 32155 | 0 | DL 438.0000  UL 430.4000 MHz |
| `t_main` | 20 | 84 | 440 | 36 | 2 | 65535 | 0 | EA7BW  Juan Carlos |
| `t_ip` | 318 | 40 | 150 | 18 | 0 | 23605 | 2 | IP 192.168.0.107 |
| `t_pais` | 58 | 124 | 150 | 20 | 0 | 11967 | 0 | España |
| `t_provincia` | 210 | 124 | 250 | 20 | 0 | 48797 | 0 | Andalucía · Córdoba |
| `t_tg` | 24 | 172 | 200 | 30 | 1 | 64936 | 0 | TG: 214 |
| `t_tipo` | 254 | 162 | 212 | 20 | 0 | 12054 | 0 | Grupo · RF |
| `t_mcc_p1` | 254 | 184 | 212 | 18 | 0 | 32155 | 0 | MCC:214 MNC:1 |
| `t_log1` | 20 | 230 | 440 | 17 | 0 | 40508 | 0 | 12:33 EA5OY TG214 12s |
| `t_log2` | 20 | 247 | 440 | 17 | 0 | 27765 | 0 | 12:31 EA6WQ TG91 4s |
| `t_log3` | 20 | 264 | 440 | 17 | 0 | 27765 | 0 | 12:30 EA7JKU TG214 30s |
| `t_log4` | 20 | 281 | 440 | 17 | 0 | 27765 | 0 | 12:28 LU2XCV TG214 8s |
| `t_log5` | 20 | 298 | 440 | 17 | 0 | 27765 | 0 | 12:27 EA3ITI TG9 3s |
| `p_flag` (**Picture**) | 20 | 122 | 30 | 20 | — | — | — | pic = 0 |

### page3 · emergencia (picc = 87)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_emerg_hora` | 250 | 10 | 222 | 20 | 0 | 64920 | 2 | 09/12 12:34:56 |
| `t_emerg_call` | 22 | 70 | 436 | 36 | 2 | 65535 | 0 | EA7BW Juan Carlos |
| `t_emerg_issi` | 56 | 116 | 300 | 22 | 0 | 64920 | 0 | ISSI: 2147001 |
| `t_emerg_tg` | 22 | 180 | 206 | 32 | 1 | 64936 | 0 | TG: 91 |
| `t_emerg_gps` | 256 | 184 | 206 | 22 | 0 | 65535 | 0 | GPS: -- |
| `t_ecalle` | 22 | 256 | 436 | 22 | 0 | 65535 | 0 | C/ Ejemplo 1 |
| `t_epob` | 22 | 284 | 436 | 22 | 0 | 64920 | 0 | Andalucía · Córdoba |
| `p_flag` (**Picture**) | 22 | 117 | 30 | 20 | — | — | — | pic = 0 |

### page4 · sds (picc = 88)

| objeto | x | y | w | h | font | pco | xcen | ejemplo |
|---|---|---|---|---|---|---|---|---|
| `t_hora` | 250 | 10 | 222 | 20 | 0 | 40508 | 2 | 09/12 12:34 |
| `t_sfreq` | 12 | 40 | 456 | 18 | 0 | 32155 | 0 | DL 438.0000  UL 430.4000 MHz |
| `t_sds` | 56 | 90 | 404 | 30 | 1 | 65535 | 0 | EA7BW Juan Carlos |
| `t_smg` | 20 | 162 | 440 | 26 | 0 | 61215 | 0 | Hola, ¿me copias por el 214? |
| `t_smg2` | 20 | 191 | 440 | 26 | 0 | 61215 | 0 | Estoy en el coche, llego en |
| `t_smg3` | 20 | 220 | 440 | 26 | 0 | 61215 | 0 | diez minutos. |
| `t_smg4` | 20 | 249 | 440 | 26 | 0 | 61215 | 0 |  |
| `t_smg5` | 20 | 278 | 440 | 26 | 0 | 61215 | 0 |  |
| `p_flag` (**Picture**) | 20 | 94 | 30 | 20 | — | — | — | pic = 0 |

## 5. Compilar y cargar

*Compile* → *File → TFT file output* → copia el `.tft` a una microSD (FAT32, solo ese fichero), métela en la pantalla y dale corriente; al terminar quita la tarjeta.

En el panel: **Pantalla Nextion** → activa, puerto `/dev/serial0` (o `/dev/ttyUSB0` con adaptador), 9600 baudios → **Plantilla EA Station 480×320** → **Guardar** → **Probar**.

Las banderas salen de la fuente Noto Color Emoji (licencia OFL). Diseño: EA7BW · EA Station.