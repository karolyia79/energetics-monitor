# ⚡ Energetics Monitor (`v0.3.0`)

**Lokális, felhőmentes, Home Assistant alapú épületenergetikai, fűtés-, rezsi- és hőveszteség-elemző rendszer.**

Python **FastAPI** backendből, **SQLite** (`data/energy_analytics.db`) adattárból, natív **C++** elemzőmotorból (`engine/`), **Core Engine** fizikai és telemetria-feldolgozó modulokból (`core_engine/`), valamint reszponzív, többtémás (skin-támogatott) böngészős **Web UI** felületből (`web_ui/`) épül fel.

---

## 📋 Tartalomjegyzék

1. [Főbb funkciók](#főbb-funkciók)
2. [Projektstruktúra](#projektstruktúra)
3. [Telepítés Linuxon (`systemd` szolgáltatásként)](#telepítés-linuxon-systemd-szolgáltatásként)
4. [Első indulás és biztonsági beállítások](#első-indulás-és-biztonsági-beállítások)
5. [Részletes használati útmutató (lépésről lépésre)](#részletes-használati-útmutató-lépésről-lépésre)
6. [Környezeti változók (haladó)](#környezeti-változók-haladó)
7. [Frissítés, biztonsági mentés és hibaelhárítás](#frissítés-biztonsági-mentés-és-hibaelhárítás)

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

### 🔥 4-ágú fűtési mix, gázfűtés és HVAC követés
* **Önálló 4-ágú fűtési bontás:** **Vegyes/fatüzelés + puffer**, **Földgáz (gázkazán)**, **Klíma / hőszivattyú (SCOP)** és **Direkt elektromos fűtés ($\text{SCOP}=1$)**.
* **Pontos gázfűtés-modellezés:**
  * Növekvő számlálós **gázóra** (`gas_meter`) szerepkör óracsere- és nullázásvédelemmel, közvetlenül párosítható a gázkazánhoz.
  * Állítható fűtőérték-alap (**alsó $H_u$** vagy **felső $H_s$**), $\text{MJ/m}^3 \leftrightarrow \text{kWh/m}^3$ átváltás, kazánhatásfok és napi nem fűtési gáz (HMV + főzés) levonása.
  * **Duplaszámolás kizárása:** ha a gázkazán hője vízkörből (`supply_temp` / `return_temp`) és gázórából is mérve van, a motor csak egyszer számolja bele a hőmérlegbe.
* **Elektromos fűtések és befújók fokozat-követése:**
  * `electric_heater_level` szerepkör (`select.*`, `input_select.*`, `number.*`, `input_number.*`) és 1–3. fokozat profilok.
  * Prioritási sorrend: **1. HA wattmérő → 2. Élő fokozat-segédentitás → 3. Manuális W → 4. Névleges teljesítmény (100%)**.
* **Puffer- és hidraulikai retesz-kezelés:** pufferszivattyú indítási és visszatérő küszöbök, fancoil aktív/passzív hőleadás, osztó-gyűjtő körök térfogatárama.

### 🧾 Energiaköltségek & Rezsi Monitor + Megtérülés (ROI)
* **12 hónapos elszámolási időszak (rezsiév):** alapértelmezetten a magyar rezsiév (**augusztus 1. – július 31.**), szabadon állítható fordulónappal és időarányos éves előrejelzéssel.
* **Magyar sávos kedvezményes keretek (globálisan és közművenként ki-/bekapcsolható):**
  * **Földgáz:** `63 645 MJ/év` alapkeret + **nagycsaládos pótlék** (3 gyermek után $+600\text{ m}^3$, minden további gyermek után $+300\text{ m}^3$), kedvezményes és piaci ár, havi alapdíj.
  * **Villamos energia:** `2 523 kWh/év` kedvezményes keret, 1./2. sáv ára, opcionális H-tarifa.
  * **Tűzifa / biomassza és Víz + csatorna:** egységárak, alapdíjak, `q` / `kg` / `m³` / `erdei m³` átszámítás.
* **Mérés előtti keretfelhasználás és manuális naplók:** év közbeni beüzemeléskor megadható az addig elhasznált gáz (`m³` vagy `MJ`), áram (`kWh`), tűzifa (`q`) és víz (`m³`). HA szenzorok nélkül is használható a manuális mérőóraállás-naplóval (óracsere-jelöléssel) és tűzifa-naplóval.
* **Megtérülés (ROI) modul:** beruházási költségek (anyag + munkadíj − támogatás), automatikus megtérülési idő és 10 éves nettó egyenleg számítás, kétirányú árszinkronnal az Energiaköltségek modullal.

### 🔐 Beépített biztonság és saját bejelentkezés
* **Elhomályosított hátterű magyar bejelentkező felület:** aláírt `HttpOnly` munkamenet-süti (`ea_session`), sózott `PBKDF2-HMAC-SHA256` jelszótárolás (jelszó soha nem kerül nyílt szövegként az adatbázisba).
* **Kötelező első jelszócsere:** friss telepítéskor az alapértelmezett `admin` / `admin1234` párral kell belépni, amely után a rendszer automatikusan a **Rendszerbeállítások → Általános** fülre irányít.
* **Védett biztonsági kapcsolók:** a **Jelszavas beléptetés** kikapcsolása és a **Beépített terminál** engedélyezése alapjelszóval szerveroldalon is tiltott (`403 Forbidden`); megváltoztatott jelszó esetén is kötelező a jelenlegi jelszó megadása és a biztonsági kockázatra figyelmeztető ablak elfogadása.
* **CSRF és Host-védelem:** `Origin` fejléc ellenőrzés minden módosító kérésnél, opcionális `ENERGY_ALLOWED_HOSTS` allowlist, és HTTP Basic Auth kompatibilitás szkriptekhez.

### 🔄 Egykattintásos GitHub Release önfrissítő & Megjelenés
* **Automatikus frissítés-ellenőrzés:** 15 percenként ellenőrzi a `karolyia79/energetics-monitor` GitHub kiadásait, oldalsávos verziókártyával és Markdown kiadási jegyzetekkel.
* **Biztonságos frissítés:** frissítés előtt automatikus SQLite biztonsági mentést készít (`data/backups/pre_update_*.db`), megőrzi az adatbázist, a HA tokent, a mentéseket és a `venv` környezetet, frissíti a függőségeket és a sémát, majd újraindítja a szolgáltatást.
* **5 választható skin:** *Home Assistant style*, *Dark*, *Light*, *Szögletes* és *High-Tech*, valamint ki-/bekapcsolható 10 mp-es élő adatfrissítés.

---

## 📁 Projektstruktúra

```text
energetics-monitor/
├── VERSION                        # Aktuális telepített verzió (pl. v0.3.0)
├── requirements.txt               # Python függőségek
├── core_engine/                   # Háttérmintavételezés, HA feldolgozás, fűtésfizika, kalibrálás
│   ├── background_sampler.py      # Folyamatos háttér-mintavételező
│   ├── ha_processor.py            # Élő HA telemetria, mérőóra-delta, gázfűtési hő, rollup
│   ├── heating_physics.py         # Puffer, fancoil, klíma COP, elektromos fokozatok
│   └── param_calibrator.py        # Épületfizikai U-értékek, rétegrendek és kalibráció
├── engine/                        # C++ komponensek (db_migrator.hpp, logger.hpp)
├── data/
│   ├── schema.json                # SQLite sémadefiníció (18 tábla)
│   ├── energy_analytics.db        # SQLite adatbázis (a .gitignore-ban védve)
│   ├── system.log                 # Hibaorientált rendszernapló
│   └── backups/                   # Automatikus és kézi mentések (a .gitignore-ban védve)
└── web_ui/
    ├── app.py                     # FastAPI alkalmazás és fő végpontok
    ├── security.py                # Login, PBKDF2 hash, munkamenet-süti, CSRF, terminál-védelem
    ├── db_migrator.py             # Sémaszinkronizálás a schema.json alapján
    ├── entity_grouping_routes.py  # HA entitás-csoportosítás és eszköz-párosítás
    ├── system_update_routes.py    # GitHub Release ellenőrzés és önfrissítés
    ├── dashboard/                 # Elemzés, Megtérülés (ROI), Energiaköltségek, Diagramok, PDF
    └── static/                    # HTML, CSS, JS (beleértve auth_overlay.js, energy_costs_view.js)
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
   * **Közmű mérőórák (növekvő számláló):** `gas_meter` (gázóra $\text{m}^3$ — közvetlenül párosítható a gázkazánhoz), `water_meter` (vízóra $\text{m}^3$), `elec_meter` (villanyóra $\text{kWh}$).
   * **Villamos és PV:** `pv_power`, `house_load_power`, `grid_power`, `battery_power`, `battery_soc`, `hvac_power`.
   * **Vezérlők és nyitásérzékelők:** `fancoil_thermostat`, `fancoil_relay`, `ac_thermostat`, `electric_heater_thermostat`, `electric_heater_switch`, `electric_heater_level`, `window_contact`, `door_contact`.
3. Kattints a **💾 Csoportosítás és eszköz-párosítás mentése** gombra.

### 3. Energiaköltségek & Rezsi Monitor (**Energiaköltségek**)
1. Állítsd be az elszámolási év kezdő hónapját és napját (alap: **augusztus 1.**), valamint kapcsold ki/be igény szerint a magyar sávos kedvezményeket.
2. Add meg a gáz (`MJ/m³`, `Hu`/`Hs` alap, kazánhatásfok, nem fűtési gáz, nagycsaládos gyermekszám), a villany (keret, H-tarifa), a tűzifa és a víz/csatorna tarifáit.
3. Ha év közben indítod a rendszert, írd be a **Mérés előtt elhasznált** mennyiségeket, hogy a kedvezményes keret kihasználtsága pontos legyen.
4. HA mérőórák hiányában a **Mérőóraállás rögzítése** (óracsere-jelöléssel) és a **Tűzifa-napló** blokkokban kézzel is vezetheted a fogyasztást.

### 4. Elemzés & Megtérülés (**Elemzés**, **Megtérülés**, **Diagramok**)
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
* **Adatbázis karbantartás:** a **Rendszerbeállítások → Adatbázis műveletek** fülön bármikor készíthető kézi SQLite backup, `VACUUM` tömörítés és `schema.json` séma-szinkronizálás.
* **Hibanapló:** minden Python és C++ motor hiba a `data/system.log` fájlba kerül, amely a **Rendszerbeállítások → Hibanapló (Log)** fülön szűrve is megtekinthető.
* **Szolgáltatás naplója Linuxon:** `journalctl -u energetics-monitor.service -f`