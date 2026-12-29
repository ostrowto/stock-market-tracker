# Stock Market Tracker (PL · v5.2)

> 🌍 **Języki:** [English (README.md)](README.md) *(domyślny)* · **Polski** · [Deutsch (README.de.md)](README.de.md)
> 📐 **Architektura i baza:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 🐇 **Scenariusze strategii (wzory + Δt):** [docs/STRATEGIES.md](docs/STRATEGIES.md)
> Przełącznik języka w górnym pasku: **`EN | PL | DE`** (domyślnie startuje po **angielsku**).

Samodzielnie hostowana aplikacja **Flask + MariaDB + Waitress** obejmująca **58 globalnych instrumentów** (**USA, DAX 40, GPW, Krypto 24/7, Japonia, Korea, Hongkong, Arabia Saudyjska oraz ETF iShares Biotechnology `IBB`**), integrację z **Stock Clock One v2.0.0**, karty **Opcji / niemieckiego `HEBEL`**, **przypinanie kafelków gwiazdką `★`**, **dzienne statystyki zapisów w bazie** i łopatologiczne wyjaśnienia strategii.

---

## Nowości w v5.2

- **Kryptowaluty 24/7:** `BTC-USD` (Bitcoin), `ETH-USD` (Ethereum), `SOL-USD` (Solana) z osobną zakładką **`Krypto (24/7)`** na `/home` i profilem UTC 24/7.
- **Azja, Arabia Saudyjska, Chiny i ETF biotechnologiczny:** dodane `7203.T` (Toyota, TSE), `005930.KS` (Samsung, KRX), `2222.SR` (Saudi Aramco, Tadawul), `0700.HK` (Tencent, HKEX) oraz **`IBB`** (**iShares Biotechnology ETF**).
- **Co się stanie po dodaniu chińskiej spółki lub `IBB`?** Sprawdzone na żywo! Zarówno `0700.HK` (`HKD`, `1 474` świece), `600519.SS` (`CNY`, `1 191` świec), chińskie ADR `BABA` (`USD`, `2 791` świec + live **Opcje OI** P/C `0.65`), jak i `IBB` (`USD`, `1 667` świec + live **Opcje OI** P/C `1.24`) działają od strzału! Pełna tabela w [docs/STRATEGIES.md](docs/STRATEGIES.md).
- **Przypinanie gwiazdką (`★` / `☆`) na `/home`:** kliknij gwiazdkę na dowolnym kafelku, aby przypiąć go **bezpośrednio pod liderem ruchu** (zapisywane trwale w MariaDB `instruments.pinned`).
- **Dzienna przeglądówka zapisów w bazie (`GET /api/db/today`):** pasek na `/home` oraz karta KPI na `/synology` pokazują, **ile świec zapisało się dzisiaj (`1m/5m/15m/1h`)**, podział **Telefon vs API**, liczbę zaktualizowanych symboli i logów.
- **Łopatologiczne scenariusze strategii (A–D) z wzorami i $\Delta t$:** wbudowane w **`/strategies`** (`EN / PL / DE`) oraz rozbudowane w [docs/STRATEGIES.md](docs/STRATEGIES.md).

---

## Zrzuty ekranu

| Widok główny (logo 3-wierszowe, Saved Today, ★ Pins, 3 kol. i MAX/MIN) | Rozwinięty akordeon przepływu + widok 2 kol. z torcikami |
| :---: | :---: |
| ![Przegląd](docs/screenshots/home_overview.png) | ![Torciki 2 kol.](docs/screenshots/home_donuts_2col.png) |

| Widok szczegółów (`RHM.DE`) z kartą `Options / HEBEL` (Onvista) | Hub Synology NAS i MariaDB (Saved Today + eksporty) |
| :---: | :---: |
| ![Details Options HEBEL](docs/screenshots/details_hebel.png) | ![Hub Synology](docs/screenshots/synology_hub.png) |

| Stock Clock One v2.0.0 na Samsung Galaxy S20 FE (`SM-G781B`) |
| :---: |
| <img src="docs/screenshots/stock_clock_one_s20.png" width="640" alt="Stock Clock One v2.0.0 na Samsung Galaxy S20 FE" /> |

---

## Uruchomienie i testy

- **Windows (cicho):** `start.bat` (zatrzymanie: `stop.bat`).
- **Synology / Docker 24/7:** `cp .env.example .env` → wpisz hasło MariaDB → `docker compose up -d --build`.
- **Testy:** `python tests/smoke_test.py`

## Autorstwo

Tworzone we współpracy z **Antigravity (Google DeepMind)** · Inspirowane [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).
