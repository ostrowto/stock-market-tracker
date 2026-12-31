import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from collector import get_collector_status
from diagnostics import run_health_check
from models import init_database


def main():
    trigger = sys.argv[1] if len(sys.argv) > 1 else "script"
    init_database(seed_defaults=False)
    res = run_health_check(trigger_type=trigger, collector_status_fn=get_collector_status)
    snap = res["snapshot"]
    diff = res["diff"]
    print("=" * 64)
    print(f"STOCK MARKET TRACKER — DIAGNOSTYKA SYSTEMU ({res['overall_status']})")
    print(f"Czas: {res['ran_at']} | Źródło: {res['trigger_type']} | Węzeł: {res['node']}")
    print("=" * 64)
    print(f"Baza danych : {snap['db']['total_candles']:,} świec | {snap['db']['size_mb']} MB | wolne: {snap['db']['disk_free_gb']} GB".replace(",", " "))
    print(f"Spółki      : {snap['instruments']['mine_count']} Twoje | {snap['instruments']['watched_count']} Obserwowane | {snap['instruments']['total']} Razem")
    print(f"BTC-USD (1m): {snap['btc']['latest_price']} USD ({snap['btc']['age_seconds']}s temu) | 12h: {snap['btc']['last_12h_1m']} świec")
    print(f"Synology    : {snap['synology']['message'] or snap['synology']['state']} | plik: {snap['synology']['hourly_file']}")
    print(f"Orange Pi   : {snap['orange_pi']['state']} | temp: {snap['orange_pi']['cpu_temp_c']} °C | tryb: {snap['orange_pi']['energy_mode']}")
    if snap["phones"]:
        for p in snap["phones"]:
            bat = f"{p['battery_pct']}%" if p.get("battery_pct") is not None else "—"
            chg = "ładowanie" if p.get("is_charging") else "bateria"
            tmp = f"{p['battery_temp_c']} °C" if p.get("battery_temp_c") is not None else "—"
            print(f"Telefon     : {p['device_name']} ({p['ip']}) | bateria: {bat} ({chg}, {tmp}) | collecting={p['collecting']}")
    else:
        print("Telefon     : brak połączonego")
    print(f"Błędy (24h) : {snap['incidents']['total_errors_24h']}")
    if diff.get("notes"):
        print("\nZmiany od poprzedniego testu:")
        for n in diff["notes"]:
            print("  -", n)
    if snap["incidents"]["warnings"] or snap["incidents"]["errors"]:
        print("\nOstrzeżenia / błędy:")
        for w in snap["incidents"]["errors"]:
            print("  [ERROR]", w)
        for w in snap["incidents"]["warnings"]:
            print("  [WARN ]", w)
    if "--json" in sys.argv:
        print("\n" + json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
