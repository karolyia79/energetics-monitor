# ⚡ Energetics Monitor

**Lokális, felhőmentes, Home Assistant alapú épületenergetikai, fűtés-, rezsi- és hőveszteség-elemző rendszer.**

Python **FastAPI** backendből, **SQLite** (`data/energy_analytics.db`) adattárból, natív **C++** elemzőmotorból (`engine/`), **Core Engine** fizikai, telemetria-feldolgozó és MQTT publikáló modulokból (`core_engine/`), valamint reszponzív, többtémás (skin-támogatott) böngészős **Web UI** felületből (`web_ui/`) épül fel.

---

## 📋 Tartalomjegyzék

1. [Főbb funkciók](#-főbb-funkciók)
2. [Projektstruktúra](#-projektstruktúra)
3. [Telepítés Linuxon (`systemd` szolgáltatásként)](#-telepítés-linuxon-systemd-szolgáltatásként)
4. [Első indulás és biztonsági beállítások](#-első-indulás-és-biztonsági-beállítások)
5. [Részletes használati útmutató (lépésről lépésre)](#-részletes-használati-útmutató-lépésről-lépésre)
6. [Környezeti változók (haladó)](#-környezeti-változók-haladó)
7. [Frissítés, biztonsági mentés és hibaelhárítás](#-frissítés-biztonsági-mentés-és-hibaelhárítás)

---

## ✨ Főbb funkciók

### 🏠 Épületfizikai és hőveszteség-modell
* **Többszintes épületgeometria és szint-rétegzés:** helyiségenként megadható szint (`-2` – `+3`), fűtött/fűtetlen besorolás, alsó/felső határolás (*talaj*, *fűtetlen tér*, *fűtött szint*, *külső tér*), külső fal- és lábazathossz, valamint egyedi **födém- és padló-rétegrend katalógus** automatikus vagy kézi $U$-értékkel.
* **Bővített nyílászáró- és szellőzés-modell:**
  * Ablakok, ajtók és **garázsajtók** (`garage_door`, 4 altípus) méretfüggő, peremveszteséggel korrigált $U$-értékkel.
  * Keretanyagok (`PVC`, `PVC + Alumínium`, `Korszerű fa`, `Fa-Alumínium`, `Régi fa`, `Alumínium`), üveg nélküli (`glazing_layers = 0`) kivitel és egyedi üvegméret támogatása.
  * **Dupla nyílászárók** (külső + belső falsík) soros hőellenállással (*zárt* vagy *enyhén szellőző* légrés) a nyílásfelület duplázása nélkül.
  * Nyitásérzékelők (`window_contact`, `door_contact`) párosítása nyílászárókra dinamikus szellőztetési hőveszteség-számítással.
* **Empirikus (mért) hőveszteség és energetikai tanúsítvány (`A+++` – `I`):**
  * 24+ órás összefüggő fűtési időszakokra (7+ napnál kiemelt pontossággal) integrált hőmérleg, amely figyelembe veszi az épület hőtároló tömegét ($\tau$), a klímák külső hőmérséklet-függő COP-ját és a gázóra fogyasztását is.
  * Automatikus **hiányos hőmérés detektálás:** ha van nem mért hőforrás (pl. kandalló vagy szenzor nélküli kazán), a rendszer jelzi és nem torzítja el a mért $\text{W/K}$ értéket.
  * Letölthető **PDF energetikai riport** (`/api/reports/analysis.pdf`).

### 🔥 4-ágú fűtési mix, gázfűtés, hűtés és HVAC gépészet követés
* **Önálló 4-ágú fűtési bontás:** **Vegyes/fatüzelés + puffer**, **Földgáz (gázkazán)**, **Klíma / hőszivattyú (SCOP)** és **Direkt elektromos fűtés ($\text{SCOP}=1$)**.
* **Fűtés, hűtés és HVAC gépészet szétválasztása:** külön méri és integrálja a klímák fűtési (`ac_elec_kwh`) és hűtési (`cooling_elec_kwh`) áramát, a direkt elektromos fűtést (`direct_elec_kwh`), valamint a **HVAC gépészeti segédüzemet** (`mech_elec_kwh` — fancoil ventilátorok, keringető szivattyúk, kazánházi segédüzem).
* **Pontos gázfűtés-modellezés:**
  * Növekvő számlálós **gázóra** (`gas_meter`) szerepkör óracsere- és nullázásvédelemmel, közvetlenül párosítható a gázkazánhoz.
  * Állítható fűtőérték-alap (**alsó $H_u$** vagy **felső $H_s$**), $\text{MJ/m}^3 \leftrightarrow \text{kWh/m}^3$ átváltás, kazánhatásfok és napi nem fűtési gáz (HMV + főzés) levonása.
  * **Duplaszámolás kizárása:** ha a gázkazán hője vízkörből (`supply_temp` / `return_temp`) és gázórából is mérve van, a motor csak egyszer számolja bele a hőmérlegbe.
* **Elektromos fűtések és befújók fokozat-követése:**
  * `electric_heater_level` szerepkör (`select.*`, `input_select.*`, `number.*`, `input_number.*`) és 1–3. fokozat profilok.
  * Prioritási sorrend: **1. HA wattmérő → 2. Élő fokozat-segédentitás → 3. Manuális W → 4. Névleges teljesítmény (100%)**.
* **Puffer- és hidraulikai retesz-kezelés + számlálóvédelem:** pufferszivattyú indítási és visszatérő küszöbök, fancoil aktív/passzív hőleadás, osztó-gyűjtő körök térfogatárama, valamint kumulatív (`kWh`) számlálók automatikus kiszűrése a pillanatnyi teljesítmény-integrálásból.

### 📡 Kétirányú Home Assistant integráció (HA Publikálás — MQTT Auto-Discovery)
* **Natív Home Assistant eszköz:** az Energetics Monitor önálló eszközként jelenik meg a Home Assistant MQTT integrációjában, 15 számított entitással, `retain` támogatással és automatikus `online` / `offline` (LWT) elérhetőség-követéssel.
* **Önálló *HA Publikálás* sidemenü-nézet:** közvetlenül a *HA Entitások* alatt elérhető felület MQTT bróker beállításokkal (hoszt/IP, port, felhasználónév, kliens felé rejtett jelszótárolás, TLS, egyedi Discovery és entitás előtag), élő kapcsolatteszttel, kattintásra másolható `entity_id` azonosítókkal, azonnali teljes vagy szenzoronkénti küldéssel és egykattintásos Discovery-törléssel.
* **Csoportos és egyedi topic-szintű ütemező:** 4 külön szabályozható szenzorcsoport, mindegyiknél választható **intervallum** (`30 mp` – `24 óra`) vagy **fix napi időpont** (`HH:MM`, alapértelmezetten hajnali besorolás-frissítés és esti riasztás-ellenőrzés). Bármelyik egyes topicnál egyedileg felülírható vagy kikapcsolható az ütemezés — kikapcsoláskor a rendszer automatikusan törli a felesleges Discovery bejegyzést a Home Assistantból.
* **Újraindítás-biztos ütemezés és elszigetelt háttérfutás:** az utolsó sikeres küldések ideje SQLite-ban (`mqtt_publish_config`) tárolódik, így újraindítás nem duplázza az aznapi fix időpontos riasztásokat; első engedélyezéskor opcionálisan azonnali kezdőérték küldhető az `unknown` állapot elkerülésére. A publikáló ciklus elkülönítve fut, így egy elérhetetlen bróker sem akasztja meg a mintavételezést.
* **Publikált szenzorcsoportok:**
  * **Fűtés & Puffer:** puffer tárolt hőenergia (`kWh`), puffer becsült áthidalási idő (`h`), pillanatnyi épület-hőveszteség (`kW`), vízköri leadott teljesítmény (`kW`), pillanatnyi fűtési költség (`Ft/h`).
  * **Rezsi & Keretek:** mai, aktuális havi, havi fűtés/hűtés/HVAC gépészet és éves előrejelzett költség (`Ft`), valamint gáz és villany rezsikeret kihasználtság (`%`).
  * **Épületenergetika:** energetikai besorolás (`A+++`–`I`) és empirikus épület-hőveszteség (`W/K`).
  * **Állapotok & Riasztások (`binary_sensor`):** esedékes havi diktálás (`dictation_due`) és kiugró napi adat (`anomaly_detected`).

### 🧾 Energiaköltségek & Rezsi Monitor + Kimutatás & Megtérülés (ROI)
* **12 hónapos elszámolási időszak (rezsiév):** alapértelmezetten a magyar rezsiév (**augusztus 1. – július 31.**), szabadon állítható fordulónappal és időarányos éves előrejelzéssel.
* **Hibrid mérőóra-követés (Kézi + Home Assistant) és havi diktálás:**
  * Közművenként választható forrásmód (*Hibrid*, *Csak HA*, *Csak kézi*), közvetlen HA mérőentitás-választás és havi diktálási nap (`1–28.`).
  * A HA mérés indulása előtti kézi óraállások automatikusan, duplaszámolás nélkül összefűződnek a HA adatokkal; HA entitás hiányában az oldalsáv alján megjelenő értesítő figyelmeztet az esedékes havi diktálásra.
* **Magyar sávos kedvezményes keretek (globálisan és közművenként ki-/bekapcsolható):**
  * **Földgáz:** `63 645 MJ/év` alapkeret + **nagycsaládos pótlék** (3 gyermek után $+600\text{ m}^3$, minden további gyermek után $+300\text{ m}^3$), kedvezményes és piaci ár, havi alapdíj.
  * **Villamos energia és napelemes visszatáplálás:** `2 523 kWh/év` kedvezményes keret, 1./2. sáv ára, opcionális H-tarifa, önálló **kimenő PV villanyóra** (`elec_export_meter`) **Bruttó (havi)** és **Szaldó (nettó)** elszámolással, valamint havi **Visszaigényelve** jelölővel és visszaigényelt / nem visszaigényelt `kWh` + `Ft` összesítővel.
  * **Tűzifa / biomassza:** egységárak, `q` / `kg` / `m³` / `erdei m³` átszámítás, manuális napló vagy HA vízköri hőből becsült üzemmód.
  * **Víz és önálló Szennyvíz közmű:** külön-külön kapcsolható és árazható; a szennyvíz számolható a bejövő vízmérő alapján vagy **külön szennyvízmérővel** (`sewage_meter`, pl. saját kút esetén).
* **Részletes Rezsi Kimutatás & PDF export (`/api/reports/energy-costs.pdf`):**
  * **Napi, heti, havi, éves és egyéni időszakos** bontás, időszak-lapozó, automatikus szöveges kiértékelés és interaktív SVG diagramok.
  * Lapozható **7 napos napi energiafelhasználás elemzés** külön **Fűtési áram**, **Hűtési áram**, **HVAC gépészet (`kWh` és arányos `Ft`)** és **Fűtés–Hűtés ára** oszlopokkal.
* **Megtérülés (ROI) modul:** beruházási költségek (anyag + munkadíj − támogatás), automatikus megtérülési idő és 10 éves nettó egyenleg számítás, kétirányú árszinkronnal az Energiaköltségek modullal.

### 🔄 Home Assistant LTS szinkronizálás, Kiugrás-figyelő & Snapshot helyreállítás
* **HA Long-Term Statistics (LTS) adatszinkronizálás:** akár **1–2 évnyi** történeti napi mérőóra-adat áthúzása közvetlenül a Home Assistant WebSocket API-n keresztül (*csak hiányzó napok pótlása* vagy *felülírás* módban), beépített tüske-szűréssel.
* **Automatikus visszaállítási pontok:** minden LTS szinkronizálás, kézi napi módosítás és snapshot helyreállítás előtt automatikus pillanatkép készül (`energy_sync_backups`), amely egy kattintással visszaállítható a kézi óraállások és árak érintése nélkül.
* **Kiugró adatok figyelő & Napi adatszerkesztő:** statisztikai medián és fizikai korlátok alapján kigyűjti a kiugró napokat; a jogos kiugrások (pl. EV töltés, hegesztés, medencetöltés) megjegyzéssel **jóváhagyhatók** és bármikor **visszavonhatók**, a hibás napok pedig kézzel szerkeszthetők vagy egy kattintással újrahúzhatók HA-ból.
* **Adatbázis anomália-kereső & Snapshot helyreállító** (*Rendszerbeállítások → Adatbázis műveletek*): összeveti a napi összesítő (`daily_energy_rollup`) táblát a percenkénti `telemetry_snapshots` mintákból újraintegrált értékekkel; oszlop- és dátumszűréssel támogatja a **cellánkénti**, **naponkénti** vagy **csoportos** helyreállítást.

### 🔐 Beépített biztonság és saját bejelentkezés
* **Elhomályosított hátterű magyar bejelentkező felület:** aláírt `HttpOnly` munkamenet-süti (`ea_session`), sózott `PBKDF2-HMAC-SHA256` jelszótárolás (jelszó soha nem kerül nyílt szövegként az adatbázisba).
* **Kötelező első jelszócsere:** friss telepítéskor az alapértelmezett `admin` / `admin1234` párral kell belépni, amely után a rendszer automatikusan a **Rendszerbeállítások → Általános** fülre irányít.
* **Védett biztonsági kapcsolók:** a **Jelszavas beléptetés** kikapcsolása és a **Beépített terminál** engedélyezése alapjelszóval szerveroldalon is tiltott (`403 Forbidden`); megváltoztatott jelszó esetén is kötelező a jelenlegi jelszó megadása és a biztonsági kockázatra figyelmeztető ablak elfogadása.
* **CSRF, SSRF és Host-védelem:** `Origin` fejléc ellenőrzés minden módosító kérésnél, HA URL sémavalidálás, kliens felé rejtett HA token és MQTT jelszó, opcionális `ENERGY_ALLOWED_HOSTS` allowlist és HTTP Basic Auth kompatibilitás szkriptekhez.

### 🎨 Felület, Állapotsáv & Egykattintásos GitHub Release önfrissítő
* **Felső energetikai állapotsáv:** valós idejű óra, kattintható épületenergetikai besorolás (`A+++`–`I`) és az aktuális naptári hónap bekapcsolt közműveinek összesített fogyasztása, valamint gyors kijelentkezés és diktálási értesítő az oldalsáv alján.
* **5 választható skin:** *Home Assistant style*, *Dark*, *Light*, *Szögletes* és *High-Tech*, valamint ki-/bekapcsolható 10 mp-es élő adatfrissítés.
* **Automatikus frissítés-ellenőrzés és önfrissítő:** 15 percenként ellenőrzi a `karolyia79/energetics-monitor` GitHub kiadásait, oldalsávos verziókártyával és kiadási jegyzetekkel. Frissítés előtt automatikus SQLite biztonsági mentést készít (`data/backups/pre_update_*.db`), megőrzi az adatbázist, a HA tokent, a mentéseket és a `venv` környezetet, frissíti a függőségeket (`requirements.txt`) és a sémát, majd újraindítja a szolgáltatást.

---

## 📁 Projektstruktúra

```text
energetics-monitor/
├── VERSION                        # Aktuális telepített verzió
├── requirements.txt               # Python függőségek (FastAPI, paho-mqtt, websockets, reportlab...)
├── core_engine/                   # Háttérmintavételezés, HA feldolgozás, MQTT publikálás, fizika
│   ├── background_sampler.py      # Folyamatos háttér-mintavételező és MQTT publikálási ciklus
│   ├── ha_processor.py            # Élő HA telemetria, mérőóra-delta, gázfűtési hő, napi rollup
│   ├── ha_publisher.py            # MQTT Auto-Discovery kliens, ütemező és HA szenzor-publikáló
│   ├── ha_lts_sync.py             # HA WebSocket LTS szinkron, anomália-kereső és snapshot javító
│   ├── heating_physics.py         # Puffer, fancoil, klíma COP/EER, gépészet, elektromos fokozatok
│   └── param_calibrator.py        # Épületfizikai U-értékek, rétegrendek és kalibráció
├── engine/                        # C++ komponensek (db_migrator.hpp, logger.hpp)
├── data/
│   ├── schema.json                # SQLite sémadefiníció
│   ├── energy_analytics.db        # SQLite adatbázis (a .gitignore-ban védve)
│   ├── system.log                 # Hibaorientált rendszernapló
│   └── backups/                   # Automatikus és kézi mentések (a .gitignore-ban védve)
└── web_ui/
    ├── app.py                     # FastAPI alkalmazás és fő végpontok
    ├── security.py                # Login, PBKDF2 hash, munkamenet-süti, CSRF, terminál-védelem
    ├── db_migrator.py             # Sémaszinkronizálás a schema.json alapján
    ├── entity_grouping_routes.py  # HA entitás-csoportosítás és eszköz-párosítás
    ├── ha_publish_routes.py       # MQTT publikálási konfiguráció, teszt és azonnali küldés API
    ├── system_update_routes.py    # GitHub Release önfrissítő és DB snapshot anomália végpontok
    ├── dashboard/                 # Elemzés, Megtérülés (ROI), Energiaköltségek, Diagramok, PDF
    └── static/                    # HTML, CSS, JS (ha_layout.js, ha_publish_view.js, energy_costs_view.js...)
```

---

## 🛠️ Telepítés Linuxon (`systemd` szolgáltatásként)

### 1. Rendszerfüggőségek és forráskód letöltése

```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv build-essential curl git
git clone https://github.com/karolyia79/energetics-monitor.git ~/energy-analyzer
cd ~/energy-analyzer
```

### 2. Python virtuális környezet és csomagok telepítése

```bash
cd ~/energy-analyzer
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. `systemd` szolgáltatás létrehozása és indítása

Hozd létre az `/etc/systemd/system/energetics-monitor.service` fájlt (a `<felhasznalo>` helyére írd a saját Linux felhasználónevedet; a `Restart=always` és `RestartSec=5` biztosítja az önfrissítés utáni automatikus újraindulást):

```ini
[Unit]
Description=Energetics Monitor FastAPI Service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=<felhasznalo>
WorkingDirectory=/home/<felhasznalo>/energy-analyzer
ExecStart=/home/<felhasznalo>/energy-analyzer/venv/bin/uvicorn web_ui.app:app --host 0.0.0.0 --port 8080
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

*(Ha csak helyi gépről vagy reverse proxy mögül szeretnéd elérni, használd a `--host 127.0.0.1` beállítást.)*

Engedélyezd és indítsd el a szolgáltatást:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now energetics-monitor.service
systemctl is-active energetics-monitor.service
```

A webes felület ezután a `http://<szerver-ip>:8080` címen érhető el.

---

## 🔐 Első indulás és biztonsági beállítások

1. Nyisd meg a böngészőben a `http://<szerver-ip>:8080` címet.
2. Az elhomályosított hátterű bejelentkező ablakban add meg az alapértelmezett adatokat:
   * **Felhasználónév:** `admin`
   * **Jelszó:** `admin1234`
3. Belépés után a rendszer automatikusan a **Rendszerbeállítások → Általános** fülre irányít.
4. A **Biztonság, Jelszóvédelem & Terminál Hozzáférés** kártyán **kötelezően változtasd meg a jelszót** (legalább 8 karakter, nem lehet `admin1234`; igény esetén a felhasználónév is módosítható).
5. A jelszócsere után feloldódik a két biztonsági kapcsoló:
   * **Jelszavas beléptetés:** alapértelmezetten bekapcsolva. Kikapcsolásához az aktuális jelszó és a biztonsági kockázat elfogadása szükséges (csak teljesen zárt otthoni hálózatban javasolt).
   * **Beépített terminálparancsok:** alapértelmezetten letiltva. Engedélyezése teljes parancssori hozzáférést ad a kiszolgálóhoz, ezért csak megváltoztatott jelszóval, aktuális jelszó-megerősítéssel és kockázat-elfogadással aktiválható.

---

## 📖 Részletes használati útmutató (lépésről lépésre)

### 1. Épület, helyiségek és szerkezetek felvétele (**Beállítások**)
1. **Épület & Helyiségek:** add meg a teljes fűtött alapterületet, belmagasságot és a fűtött szintek számát, majd vedd fel a helyiségeket (a pincét, garázst jelöld *Fűtetlen*-nek).
2. **Hővisszatartás → Falazat, Födém & Aljzat:** add meg a falazat és szigetelések vastagságát.
3. **Hővisszatartás → Szint-rétegzés:** ha több eltérő födém- vagy padló-rétegrended van (pl. pincegarázs feletti födém, szintközi födém, padlásfödém), rögzítsd őket itt, majd a helyiségeknél válaszd ki az alsó/felső rétegrendet.
4. **Hővisszatartás → Nyílászárók:** vedd fel az ablakokat, ajtókat és garázsajtókat (egyedi üvegmérettel vagy üveg nélkül), majd rendeld hozzá őket a helyiségekhez (dupla ablaknál/ajtónál a belső sík külön kiválasztható).
5. **Épületgépészet (HVAC):**
   * **Hőleadók:** radiátorok, fancoilok, padló- és falfűtési körök.
   * **Hőtermelők:** klímák, hőszivattyúk, vegyeskazán, **gázkazán** (`gas_boiler`), elektromos fűtések, kandalló. *(Fontos: a helyes kategória kiválasztása dönti el, hogy melyik fűtési ágba kerül az eszköz.)*
   * **Egyéb HVAC:** puffertartály térfogata, osztó-gyűjtő körök és térfogatáramok (`L/perc`), hőcserélő, szivattyúk.
6. **Napenergia & Akkumulátor:** PV kWp, inverter és akkumulátor kapacitás rögzítése.

### 2. Home Assistant kapcsolat és entitások (**HA Entitások**)
1. Add meg a Home Assistant URL-jét és a hosszú élettartamú hozzáférési tokent (Long-Lived Access Token), majd töltsd be az entitásokat.
2. Rendeld hozzá a megfelelő **szerepköröket**, **csoportokat** és **kapcsolt eszközöket**:
   * **Hőmérsékletek:** `outdoor_temp`, `room_temp`, `buffer_temp`, `supply_temp`, `return_temp`, `boiler_temp`.
   * **Közmű mérőórák (növekvő számláló):** `gas_meter` (gázóra $\text{m}^3$ — közvetlenül párosítható a gázkazánhoz), `elec_meter` (bejövő villanyóra $\text{kWh}$), `elec_export_meter` (kimenő PV villanyóra $\text{kWh}$), `water_meter` (vízóra $\text{m}^3$), `sewage_meter` (külön szennyvízmérő $\text{m}^3$).
   * **Villamos és PV:** `pv_power`, `house_load_power` *(pillanatnyi W teljesítményszenzor)*, `grid_power`, `battery_power`, `battery_soc`, `hvac_power`.
   * **Vezérlők és nyitásérzékelők:** `fancoil_thermostat`, `fancoil_relay`, `ac_thermostat`, `electric_heater_thermostat`, `electric_heater_switch`, `electric_heater_level`, `window_contact`, `door_contact`.
3. Kattints a **💾 Csoportosítás és eszköz-párosítás mentése** gombra.

### 3. Számított szenzorok visszaküldése Home Assistantba (**HA Publikálás**)
1. Nyisd meg a bal oldali menüben a **HA Publikálás** fület, add meg az MQTT bróker címét, portját (alap: `1883`) és opcionális felhasználónevét/jelszavát, majd ellenőrizd a kapcsolatot a **🔌 Kapcsolat tesztelése** gombbal.
2. Állítsd be a 4 szenzorcsoport (*Fűtés & Puffer*, *Rezsi & Keretek*, *Épületenergetika*, *Állapotok & Riasztások*) alapértelmezett ütemezését (*Intervallum* vagy *Fix napi időpont*), szükség esetén pedig az alsó táblázatban írd felül vagy kapcsold ki az egyes szenzorokat egyedileg.
3. Kapcsold be az **MQTT Publikálás engedélyezése** pipát, nyomj a **💾 Beállítások mentése**, majd a **🚀 Összes aktív küldése most** gombra — a Home Assistant *Beállítások → Eszközök és szolgáltatások → MQTT* oldalán megjelenik a natív **Energetics Monitor** eszköz.

### 4. Energiaköltségek, Kimutatás & HA LTS szinkron (**Energiaköltségek**)
1. **Díjak & Keretek Beállítása:** állítsd be az elszámolási év kezdőnapját (alap: **augusztus 1.**), a sávos kedvezményeket, a közműtarifákat, a napelem elszámolási módját (*Bruttó* vagy *Szaldó*), a szennyvíz mérési módját (*Vízóra alapján* vagy *Külön mérő*), valamint év közbeni indulásnál a **Mérés előtt elhasznált** mennyiségeket.
2. **Közműórák & Diktálás:** rendeld hozzá közművenként a HA mérőentitást és a havi diktálási napot (`1–28.`), és szükség esetén indítsd el a **Home Assistant Történeti Adatszinkronizálást (LTS)** az elmúlt 30–730 nap feltöltéséhez (automatikus visszaállítási ponttal).
3. **Rezsi Monitor & Óraállások:** itt rögzíthetők a kézi (akár visszamenőleges) havi óraállások óracsere- és PV visszaigénylés-jelöléssel, valamint a tűzifa tételek.
4. **Kimutatás & Kiugró adatok:** napi/heti/havi/éves és egyéni időszakos bontás, havi PV visszaigénylés kapcsoló, 7 napos lapozható napi elemzés, **📄 PDF export**, valamint a **🔍 Kiugró adatok & Napi szerkesztő** ablak a jogos kiugrások jóváhagyásához vagy hibás napok javításához.

### 5. Elemzés & Megtérülés (**Elemzés**, **Megtérülés**, **Diagramok**)
* **Elemzés:** megtekinthető az épület `A+++`–`I` besorolása, a 4-ágú fűtési bontás, a szerkezeti $U$-érték audit, a helyiségek hőveszteségi rangsora és a konkrét fejlesztési javaslatok; innen tölthető le a **📄 PDF Riport** is.
* **Megtérülés:** az automatikus (telemetria-alapú) vagy manuális 4-ágú fűtési mix mellett megadhatod az egyes fejlesztések anyag-, munkadíj- és támogatás-összegeit a megtérülési idő számításához.

---

## ⚙️ Környezeti változók (haladó)

A `systemd` unit `[Service]` blokkjában opcionálisan az alábbi környezeti változók adhatók meg (`Environment="KULCS=ÉRTÉK"`):

| Változó | Leírás |
| :--- | :--- |
| `ENERGY_ALLOWED_HOSTS` | Vesszővel elválasztott engedélyezett `Host` fejlécek listája (pl. `localhost,127.0.0.1,192.168.1.10`) DNS-rebinding ellen. |
| `ENERGY_ENABLE_TERMINAL` | `1` érték esetén környezeti szinten engedélyezi a beépített terminált (alapértelmezetten az Általános fülön lévő kapcsoló vezérli). |
| `ENERGY_UI_PASSWORD` | Tartalék jelszó HTTP Basic Auth / szkriptes eléréshez (felhasználónév: `ENERGY_UI_USER`, alap: `admin`). |

---

## 🔧 Frissítés, biztonsági mentés és hibaelhárítás

* **Frissítés a Web UI-ból:** **Rendszerbeállítások → Frissítés → Frissítések keresése most → Frissítés indítása**. Frissítés után nyomj **`Ctrl + F5`**-öt a böngészőben.
* **Adatbázis karbantartás & Snapshot helyreállítás:** a **Rendszerbeállítások → Adatbázis műveletek** fülön bármikor készíthető kézi SQLite backup, `VACUUM` tömörítés, `schema.json` séma-szinkronizálás, illetve futtatható a **🔍 Anomália-kereső & Snapshot javító** a napi összesítők cellánkénti, napi vagy csoportos újraszámolásához.
* **Hibanapló:** minden Python és C++ motor hiba a `data/system.log` fájlba kerül, amely a **Rendszerbeállítások → Hibanapló (Log)** fülön szűrve is megtekinthető.
* **Szolgáltatás naplója Linuxon:** `journalctl -u energetics-monitor.service -f`