"""
Isolated, read-only bridge between MariaDB candles and the native C++20
candlestick pattern engine (`cpp/pattern_monitor.exe`, powered by `cpp/pattern_library.hpp`).

Design guarantees (v6.7):
- Strictly read-only: zero DB writes, zero background collector overhead.
- 35 classical 1/2/3/5-bar patterns with EMA20/50 or SMA50/200 trend context.
- Volume confirmation (vs SMA20 vol), Wilder ATR(14) expansion & 0..100 confluence score.
- Safe subprocess timeout (1.5s) + graceful Python fallback if binary is absent.
- Thread-safe 60s in-memory cache keyed by (instrument_id, timeframe, trend_mode, last_bar_ts, len).
- Conceptual inspiration (MIT):
  * https://github.com/przemyslawbak/OHLC_Candlestick_Patterns
  * https://github.com/RauchenwaldC/motivewave-candlestick-pattern-study
"""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from config import resolve_market_profile

BASE_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
BIN_CANDIDATES = (
    BASE_DIR / "cpp" / "pattern_monitor.exe",
    BASE_DIR / "cpp" / "pattern_monitor",
)

BT_BIN_CANDIDATES = (
    BASE_DIR / "cpp" / "pattern_backtest.exe",
    BASE_DIR / "cpp" / "pattern_backtest",
)

CATALOG_SIZE = 35
_CACHE_TTL_SEC = 60
_BT_CACHE_TTL_SEC = 120
_SUBPROCESS_TIMEOUT_SEC = 1.5
_cache_lock = threading.Lock()
_cache = {}

# (en, pl, de, kind, description, direction, bars, is_reversal, base_weight)
PATTERN_META = {
    # 5-bar (2)
    "RISING_THREE_METHODS":  ("Rising Three Methods",  "Metoda trzech wzrostowych", "Steigende Drei-Methoden", "continuation", "Strong bullish candle, 3 small pullbacks inside its range, bullish breakout close.", 1, 5, False, 56),
    "FALLING_THREE_METHODS": ("Falling Three Methods", "Metoda trzech spadkowych",  "Fallende Drei-Methoden",  "continuation", "Strong bearish candle, 3 small bounces inside its range, bearish breakdown close.", -1, 5, False, 56),
    # 3-bar (12)
    "ABANDONED_BABY_BULL":   ("Abandoned Baby (Bull)", "Porzucone dziecko (wzrost)", "Verlassenes Baby (Bull)", "reversal",     "Rare 3-bar bottom: wick-isolated doji gapped between bearish and bullish bars.", 1, 3, True, 56),
    "ABANDONED_BABY_BEAR":   ("Abandoned Baby (Bear)", "Porzucone dziecko (spadek)", "Verlassenes Baby (Bear)", "reversal",     "Rare 3-bar top: wick-isolated doji gapped between bullish and bearish bars.", -1, 3, True, 56),
    "MORNING_DOJI_STAR":     ("Morning Doji Star",     "Poranna gwiazda Doji",       "Morgenstern-Doji",        "reversal",     "Bearish bar, doji indecision bar, then bullish bar closing above midpoint.", 1, 3, True, 54),
    "EVENING_DOJI_STAR":     ("Evening Doji Star",     "Wieczorna gwiazda Doji",     "Abendstern-Doji",         "reversal",     "Bullish bar, doji indecision bar, then bearish bar closing below midpoint.", -1, 3, True, 54),
    "MORNING_STAR":          ("Morning Star",          "Gwiazda poranna",            "Morgenstern",             "reversal",     "Three-bar bullish reversal: bearish bar, small body, strong bullish recovery.", 1, 3, True, 50),
    "EVENING_STAR":          ("Evening Star",          "Gwiazda wieczorna",          "Abendstern",              "reversal",     "Three-bar bearish reversal: bullish bar, small body, strong bearish drop.", -1, 3, True, 50),
    "THREE_WHITE_SOLDIERS":  ("Three White Soldiers",  "Trzej biali żołnierze",      "Drei weiße Soldaten",     "continuation", "Three consecutive strong bullish candles closing progressively higher.", 1, 3, False, 52),
    "THREE_BLACK_CROWS":     ("Three Black Crows",     "Trzy czarne kruki",          "Drei schwarze Krähen",    "continuation", "Three consecutive strong bearish candles closing progressively lower.", -1, 3, False, 52),
    "THREE_INSIDE_UP":       ("Three Inside Up",       "Trzy wewnątrz w górę",       "Three Inside Up",         "reversal",     "Bullish harami confirmed by a third bullish close above the first open.", 1, 3, True, 48),
    "THREE_INSIDE_DOWN":     ("Three Inside Down",     "Trzy wewnątrz w dół",        "Three Inside Down",       "reversal",     "Bearish harami confirmed by a third bearish close below the first open.", -1, 3, True, 48),
    "THREE_OUTSIDE_UP":      ("Three Outside Up",      "Trzy na zewnątrz w górę",    "Three Outside Up",        "reversal",     "Bullish engulfing confirmed by a higher third close.", 1, 3, True, 50),
    "THREE_OUTSIDE_DOWN":    ("Three Outside Down",    "Trzy na zewnątrz w dół",     "Three Outside Down",      "reversal",     "Bearish engulfing confirmed by a lower third close.", -1, 3, True, 50),
    # 2-bar (10)
    "BULLISH_ENGULFING":     ("Bullish Engulfing",     "Objęcie hossy",              "Bullish Engulfing",       "reversal",     "Bullish body fully engulfs the previous bearish candle body.", 1, 2, True, 46),
    "BEARISH_ENGULFING":     ("Bearish Engulfing",     "Objęcie bessy",              "Bearish Engulfing",       "reversal",     "Bearish body fully engulfs the previous bullish candle body.", -1, 2, True, 46),
    "PIERCING_LINE":         ("Piercing Line",         "Formacja przenikania",       "Piercing Line",           "reversal",     "Bullish bar closes above the midpoint of the prior bearish body.", 1, 2, True, 44),
    "DARK_CLOUD_COVER":      ("Dark Cloud Cover",      "Zasłona ciemnej chmury",     "Dark Cloud Cover",        "reversal",     "Bearish bar closes below the midpoint of the prior bullish body.", -1, 2, True, 44),
    "BULLISH_HARAMI":        ("Bullish Harami",        "Harami wzrostowe",           "Bullish Harami",          "reversal",     "Small bullish candle contained inside the prior bearish body.", 1, 2, True, 40),
    "BEARISH_HARAMI":        ("Bearish Harami",        "Harami spadkowe",            "Bearish Harami",          "reversal",     "Small bearish candle contained inside the prior bullish body.", -1, 2, True, 40),
    "TWEEZER_BOTTOM":        ("Tweezer Bottom",        "Szczypce dolne",             "Pinzettenboden",          "reversal",     "Bearish then bullish bar sharing nearly identical lows (within 8% ATR).", 1, 2, True, 42),
    "TWEEZER_TOP":           ("Tweezer Top",           "Szczypce górne",             "Pinzettenspitze",         "reversal",     "Bullish then bearish bar sharing nearly identical highs (within 8% ATR).", -1, 2, True, 42),
    "OUTSIDE_BAR":           ("Outside Bar",           "Świeca zewnętrzna",          "Außenstab",               "indecision",   "High above prior high and low below prior low — volatility expansion.", 0, 2, False, 36),
    "INSIDE_BAR":            ("Inside Bar",            "Świeca wewnętrzna",          "Innenstab",               "indecision",   "Contained inside the prior bar range — volatility compression before breakout.", 0, 2, False, 34),
    # 1-bar (11)
    "DRAGONFLY_DOJI":        ("Dragonfly Doji",        "Doji ważka",                 "Libellen-Doji",           "reversal",     "Tiny body near the top with long lower shadow indicating buyer defense.", 1, 1, True, 40),
    "GRAVESTONE_DOJI":       ("Gravestone Doji",       "Doji nagrobek",              "Grabstein-Doji",          "reversal",     "Tiny body near the bottom with long upper shadow indicating seller rejection.", -1, 1, True, 40),
    "LONG_LEGGED_DOJI":      ("Long-Legged Doji",      "Doji długonogie",            "Langbeiniges Doji",       "indecision",   "Tiny body with long upper and lower shadows — high indecision.", 0, 1, False, 34),
    "DOJI":                  ("Doji",                  "Doji",                       "Doji",                    "indecision",   "Open and close nearly equal — balance between buyers and sellers.", 0, 1, False, 32),
    "BULLISH_MARUBOZU":      ("Bullish Marubozu",      "Marubozu wzrostowe",         "Bullish Marubozu",        "continuation", "Strong bullish body (≥90% of range) with minimal wicks.", 1, 1, False, 44),
    "BEARISH_MARUBOZU":      ("Bearish Marubozu",      "Marubozu spadkowe",          "Bearish Marubozu",        "continuation", "Strong bearish body (≥90% of range) with minimal wicks.", -1, 1, False, 44),
    "HAMMER":                ("Hammer",                "Młot",                       "Hammer",                  "reversal",     "Small body near high with lower shadow >2× body (best after a decline).", 1, 1, True, 42),
    "HANGING_MAN":           ("Hanging Man",           "Wisielec",                   "Hanging Man",             "reversal",     "Hammer-like shape appearing after an uptrend — potential exhaustion.", -1, 1, True, 39),
    "INVERTED_HAMMER":       ("Inverted Hammer",       "Odwrócony młot",             "Umgekehrter Hammer",      "reversal",     "Small body near low with long upper shadow after a decline.", 1, 1, True, 39),
    "SHOOTING_STAR":         ("Shooting Star",         "Spadająca gwiazda",          "Sternschnuppe",           "reversal",     "Small body near low with long upper shadow after an uptrend.", -1, 1, True, 42),
    "SPINNING_TOP":          ("Spinning Top",          "Szpulka",                    "Kreisel",                 "indecision",   "Small body with balanced upper and lower shadows — tug-of-war.", 0, 1, False, 32),
}

# Concise, investor-oriented meaning for every candlestick pattern (PL / EN / DE).
INVESTOR_MEANING = {
    "RISING_THREE_METHODS":  ("Przerwa w trendzie wzrostowym — kupujący nabierają sił do dalszego ruchu w górę (szukaj wybicia).", "Bullish trend pause — buyers digest gains before likely continuation higher.", "Pause im Aufwärtstrend — Fortsetzung nach oben wahrscheinlich."),
    "FALLING_THREE_METHODS": ("Przerwa w trendzie spadkowym — krótkie odbicie nie zmienia przewagi sprzedających.", "Bearish trend pause — brief bounce fails to break seller control.", "Pause im Abwärtstrend — schwache Erholung, Verkäufer dominieren."),
    "ABANDONED_BABY_BULL":   ("Rzadki sygnał silnego dna i wyczerpania podaży — możliwy zwrot w górę po potwierdzeniu.", "Rare bottom reversal signal — selling exhaustion, confirm with next green bar.", "Seltenes Bodensignal — Erschöpfung der Verkäufer, Bestätigung abwarten."),
    "ABANDONED_BABY_BEAR":   ("Rzadki sygnał szczytu — kupujący tracą impet, wysokie ryzyko spadku.", "Rare top reversal signal — buying exhaustion, watch for downside confirmation.", "Seltenes Top-Signal — Erschöpfung der Käufer, Abwärtsrisiko."),
    "MORNING_DOJI_STAR":     ("Słabnąca wyprzedaż i powrót popytu — klasyczny układ zapowiadający odbicie w górę.", "Fading selloff and demand returning — classic bullish reversal setup.", "Nachlassender Verkaufsdruck — klassisches Umkehrsignal nach oben."),
    "EVENING_DOJI_STAR":     ("Wyczerpanie wzrostów po wahaniu — ostrzeżenie przed realizacją zysków lub spadkiem.", "Rally stalling after indecision — warning of pullback or reversal lower.", "Rallye gerät ins Stocken — Warnung vor Gewinnmitnahmen."),
    "MORNING_STAR":          ("Przejęcie kontroli przez kupujących po spadku — wiarygodniejsze na wsparciu i przy wolumenie.", "Buyers regain control after a drop — stronger near support with volume.", "Käufer übernehmen nach Rückgang — stärker an Unterstützung mit Volumen."),
    "EVENING_STAR":          ("Przejęcie kontroli przez sprzedających po wzroście — warto uważać na korektę / SL.", "Sellers take control after a rally — watch for pullback or tighten stops.", "Verkäufer übernehmen nach Anstieg — Korrekturrisiko beachten."),
    "THREE_WHITE_SOLDIERS":  ("Silny, konsekwentny popyt — trend wzrostowy przyspiesza (uwaga na krótkoterminowe przegrzanie).", "Strong sustained buying — uptrend accelerating (watch for short-term exhaustion).", "Starke anhaltende Nachfrage — Trend beschleunigt nach oben."),
    "THREE_BLACK_CROWS":     ("Silna, konsekwentna podaż — ryzyko pogłębienia spadku, unikaj łapania noża.", "Strong sustained selling — downside momentum building, avoid catching knives.", "Starker Verkaufsdruck — Abwärtsimpuls baut sich auf."),
    "THREE_INSIDE_UP":       ("Potwierdzone hamowanie spadków i zwrot w górę — wyższa wiarygodność niż samo harami.", "Confirmed bullish turn out of a pause — more reliable than raw harami.", "Bestätigte Aufwärtswende nach Pause — zuverlässiger als Harami allein."),
    "THREE_INSIDE_DOWN":     ("Potwierdzone załamanie wzrostów — sprzedający przejmują inicjatywę.", "Confirmed bearish breakdown from a pause — sellers take initiative.", "Bestätigte Abwärtswende — Verkäufer übernehmen die Initiative."),
    "THREE_OUTSIDE_UP":      ("Potwierdzone objęcie hossy kolejną zieloną świecą — silny sygnał kontynuacji odbicia.", "Engulfing reversal confirmed by follow-through — strong bounce signal.", "Bestätigtes Bullish Engulfing — starkes Erholungssignal."),
    "THREE_OUTSIDE_DOWN":    ("Potwierdzone objęcie bessy kolejną czerwoną świecą — silny sygnał presji spadkowej.", "Bearish engulfing confirmed by follow-through — strong downside warning.", "Bestätigtes Bearish Engulfing — deutliches Warnsignal."),
    "BULLISH_ENGULFING":     ("Kupujący całkowicie przykryli poprzedni spadek — możliwy zwrot w górę (sprawdź wolumen i trend).", "Buyers completely swallow prior red bar — potential bullish turn.", "Käufer umschließen vorherige rote Kerze — mögliches Kaufsignal."),
    "BEARISH_ENGULFING":     ("Sprzedający całkowicie znieśli poprzedni wzrost — sygnał przewagi podaży i ryzyka korekty.", "Sellers erase prior green bar — clear supply pressure, pullback risk.", "Verkäufer negieren vorherige grüne Kerze — Korrekturrisiko."),
    "PIERCING_LINE":         ("Popyt odrobił ponad połowę spadku — sygnał obrony poziomu i możliwego odbicia.", "Demand recovers >50% of prior drop — support defense and bounce cue.", "Nachfrage erholt >50% des Vortages — mögliches Erholungssignal."),
    "DARK_CLOUD_COVER":      ("Podaż zepchnęła kurs poniżej połowy poprzedniej świecy wzrostowej — słabnięcie byków.", "Sellers push below prior green midpoint — waning bullish strength.", "Verkäufer drücken unter Kerzenmitte — nachlassende Kaufkraft."),
    "BULLISH_HARAMI":        ("Wyhamowanie spadku — rynek wchodzi w wahanie, czekaj na potwierdzenie wybiciem w górę.", "Drop loses steam inside prior bar — wait for upside confirmation.", "Rückgang bremst ab — Ausbruch nach oben als Bestätigung abwarten."),
    "BEARISH_HARAMI":        ("Wyhamowanie wzrostu — kupujący zwalniają, czekaj na potwierdzenie w dół.", "Rally pauses inside prior bar — wait for downside confirmation.", "Anstieg verliert Schwung — Bestätigung nach unten abwarten."),
    "TWEEZER_BOTTOM":        ("Dwa testy tego samego dołka odrzucone — widoczna obrona wsparcia przez kupujących.", "Two tests of the same low held — buyers actively defending support.", "Zwei Tests desselben Tiefs gehalten — Unterstützung verteidigt."),
    "TWEEZER_TOP":           ("Dwa nieudane ataki na ten sam szczyt — opór trzyma, możliwa korekta w dół.", "Two failed pushes at the same high — resistance holding, pullback risk.", "Zwei gescheiterte Versuche am Hoch — Widerstand hält."),
    "OUTSIDE_BAR":           ("Nagły skok zmienności — walka byków i niedźwiedzi, kierunek wyznaczy wybicie z zakresu.", "Volatility expansion — tug-of-war; follow breakout beyond its range.", "Volatilitätssprung — Ausbruch aus der Spanne gibt die Richtung vor."),
    "INSIDE_BAR":            ("Konsolidacja i cisza przed ruchem — szykuj się na wybicie (kierunek da kolejna świeca).", "Tight consolidation before a move — wait for range breakout direction.", "Enge Konsolidierung — auf Ausbruchsrichtung der nächsten Kerze achten."),
    "DRAGONFLY_DOJI":        ("Mocna obrona dołka przez kupujących — po spadku sygnalizuje potencjalne odbicie.", "Strong dip-buying defense — potential bullish reversal after decline.", "Starke Verteidigung am Tief — mögliches Wendesignal nach unten."),
    "GRAVESTONE_DOJI":       ("Odrzucenie wyższych cen przez podaż — na szczycie ostrzega przed spadkiem.", "Higher prices sharply rejected — bearish warning near highs.", "Höhere Kurse abgewiesen — Warnsignal nahe Hochs."),
    "LONG_LEGGED_DOJI":      ("Duża niepewność i walka w obie strony — nie zgaduj kierunku, czekaj na potwierdzenie.", "High volatility indecision — avoid guessing, wait for next clear bar.", "Hohe Unsicherheit in beide Richtungen — Bestätigung abwarten."),
    "DOJI":                  ("Równowaga między kupującymi a sprzedającymi — często zapowiedź przerwy lub zmiany tempa.", "Balance between buyers and sellers — often precedes pause or turn.", "Gleichgewicht — häufig Vorbote einer Pause oder Richtungsänderung."),
    "BULLISH_MARUBOZU":      ("Pełna dominacja kupujących od otwarcia do zamknięcia — silny impuls popytowy.", "Total buyer control open-to-close — strong bullish momentum.", "Volle Käuferkontrolle — starker Aufwärtsimpuls."),
    "BEARISH_MARUBOZU":      ("Pełna dominacja sprzedających bez odrzucenia dołka — silny impuls spadkowy.", "Total seller control open-to-close — strong bearish momentum.", "Volle Verkäuferkontrolle — starker Abwärtsimpuls."),
    "HAMMER":                ("Spadek został wybrany z dołu — sygnał popytu i możliwego odbicia (ważniejszy w trendzie spadkowym).", "Intraday dip bought up — bounce cue, strongest after a decline.", "Tief wieder aufgekauft — Erholungssignal nach Abwärtstrend."),
    "HANGING_MAN":           ("Pojawiła się presja sprzedaży na szczycie — wymaga czerwonego potwierdzenia następnej świecy.", "First sign of selling near highs — requires red confirmation next bar.", "Verkaufsdruck am Hoch — rote Folgekerze als Bestätigung abwarten."),
    "INVERTED_HAMMER":       ("Kupujący testują wyższe poziomy po spadku — potwierdź zieloną świecą powyżej korpusu.", "Buyers probe higher after decline — confirm with next green close.", "Käufer testen höhere Kurse nach Rückgang — Bestätigung abwarten."),
    "SHOOTING_STAR":         ("Próba wybicia w górę zgaszona przez sprzedających — sygnał ostrzegawczy przed korektą.", "Failed breakout rejected by sellers — warning of pullback lower.", "Fehlausbruch nach oben — Warnung vor Rücksetzer."),
    "SPINNING_TOP":          ("Brak zdecydowanej strony i spadek dynamiki — rynek w fazie wyczekiwania.", "Balanced session with weak conviction — market waiting for catalyst.", "Unentschlossenheit — Markt wartet auf neuen Impuls."),
}


def get_investor_meaning(code):
    return INVESTOR_MEANING.get(code, (
        "Formacja cenowa — sprawdź kontekst trendu, wolumen i skuteczność historyczną spółki.",
        "Price pattern — confirm with trend context, volume and historical hit rate.",
        "Kursmuster — mit Trend, Volumen und Trefferquote bestätigen.",
    ))


def _find_native_binary():
    for path in BIN_CANDIDATES:
        if path.exists() and path.is_file():
            return path
    return None


def _ema_series(vals, period):
    if not vals:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(alpha * v + (1.0 - alpha) * out[-1])
    return out


def _sma_series(vals, period):
    out = []
    rolling = 0.0
    for i, v in enumerate(vals):
        rolling += v
        if i >= period:
            rolling -= vals[i - period]
        denom = (i + 1) if (i + 1) < period else period
        out.append(rolling / denom)
    return out


def _atr_series(h, l, c, period=14):
    n = len(c)
    if n == 0:
        return []
    atr = [max(0.0, h[0] - l[0])]
    for i in range(1, n):
        tr = max(0.0, h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        if i < period:
            atr.append((atr[-1] * i + tr) / (i + 1))
        else:
            atr.append((atr[-1] * (period - 1) + tr) / period)
    return atr


def _compute_score(base_weight, direction, trend_matched, prior_trend, has_volume, vol_ratio, atr_ratio):
    score = base_weight
    if direction == 0:
        score += 4
    elif trend_matched:
        score += 18
    elif prior_trend != 0:
        score -= 6

    if has_volume:
        if vol_ratio >= 1.50:
            score += 14
        elif vol_ratio >= 1.20:
            score += 9
        elif vol_ratio >= 0.85:
            score += 2
        elif vol_ratio < 0.60:
            score -= 5
    else:
        score += 5

    if atr_ratio >= 1.35:
        score += 12
    elif atr_ratio >= 1.00:
        score += 7
    elif atr_ratio >= 0.70:
        score += 2
    elif atr_ratio < 0.45:
        score -= 4

    return max(5, min(99, int(score)))


def _python_fallback(bars, trend_mode="ema", min_score=0):
    t0 = time.perf_counter()
    bars = bars[-1200:]
    n = len(bars)
    if n < 5:
        return {"available": False, "engine": "python-fallback", "version": "v6.7", "reason": "insufficient_bars", "bars": n}

    o = [b[0] for b in bars]
    h = [b[1] for b in bars]
    l = [b[2] for b in bars]
    c = [b[3] for b in bars]
    v = [b[4] for b in bars]

    ema20 = _ema_series(c, 20)
    ema50 = _ema_series(c, 50)
    sma50 = _sma_series(c, 50)
    sma200 = _sma_series(c, 200)
    atr14 = _atr_series(h, l, c, 14)
    vol_sma20 = _sma_series(v, 20)
    has_volume = sum(1 for x in v if x > 0.0) >= min(5, n)

    def trend_at(idx):
        if trend_mode == "sma":
            if idx < 30 or sma200[idx] <= 1e-12:
                return 0
            sp = (sma50[idx] - sma200[idx]) / sma200[idx] * 100.0
            return 1 if sp > 0.10 else (-1 if sp < -0.10 else 0)
        if idx < 15 or ema50[idx] <= 1e-12:
            return 0
        sp = (ema20[idx] - ema50[idx]) / ema50[idx] * 100.0
        return 1 if sp > 0.05 else (-1 if sp < -0.05 else 0)

    cur_t = trend_at(n - 1)
    trend_str = "UP" if cur_t > 0 else ("DOWN" if cur_t < 0 else "NEUTRAL")
    fast_ma = sma50[-1] if trend_mode == "sma" else ema20[-1]
    slow_ma = sma200[-1] if trend_mode == "sma" else ema50[-1]

    def match_t(pdir, is_rev, pt):
        if pdir == 0:
            return True
        if pt == 0:
            return False
        return (pt == -pdir) if is_rev else (pt == pdir)

    def is_doji(idx):
        r = max(0.0, h[idx] - l[idx])
        return r > 1e-12 and abs(c[idx] - o[idx]) / r < 0.10

    hits = []
    for i in range(n - 1, max(-1, n - 81), -1):
        rng = max(0.0, h[i] - l[i])
        if rng <= 1e-12:
            continue
        bdy = abs(c[i] - o[i])
        br = bdy / rng
        up_w = max(0.0, h[i] - max(o[i], c[i]))
        lo_w = max(0.0, min(o[i], c[i]) - l[i])
        pt = trend_at(max(0, i - 1))
        found = None

        # 5-bar
        if i >= 4:
            b0, b1, b2, b3, b4 = i - 4, i - 3, i - 2, i - 1, i
            r0, body0 = max(0.0, h[b0] - l[b0]), abs(c[b0] - o[b0])
            if r0 > 1e-12 and body0 > 0.55 * r0 and bdy > 0.55 * rng:
                inside = all(h[k] <= h[b0] and l[k] >= l[b0] and abs(c[k] - o[k]) < 0.65 * body0 for k in (b1, b2, b3))
                if inside and c[b0] > o[b0] and c[b4] > o[b4] and c[b4] > c[b0] and all(c[k] <= o[k] for k in (b1, b2, b3)):
                    found = "RISING_THREE_METHODS"
                elif inside and c[b0] < o[b0] and c[b4] < o[b4] and c[b4] < c[b0] and all(c[k] >= o[k] for k in (b1, b2, b3)):
                    found = "FALLING_THREE_METHODS"

        # 3-bar
        if not found and i >= 2:
            a, b, d = i - 2, i - 1, i
            ra, rb = max(0.0, h[a] - l[a]), max(0.0, h[b] - l[b])
            ba, bb = abs(c[a] - o[a]), abs(c[b] - o[b])
            mid_a = (o[a] + c[a]) * 0.5
            if ra > 1e-12 and rb > 1e-12:
                bd = is_doji(b)
                if c[a] < o[a] and ba > 0.5 * ra and bd and h[b] < l[a] and h[b] < l[d] and c[d] > o[d] and c[d] > mid_a:
                    found = "ABANDONED_BABY_BULL"
                elif c[a] > o[a] and ba > 0.5 * ra and bd and l[b] > h[a] and l[b] > h[d] and c[d] < o[d] and c[d] < mid_a:
                    found = "ABANDONED_BABY_BEAR"
                elif c[a] < o[a] and ba > 0.5 * ra and bd and c[d] > o[d] and c[d] > mid_a:
                    found = "MORNING_DOJI_STAR"
                elif c[a] > o[a] and ba > 0.5 * ra and bd and c[d] < o[d] and c[d] < mid_a:
                    found = "EVENING_DOJI_STAR"
                elif c[a] < o[a] and ba > 0.5 * ra and bb < 0.30 * rb and c[d] > o[d] and c[d] > mid_a:
                    found = "MORNING_STAR"
                elif c[a] > o[a] and ba > 0.5 * ra and bb < 0.30 * rb and c[d] < o[d] and c[d] < mid_a:
                    found = "EVENING_STAR"
                elif c[a] > o[a] and c[b] > o[b] and c[d] > o[d] and c[b] > c[a] and c[d] > c[b] and ba > 0.5 * ra and bb > 0.5 * rb and bdy > 0.5 * rng:
                    found = "THREE_WHITE_SOLDIERS"
                elif c[a] < o[a] and c[b] < o[b] and c[d] < o[d] and c[b] < c[a] and c[d] < c[b] and ba > 0.5 * ra and bb > 0.5 * rb and bdy > 0.5 * rng:
                    found = "THREE_BLACK_CROWS"
                elif ba > 1e-12 and c[a] < o[a] and c[b] > o[b] and o[b] > c[a] and c[b] < o[a] and bb < 0.7 * ba and c[d] > o[d] and c[d] > o[a]:
                    found = "THREE_INSIDE_UP"
                elif ba > 1e-12 and c[a] > o[a] and c[b] < o[b] and o[b] < c[a] and c[b] > o[a] and bb < 0.7 * ba and c[d] < o[d] and c[d] < o[a]:
                    found = "THREE_INSIDE_DOWN"
                elif ba > 1e-12 and c[a] < o[a] and c[b] > o[b] and c[b] > o[a] and o[b] < c[a] and c[d] > o[d] and c[d] > c[b]:
                    found = "THREE_OUTSIDE_UP"
                elif ba > 1e-12 and c[a] > o[a] and c[b] < o[b] and c[b] < o[a] and o[b] > c[a] and c[d] < o[d] and c[d] < c[b]:
                    found = "THREE_OUTSIDE_DOWN"

        # 2-bar
        if not found and i >= 1:
            p = i - 1
            rp, bp = max(0.0, h[p] - l[p]), abs(c[p] - o[p])
            mid_p = (o[p] + c[p]) * 0.5
            atr_cur = atr14[i] if atr14[i] > 1e-12 else max(rng, rp)
            tol = max(1e-6, 0.08 * atr_cur)
            if rp > 1e-12 and bp > 1e-12:
                if c[p] < o[p] and c[i] > o[i] and c[i] > o[p] and o[i] < c[p]:
                    found = "BULLISH_ENGULFING"
                elif c[p] > o[p] and c[i] < o[i] and c[i] < o[p] and o[i] > c[p]:
                    found = "BEARISH_ENGULFING"
                elif c[p] < o[p] and c[i] > o[i] and o[i] <= c[p] and c[i] > mid_p and c[i] < o[p]:
                    found = "PIERCING_LINE"
                elif c[p] > o[p] and c[i] < o[i] and o[i] >= c[p] and c[i] < mid_p and c[i] > o[p]:
                    found = "DARK_CLOUD_COVER"
                elif c[p] < o[p] and c[i] > o[i] and abs(l[i] - l[p]) <= tol and c[i] > c[p]:
                    found = "TWEEZER_BOTTOM"
                elif c[p] > o[p] and c[i] < o[i] and abs(h[i] - h[p]) <= tol and c[i] < c[p]:
                    found = "TWEEZER_TOP"
                elif c[p] < o[p] and c[i] > o[i] and o[i] > c[p] and c[i] < o[p] and bdy < 0.7 * bp:
                    found = "BULLISH_HARAMI"
                elif c[p] > o[p] and c[i] < o[i] and o[i] < c[p] and c[i] > o[p] and bdy < 0.7 * bp:
                    found = "BEARISH_HARAMI"
            if not found and rp > 1e-12:
                if c[p] < o[p] and c[i] > o[i] and abs(l[i] - l[p]) <= tol and c[i] > c[p]:
                    found = "TWEEZER_BOTTOM"
                elif c[p] > o[p] and c[i] < o[i] and abs(h[i] - h[p]) <= tol and c[i] < c[p]:
                    found = "TWEEZER_TOP"

        # 1-bar specific patterns (prioritized over generic Inside/Outside Bar)
        if not found:
            if br < 0.10:
                if lo_w > 0.65 * rng:
                    found = "DRAGONFLY_DOJI"
                elif up_w > 0.65 * rng:
                    found = "GRAVESTONE_DOJI"
                elif up_w > 0.30 * rng and lo_w > 0.30 * rng:
                    found = "LONG_LEGGED_DOJI"
                else:
                    found = "DOJI"
            elif br >= 0.90:
                found = "BULLISH_MARUBOZU" if c[i] > o[i] else "BEARISH_MARUBOZU"
            elif bdy > 1e-12 and lo_w > 2.0 * bdy and up_w < 0.35 * bdy:
                found = "HANGING_MAN" if pt > 0 else "HAMMER"
            elif bdy > 1e-12 and up_w > 2.0 * bdy and lo_w < 0.35 * bdy:
                found = "INVERTED_HAMMER" if pt < 0 else "SHOOTING_STAR"
            elif br < 0.30 and up_w > 0.25 * rng and lo_w > 0.25 * rng:
                found = "SPINNING_TOP"

        # 2-bar volatility-structure fallback
        if not found and i >= 1 and max(0.0, h[i - 1] - l[i - 1]) > 1e-12:
            p = i - 1
            if h[i] > h[p] and l[i] < l[p]:
                found = "OUTSIDE_BAR"
            elif h[i] < h[p] and l[i] > l[p]:
                found = "INSIDE_BAR"

        if found:
            _, _, _, _, _, pdir, pb, rev, base_w = PATTERN_META[found]
            matched = match_t(pdir, rev, pt)
            atr_cur = atr14[i] if atr14[i] > 1e-12 else rng
            atr_ratio = rng / atr_cur if atr_cur > 1e-12 else 1.0
            vol_ratio = (v[i] / vol_sma20[i]) if (has_volume and vol_sma20[i] > 1e-12) else 0.0
            vol_conf = has_volume and vol_ratio >= 1.20
            score = _compute_score(base_w, pdir, matched, pt, has_volume, vol_ratio, atr_ratio)
            if score < min_score:
                continue
            hits.append({
                "idx": i,
                "offset_from_end": (n - 1) - i,
                "name": found,
                "direction": pdir,
                "bars": pb,
                "trend_matched": matched,
                "body_ratio": round(br, 3),
                "atr_ratio": round(atr_ratio, 2),
                "vol_ratio": round(vol_ratio, 2),
                "vol_confirmed": vol_conf,
                "score": score,
            })
            if len(hits) >= 12:
                break

    elapsed_us = int((time.perf_counter() - t0) * 1_000_000)
    return {
        "available": True,
        "engine": "python-fallback",
        "version": "v6.7",
        "bars": n,
        "catalog_size": CATALOG_SIZE,
        "trend": trend_str,
        "trend_mode": trend_mode,
        "trend_label": "SMA50/200" if trend_mode == "sma" else "EMA20/50",
        "ema20": round(fast_ma, 4),
        "ema50": round(slow_ma, 4),
        "fast_ma": round(fast_ma, 4),
        "slow_ma": round(slow_ma, 4),
        "atr14": round(atr14[-1], 4),
        "has_volume": has_volume,
        "elapsed_us": elapsed_us,
        "hits": hits,
    }


def _enrich_hits(result, candle_meta):
    enriched = []
    n_meta = len(candle_meta)
    for h in result.get("hits") or []:
        idx = int(h.get("idx", -1))
        meta = candle_meta[idx] if 0 <= idx < n_meta else {}
        code = h.get("name", "")
        entry = PATTERN_META.get(code)
        if entry:
            en, pl, de, kind, desc = entry[:5]
        else:
            en, pl, de, kind, desc = code, code, code, "other", ""
        enriched.append({
            **h,
            "label_en": en,
            "label_pl": pl,
            "label_de": de,
            "kind": kind,
            "description": desc,
            "bucket_start": meta.get("bucket_start"),
            "candle_uid": meta.get("candle_uid"),
            "close": meta.get("close"),
        })
    result["hits"] = enriched
    return result


def scan_patterns_preview(instrument_id, timeframe, rows, trend_mode="ema", min_score=0):
    """
    Run read-only candlestick pattern preview on chronological Candle ORM rows.
    trend_mode: 'ema' (EMA20/50 intraday) or 'sma' (SMA50/200 swing).
    """
    trend_mode = "sma" if str(trend_mode).lower() == "sma" else "ema"
    min_score = max(0, min(100, int(min_score or 0)))

    if not rows or len(rows) < 5:
        return {
            "available": False,
            "engine": "none",
            "version": "v6.7",
            "timeframe": timeframe,
            "trend_mode": trend_mode,
            "trend_label": "SMA50/200" if trend_mode == "sma" else "EMA20/50",
            "reason": "insufficient_bars",
            "bars": len(rows) if rows else 0,
            "hits": [],
        }

    tail_rows = rows[-1200:]
    last_ts = tail_rows[-1].bucket_start.isoformat() if tail_rows[-1].bucket_start else ""
    cache_key = (int(instrument_id), str(timeframe), trend_mode, min_score, last_ts, len(tail_rows))
    now = time.time()
    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached and (now - cached[0]) < _CACHE_TTL_SEC:
            return cached[1]

    bars = []
    meta = []
    csv_lines = ["open,high,low,close,volume"]
    for r in tail_rows:
        o = float(r.open if r.open is not None else r.close)
        h = float(r.high if r.high is not None else max(o, r.close))
        l = float(r.low if r.low is not None else min(o, r.close))
        c = float(r.close)
        v = float(r.volume or 0.0)
        bars.append((o, h, l, c, v))
        meta.append({
            "bucket_start": (r.bucket_start.isoformat(timespec="seconds") + "Z") if r.bucket_start else None,
            "candle_uid": r.candle_uid,
            "close": c,
        })
        csv_lines.append(f"{o:.6f},{h:.6f},{l:.6f},{c:.6f},{v:.2f}")

    result = None
    native_bin = _find_native_binary()
    if native_bin is not None:
        try:
            cmd = [str(native_bin), "--trend", trend_mode, "--min-score", str(min_score)]
            proc = subprocess.run(
                cmd,
                input="\n".join(csv_lines) + "\n",
                text=True,
                capture_output=True,
                timeout=_SUBPROCESS_TIMEOUT_SEC,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = json.loads(proc.stdout.strip().splitlines()[-1])
                if isinstance(parsed, dict) and parsed.get("available"):
                    result = parsed
        except Exception:
            result = None

    if result is None:
        result = _python_fallback(bars, trend_mode=trend_mode, min_score=min_score)

    result["timeframe"] = timeframe
    result["noise_warning"] = (timeframe == "1m")
    result = _enrich_hits(result, meta)

    with _cache_lock:
        if len(_cache) > 256:
            _cache.clear()
        _cache[cache_key] = (now, result)
    return result


def _find_backtest_binary():
    for path in BT_BIN_CANDIDATES:
        if path.exists() and path.is_file():
            return path
    return None


def scan_patterns_backtest(instrument_id, timeframe, rows, trend_mode="ema", min_n=1):
    """
    Run read-only C++20 historical effectiveness backtest (v6.8) over up to 5000 bars.
    Returns hit rates, mean returns, MFE/MAE, and +5 t-stat across +1/+5/+15 horizons.
    """
    trend_mode = "sma" if str(trend_mode).lower() == "sma" else "ema"
    min_n = max(1, min(100, int(min_n or 1)))

    if not rows or len(rows) < 25:
        return {
            "available": False,
            "engine": "none",
            "version": "v6.8",
            "timeframe": timeframe,
            "trend_mode": trend_mode,
            "trend_label": "SMA50/200" if trend_mode == "sma" else "EMA20/50",
            "reason": "insufficient_bars",
            "bars": len(rows) if rows else 0,
            "patterns": [],
        }

    tail_rows = rows[-5000:]
    last_ts = tail_rows[-1].bucket_start.isoformat() if tail_rows[-1].bucket_start else ""
    cache_key = ("bt", int(instrument_id), str(timeframe), trend_mode, min_n, last_ts, len(tail_rows))
    now = time.time()
    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached and (now - cached[0]) < _BT_CACHE_TTL_SEC:
            return cached[1]

    bt_bin = _find_backtest_binary()
    if bt_bin is None:
        return {
            "available": False,
            "engine": "missing",
            "version": "v6.8",
            "timeframe": timeframe,
            "reason": "native_binary_missing",
            "bars": len(tail_rows),
            "patterns": [],
        }

    csv_lines = ["open,high,low,close,volume"]
    for r in tail_rows:
        o = float(r.open if r.open is not None else r.close)
        h = float(r.high if r.high is not None else max(o, r.close))
        l = float(r.low if r.low is not None else min(o, r.close))
        c = float(r.close)
        v = float(r.volume or 0.0)
        csv_lines.append(f"{o:.6f},{h:.6f},{l:.6f},{c:.6f},{v:.2f}")

    result = None
    try:
        cmd = [str(bt_bin), "--trend", trend_mode, "--min-n", str(min_n)]
        proc = subprocess.run(
            cmd,
            input="\n".join(csv_lines) + "\n",
            text=True,
            capture_output=True,
            timeout=_SUBPROCESS_TIMEOUT_SEC,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parsed = json.loads(proc.stdout.strip().splitlines()[-1])
            if isinstance(parsed, dict) and parsed.get("available"):
                result = parsed
    except Exception:
        result = None

    if result is None:
        return {
            "available": False,
            "engine": "cpp-20",
            "version": "v6.8",
            "timeframe": timeframe,
            "reason": "backtest_failed",
            "bars": len(tail_rows),
            "patterns": [],
        }

    enriched = []
    for row in result.get("patterns") or []:
        code = row.get("name", "")
        entry = PATTERN_META.get(code)
        en, pl, de, kind, desc = entry[:5] if entry else (code, code, code, "other", "")
        enriched.append({
            **row,
            "label_en": en,
            "label_pl": pl,
            "label_de": de,
            "kind": kind,
            "description": desc,
        })
    result["patterns"] = enriched
    result["timeframe"] = timeframe

    with _cache_lock:
        if len(_cache) > 256:
            _cache.clear()
        _cache[cache_key] = (now, result)
    return result


def scan_market_patterns_batch(instruments_rows, timeframe="15m", trend_mode="ema", max_hits_per_sym=3, scan_bars=25):
    """
    Scan ALL active instruments in ONE single C++20 subprocess spawn (`--batch`).
    `instruments_rows`: list of (Instrument, chronological Candle rows).
    Returns cached summary + flat hit list across the entire market.
    """
    trend_mode = "sma" if str(trend_mode).lower() == "sma" else "ema"
    scan_bars = max(1, min(120, int(scan_bars or 25)))
    max_hits_per_sym = max(1, min(10, int(max_hits_per_sym or 3)))

    sig_parts = []
    for inst, rows in instruments_rows:
        if rows:
            ts = rows[-1].bucket_start.isoformat() if rows[-1].bucket_start else ""
            sig_parts.append(f"{inst.id}:{len(rows)}:{ts}")
    cache_key = ("batch", str(timeframe), trend_mode, scan_bars, "|".join(sig_parts)[:512])
    now = time.time()
    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached and (now - cached[0]) < 90:
            return cached[1]

    meta_by_id = {}
    inst_by_id = {}
    stdin_lines = []
    for inst, rows in instruments_rows:
        if not rows or len(rows) < 5:
            continue
        tail = rows[-300:]
        inst_by_id[inst.id] = inst
        meta_list = []
        stdin_lines.append(f"@INST {inst.id}")
        for r in tail:
            o = float(r.open if r.open is not None else r.close)
            h = float(r.high if r.high is not None else max(o, r.close))
            l = float(r.low if r.low is not None else min(o, r.close))
            c = float(r.close)
            v = float(r.volume or 0.0)
            stdin_lines.append(f"{o:.6f},{h:.6f},{l:.6f},{c:.6f},{v:.2f}")
            meta_list.append({
                "bucket_start": (r.bucket_start.isoformat(timespec="seconds") + "Z") if r.bucket_start else None,
                "candle_uid": r.candle_uid,
                "close": c,
            })
        meta_by_id[inst.id] = meta_list

    parsed = None
    native_bin = _find_native_binary()
    if native_bin is not None and stdin_lines:
        try:
            cmd = [
                str(native_bin), "--batch",
                "--trend", trend_mode,
                "--scan", str(scan_bars),
                "--max", str(max_hits_per_sym),
            ]
            proc = subprocess.run(
                cmd,
                input="\n".join(stdin_lines) + "\n",
                text=True,
                capture_output=True,
                timeout=2.5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                obj = json.loads(proc.stdout.strip().splitlines()[-1])
                if isinstance(obj, dict) and obj.get("available"):
                    parsed = obj
        except Exception:
            parsed = None

    if parsed is None:
        # Lightweight Python fallback per instrument
        t0 = time.perf_counter()
        inst_out = []
        for inst, rows in instruments_rows:
            if not rows or len(rows) < 5:
                continue
            bars = [
                (
                    float(r.open if r.open is not None else r.close),
                    float(r.high if r.high is not None else r.close),
                    float(r.low if r.low is not None else r.close),
                    float(r.close),
                    float(r.volume or 0.0),
                )
                for r in rows[-300:]
            ]
            fb = _python_fallback(bars, trend_mode=trend_mode, min_score=0)
            if fb.get("available"):
                inst_out.append({
                    "id": inst.id,
                    "bars": fb["bars"],
                    "trend": fb["trend"],
                    "atr14": fb.get("atr14", 0.0),
                    "has_volume": fb.get("has_volume", False),
                    "hits": [h for h in fb.get("hits", []) if h.get("offset_from_end", 999) < scan_bars][:max_hits_per_sym],
                })
        parsed = {
            "available": True,
            "engine": "python-fallback",
            "version": "v6.9",
            "catalog_size": CATALOG_SIZE,
            "trend_mode": trend_mode,
            "trend_label": "SMA50/200" if trend_mode == "sma" else "EMA20/50",
            "total_elapsed_us": int((time.perf_counter() - t0) * 1_000_000),
            "instruments": inst_out,
        }

    flat_hits = []
    scanned_count = len(parsed.get("instruments") or [])
    for entry in parsed.get("instruments") or []:
        iid = int(entry.get("id", -1))
        inst = inst_by_id.get(iid)
        if not inst:
            continue
        meta_list = meta_by_id.get(iid) or []
        for h in entry.get("hits") or []:
            idx = int(h.get("idx", -1))
            cm = meta_list[idx] if 0 <= idx < len(meta_list) else {}
            code = h.get("name", "")
            pm = PATTERN_META.get(code)
            en, pl, de, kind, desc = pm[:5] if pm else (code, code, code, "other", "")
            mean_pl, mean_en, mean_de = get_investor_meaning(code)
            flat_hits.append({
                "instrument_id": inst.id,
                "symbol": inst.symbol,
                "name": inst.name,
                "exchange": inst.exchange or "",
                "market": resolve_market_profile(inst.symbol, inst.mic, inst.exchange, inst.currency).get("market", ""),
                "trend": entry.get("trend", "NEUTRAL"),
                "atr14": entry.get("atr14", 0.0),
                "has_volume": bool(entry.get("has_volume")),
                "code": code,
                "label_en": en,
                "label_pl": pl,
                "label_de": de,
                "kind": kind,
                "description": desc,
                "investor_meaning_pl": mean_pl,
                "investor_meaning_en": mean_en,
                "investor_meaning_de": mean_de,
                "direction": h.get("direction", 0),
                "bars": h.get("bars", 1),
                "offset_from_end": h.get("offset_from_end", 0),
                "trend_matched": bool(h.get("trend_matched")),
                "body_ratio": h.get("body_ratio", 0.0),
                "atr_ratio": h.get("atr_ratio", 0.0),
                "vol_ratio": h.get("vol_ratio", 0.0),
                "vol_confirmed": bool(h.get("vol_confirmed")),
                "score": h.get("score", 0),
                "bucket_start": cm.get("bucket_start"),
                "candle_uid": cm.get("candle_uid"),
                "close": cm.get("close"),
            })

    flat_hits.sort(key=lambda x: (x["offset_from_end"], -int(x["score"])))

    result = {
        "available": True,
        "engine": parsed.get("engine", "cpp-20"),
        "version": parsed.get("version", "v6.9"),
        "timeframe": timeframe,
        "catalog_size": CATALOG_SIZE,
        "trend_mode": trend_mode,
        "trend_label": parsed.get("trend_label", "EMA20/50"),
        "total_elapsed_us": parsed.get("total_elapsed_us", 0),
        "instruments_scanned": scanned_count,
        "total_hits": len(flat_hits),
        "hits": flat_hits,
    }
    with _cache_lock:
        if len(_cache) > 256:
            _cache.clear()
        _cache[cache_key] = (now, result)
    return result
