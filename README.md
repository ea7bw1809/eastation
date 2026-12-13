# EA Station · estación base TETRA para Raspberry Pi

Distribución propia para Raspberry Pi (3B+/4/5) con un HAT SDR (SXceiver o µCell BB con SX1255, LimeSDR…) que funciona como estación base TETRA conectada a un core Brew. El panel, el daemon de control y la generación de la configuración son de EA Station. Como motor radio usa `bluestation-bs` de **Bost FlowStation** (EA4HBL, fork de FlowStation de YO6RZV sobre tetra-bluestation, licencia Apache 2.0).

```
 navegador ── panel web ──REST/SSE── eastation.py ──journald◄── bluestation-bs ── SDR
                                         └── genera /etc/eastation/bluestation.toml ─┘
```

## Panel
Menú lateral en tres bloques: **Supervisión** (Inicio, Terminales, Actividad, RF en directo), **Configuración** (Red y perfiles, Radio, Celda, Temporizadores, Pantalla Nextion) y **Sistema**. En el móvil, el menú se abre con el botón ☰. Cada sección tiene su enlace propio (`#rf`, `#red`…).

## Secciones
- **Panel**: indicativo en el aire, 4 timeslots, KPIs, actividad, eventos y terminales.
- **Terminales**: todos los terminales vistos (se guardan y sobreviven a los reinicios), conectados o todos, con bandera, nombre, ubicación, señal, primera y última vez y número de registros. Al pulsar uno: su señal media, mejor y peor, pases y una gráfica de la señal de 24 h, 7 o 30 días (una medida por minuto como mucho, 30 días guardados). Se puede olvidar un terminal.
- **Registro**: altas y bajas, SDS, avisos, emergencias y sistema (la voz está en Last Heard), más el log crudo del motor.
- **Inicio**: en el aire, timeslots, actividad, últimos escuchados (del Last Heard) y terminales activos.
- **Radio**:
  - Señal TX en directo: espectro, cascada, constelación, EVM, PAPR, fuga de portadora, BW ocupada, offset DC, desequilibrio IQ, temperatura y ganancias reales del SDR.
  - Frecuencia DL y dúplex: calcula la UL, el main carrier y si el dúplex es estándar o personalizado.
  - Offset de canal.
  - Hardware RF: activar o desactivar la radio, dispositivo SoapySDR, PPM, sample rate, antenas y etapas de ganancia.
- **Temporizadores**:
  - Llamadas: hangtime, duración máxima de llamada, silencio en subida, registro periódico T351, liberar el grupo si vuelve a hablar el mismo.
  - Brew: espera para reconectar e histéresis del enlace.
  - Cada valor se valida con su rango.
- **Ajustes**:
  - Celda: colour code, location area, zona horaria, rangos SSI locales, servicios.
  - Servicios anunciados en SYSINFO.
  - Lista blanca de ISSI.
  - Mensaje en la pantalla del terminal.
  - Reselección de celda.
  - TOML extra para cualquier sección que el panel no tenga.
  - Botón para ver el config generado.
- **Red**: perfiles de conexión a varios servidores Brew (servidor, puerto, TLS, MCC/MNC, ISSI y clave, TGs). Se cambia de servidor con un botón. Cada perfil puede sobrescribir los temporizadores que quieras; los que deja vacíos usan los comunes.
- **Pantalla**: pantalla Nextion por puerto serie (GPIO `/dev/serial0` o USB). Trae la plantilla para el diseño de EA8DLF (reposo, voz con historial y pantalla tras el PTT, SDS en varias líneas, emergencia). Los comandos de cada momento son editables con variables (`{callsign}`, `{gssi}`, `{pais}`, `{log1}`…), así sirve para cualquier `.tft`.
- **Sistema**: recursos de la Pi, arrancar/parar/reiniciar la BTS, reiniciar la Pi, cambiar la clave del panel y la base de datos DMR ID.

### Last Heard
Lista de cada vez que alguien habla por la BTS (RF o red), como la de BrandMeister: hora, bandera, indicativo, nombre, ubicación, TG, duración, origen y timeslot. Arriba aparece en rojo quien está en el aire.
- Modo **Una por indicativo**: el último pase de cada uno y cuántas veces ha hablado.
- Filtros por TG, por RF/red y búsqueda por indicativo, nombre o ciudad.
- Se guarda en `/var/lib/eastation/lastheard.sqlite` y sobrevive a los reinicios; por defecto 90 días (configurable) y se puede borrar.

### Estadísticas
Resumen de Hoy, 7 días, 30 días o Todo, calculado del Last Heard: pases, tiempo hablado, media y pase más largo, indicativos y países distintos, reparto RF/red, pases por hora del día y por día, quién habla más, talkgroups más usados y países.

### Alimentación y temperatura
Cada 5 s se lee `get_throttled` del firmware y la temperatura de la CPU.
- **Tensión baja** (la detecta la Pi por debajo de ~4,63 V): aviso rojo en la cabecera del panel y en la actividad, cuántas veces ha pasado y cuándo. Típico al emitir con el SXceiver si la fuente o el cable se quedan cortos.
- **Temperatura**: aviso a 70 °C y crítica a 80 °C (configurables, con 3 °C de margen al bajar) y gráfica de la última hora.
- También muestra si la CPU se ha frenado o limitado desde el arranque y la tensión del núcleo.

### Copia de seguridad
En **Sistema → Copia de seguridad**:
- **Exportar configuración** descarga un `.json` con toda la configuración, `users.csv` y `patterns.json`. Incluye las claves de los servidores Brew: no lo subas a ningún sitio público.
- **Importar** muestra de qué estación es la copia (indicativo, versión, fecha, frecuencia, perfiles) y deja elegir qué apartados traer: estación, red y perfiles, radio, celda y temporizadores, Nextion, otros ajustes, contraseña del panel, usuarios y patrones. Para otra Raspberry con otro SXceiver, desmarca **Radio** (PPM y ganancias cambian).
- Antes de importar valida los valores y guarda `eastation.json.antes-de-importar` y `.bak` de los ficheros sustituidos.

### Tarjeta SD y watchdog
En **Sistema** (y automático con el instalador):
- **Limitar los logs**: journald a 50 MB y 2 semanas, escribiendo a la SD cada 15 min (`/etc/systemd/journald.conf.d/eastation.conf`).
- **log2ram** ([azlux/log2ram](https://github.com/azlux/log2ram), versión fijada): `/var/log` en RAM y copia a la SD una vez al día. Se activa al reiniciar.
- Muestra cuánto se ha escrito en la SD desde el arranque y una estimación por día.
- **Watchdog**: el watchdog hardware del chip reinicia la Pi si el sistema se cuelga 15 s (`/etc/systemd/system.conf.d/eastation-watchdog.conf`).
- EA Station también escribe menos: la lista de DMR ID se descarga a `/tmp` y solo se reescribe si ha cambiado; el Last Heard usa SQLite en modo WAL.
- Desde la terminal: `sudo python3 /opt/eastation/daemon/eastation.py --setup-sistema` (añade `--sin-log2ram` para omitirlo).

### Enviar SDS, permitir y bloquear terminales
- **Registro → Enviar SDS**: texto (hasta 200 caracteres) a un terminal (ISSI) o a un TG, enviado por la BTS desde el ISSI 9999 a través del WebSocket del motor. También desde la ficha de un terminal.
- En la ficha de cada terminal (**Terminales**):
  - **Expulsar ahora** (kick): lo saca de la celda; puede volver a registrarse.
  - **Permitir / Quitar de permitidos**: lista blanca del motor, aplicada en caliente (sin reiniciar la BTS). Con un solo permitido la red pasa a ser solo para permitidos; vacía, la red está abierta.
  - **Bloquear / Desbloquear**: lista de bloqueados de EA Station; si un bloqueado se registra se le expulsa al momento y queda un aviso en el registro. Funciona también con la red abierta.

### Wi-Fi
Pestaña **Wi-Fi** (con NetworkManager, el de Raspberry Pi OS): conexión actual y señal, IP de Wi-Fi y cable, **buscar redes**, **conectar** (también a redes ocultas), redes guardadas y **olvidar**. Si la conexión a la red nueva falla, vuelve sola a la anterior. Si la Wi-Fi está apagada, la activa con el país ES.

### Órdenes por SDS desde el walkie
En **Servicios → Órdenes por SDS** (apagado de inicio): un walkie autorizado manda un SDS de texto al ISSI 9999 y la BTS contesta con otro SDS.
- `PERFILES` → lista numerada de perfiles con el activo marcado.
- `PERFIL 2` o `PERFIL nombre` → cambia de perfil; contesta «Cambiando a…» y, cuando el Brew y el walkie vuelven, «Conectado a…».
- `ESTADO` → versión, perfil, Brew, temperatura, IP y terminales conectados. `AYUDA` → lista de órdenes. También en inglés (PROFILES, PROFILE, STATUS, HELP).
- Las órdenes de ISSI no autorizados se ignoran y quedan como aviso en el registro.

### Idiomas
El panel está en **español, inglés, portugués y alemán**. Se elige arriba a la derecha (se guarda en el navegador; la primera vez usa el idioma del navegador). Las traducciones están en `web/i18n.js`: el texto original del panel es español y se traduce al vuelo; lo que no esté en el diccionario se queda en español.

### Asistente, servicios y varias celdas
- **Alarma de emergencia**: cuando un walkie pulsa emergencia (estado de emergencia o llamada con prioridad 15) sale un aviso rojo encima de todo el panel, con sonido, indicativo, nombre y, si el walkie manda su posición (LIP) a esta BTS, un mapa. **Atender** quita la alarma y avisa al walkie; **Silenciar** corta el sonido.
- **Nombre en el core Brew**: el motor se compila como «EA Station» (`tools/engine-name.sh`, lo usan el workflow *Motor arm64* y el instalador) y anuncia «EA Station/v<versión> (FlowStation v…)». La versión la toma al arrancar de `EASTATION_VERSION`, que el daemon deja en `/etc/systemd/system/eastation-bs.service.d/`. Otro nombre: variable `EASTATION_ENGINE_NAME`.
- **Asistente de puesta en marcha** al primer arranque: obliga a cambiar la contraseña de fábrica y configura estación, SDR (con búsqueda), frecuencias y Brew. Se puede reabrir desde Sistema.
- **Servicios**: control remoto U-STATUS, METAR, APRS WX, DAPNET, GeoAlarm y SIP (Asterisk), todos apagados de inicio.
- **Varias celdas / varios SDR** (Radio, experimental, apagado de inicio).
- **DGNA** desde la ficha del terminal, **cambios en caliente** (el motor recarga el config sin reiniciar cuando puede), **Suspender BTS** y **Apagar Raspberry**, y redes Wi-Fi en la copia de seguridad.

### Actualizar desde el panel
En **Sistema → Actualizar** se ve la versión instalada, la que hay en GitHub y los últimos cambios. Con **Instalar** se descarga la nueva versión del repositorio y rama configurados, se comprueba que el programa es válido y se reinicia el panel.
- Solo se actualizan el daemon y el panel web; el motor radio y `/etc/eastation` no se tocan.
- Antes de instalar se guarda una copia en `/opt/eastation-anterior`; **Volver a la anterior** la restaura.
- Comprueba sola cada 12 horas (desactivable) y marca el menú con un punto verde si hay versión nueva.

### Bandera, nombre y ciudad de quien habla
Cuando alguien habla, se registra o manda un SDS, EA Station busca su ISSI (DMR ID) y muestra **bandera, indicativo, nombre, ciudad y país** en el panel (en el aire, timeslots, eventos y terminales) y en la Nextion (`{pais}`, `{region}`, `{city}`).
- La lista se descarga una vez al día (por defecto de RadioID) y se guarda en `/var/lib/eastation/radioid.sqlite`. Las búsquedas son locales: no se consulta internet en cada llamada.
- Prioridad: `/etc/eastation/users.csv` > base de datos DMR ID > prefijo del indicativo > prefijo del ID (214 = España…).
- Los ISSI de 9 dígitos (DMR ID + nº de equipo) se buscan también por sus 7 primeros dígitos.
- En **Sistema** se cambia la URL (cualquier CSV con columnas de ID e indicativo), cada cuántas horas se actualiza, o se fuerza la descarga.
- Banderas: [flag-icons](https://github.com/lipis/flag-icons) (MIT), incluidas en `web/flags/`; no dependen de los emojis del sistema (Windows no pinta banderas emoji).

Al guardar, EA Station valida los valores, genera el `config.toml` completo, comprueba que es TOML válido, guarda un `.bak` del anterior y reinicia el motor.

## Instalar con un solo comando
En una Raspberry con **Raspberry Pi OS Lite 64-bit** recién grabado:
```bash
curl -sSL https://raw.githubusercontent.com/ea7bw1809/eastation/main/install.sh | sudo bash
```
Descarga EA Station de GitHub, instala el panel y los servicios, y se baja el motor radio ya compilado desde Releases (lo compila la acción "Motor arm64"). Si no lo encuentra, lo compila en la Pi.

## Crear la imagen (.img) desde cero
En un PC Linux x86 con Docker (`sudo apt install qemu-user-static binfmt-support git`):
```bash
./tools/build-image.sh
```
- Sin nada más, compila Bost FlowStation dentro de la imagen. Es lento por la emulación: de 1 a 3 horas.
- Más rápido: pon un `bluestation-bs` arm64 ya compilado en `files/`.
- Driver del SDR: por defecto compila el del **SXceiver** (SoapySX de `tejeez/sxxcvr`, `driver=sx`) y el de la **µCell BB** (SoapyMuCell de `Jankyneering/mu-cell-bb-drivers`, `driver=mucell`, con su overlay). Así la misma imagen sirve con las dos placas. Solo SXceiver: `EASTATION_MUCELL=0`; solo µCell: `EASTATION_SDR=mucell`; LimeSDR: `EASTATION_SDR=lime`; sin driver: `EASTATION_SDR=none`.
- **µCell BB:** la Raspberry carga su overlay sola desde la EEPROM de la placa. Al arrancar, si el panel detecta la µCell y el SDR sigue en `driver=sx` (el de fábrica), lo cambia a `driver=mucell`. Las etapas de ganancia son las mismas que en el SXceiver (RX lna/pga, TX dac/mixer). Soporte en pruebas.

El resultado queda en `build/pi-gen/deploy/EAStation-*.img.xz`. Flashéalo con Raspberry Pi Imager. Usuario `eastation` / `cambiame`; panel en `http://eastation.local` con `admin` / `eastation`.

En el primer arranque la radio está **desactivada** (backend `None`), así el panel funciona antes de configurar el RF. Pon tu perfil en Red, tu frecuencia en Radio y activa la radio en Hardware RF.

## Enlace con el motor
EA Station se conecta al WebSocket interno de `bluestation-bs` (solo `127.0.0.1:8443`, con un usuario y una clave internos que se generan solos). De ahí saca los eventos exactos (registros, llamadas, quién habla, SDS, RSSI, estado de Brew) y los datos RF en directo. Si el enlace cae, sigue funcionando con el log (`patterns.json`).

## Probar sin radio
```bash
python3 daemon/eastation.py --demo --port 8080 --web web --etc /tmp/ea
```

## Ficheros en la Pi
| Ruta | Qué es |
|---|---|
| `/etc/eastation/eastation.json` | todo lo que guarda el panel |
| `/etc/eastation/bluestation.toml` (+ `.bak`) | config generada del motor (no editar a mano) |
| `/etc/eastation/patterns.json` | regex para convertir el log en eventos |
| `/etc/eastation/users.csv` | ISSI → indicativo, nombre, provincia (manda sobre la base de datos DMR ID) |
| `/var/lib/eastation/radioid.sqlite` | base de datos DMR ID descargada |

## API
`GET /api/state`, `/api/events` (SSE), `/api/log`, `/api/engine-config` (con autenticación). Con autenticación Basic: `POST /api/config`, `/api/profiles/{save|activate|delete}`, `/api/service/{start|stop|restart}`, `/api/password`, `/api/reboot`, `/api/radioid` (`{enabled, url, refresh_hours, update}`), `/api/update/{check|install|rollback|settings}`; `/api/lastheard/{settings|clear}`, `/api/health/settings`, `/api/care/{journald|log2ram|watchdog_on|watchdog_off}`, `/api/terminals/forget`, `/api/terminals/access`, `/api/sds`, `/api/wifi/{connect|forget|radio}`, `GET /api/wifi` (con autenticación), `GET /api/terminal?issi=&hours=`, `GET /api/backup`, `POST /api/restore`; sin autenticación: `GET /api/update`, `GET /api/lastheard?limit=&unique=&tg=&source=&q=`, `GET /api/stats?period=hoy|7d|30d|todo`.

## Licencias
EA Station. Bost FlowStation / FlowStation / tetra-bluestation: Apache 2.0; respeta sus avisos de licencia si distribuyes la imagen. Banderas de flag-icons (MIT, `web/flags/LICENSE-flag-icons.txt`). Los nombres de las claves de configuración siguen el `example_config/config.toml` de Bost FlowStation.

## Agradecimientos
- **EA8DLF**, por su ayuda con la parte de la pantalla Nextion y por el diseño *Tetra_JCT_Nextion_Display*, en el que se basa la plantilla "EA8DLF" de la sección Pantalla Nextion.
- **EA4HBL** (Bost FlowStation), **YO6RZV** (FlowStation) y el proyecto **tetra-bluestation**, por el motor radio que usa EA Station.
