"""نموذج GOLD-X 3.0 — التوازن السلس، التدفق ثنائي الاتجاه، والتحليل الفني ومخاطر الذيل (2000–2026)."""
import math
from enum import Enum

from calibration import predict_tail_risk_20d

# المدخلات الأساسية التي يقرؤها النموذج في gold_x_model.
MODEL_INPUTS = (
    "vix", "sp500_change_5d", "gold_equity_corr", "algo_intensity",
    "open_interest_ratio", "dxy_change", "tip_change", "cpi_change",
    "fed_stance", "volume_spike", "etf_outflow_ratio", "ai_bubble_score",
    "ai_earnings_surprise", "ipo_sentiment", "gold_ai_correlation",
)

DEFAULT_LIVE_INPUTS = ("vix", "dxy_change", "sp500_change_5d")

NEUTRAL_INPUTS = {
    "tip_change": 0.0,
    "cpi_change": 0.0,
    "fed_stance": 0.0,
    "fed_stance_change": 0.0,
    "algo_intensity": 0.0,
    "open_interest_ratio": 1.0,
    "etf_outflow_ratio": 0.0,
    "ai_bubble_score": 0.0,
    "ai_earnings_surprise": 0.0,
    "ipo_sentiment": 0.0,
    "volume_spike": 1.0,
    "gld_signed_flow": 0.0,
    "gold_ai_correlation": 0.0,
    "gold_equity_corr": 0.0,
}

FED_STANCE_SCALE = 0.01
MAX_5D_CHANGE = 0.08
DEFAULT_DAILY_VOL = 0.011


class MarketRegime(Enum):
    NORMAL = "normal"
    STRESS = "stress"
    CRISIS = "crisis"


def _source_is_live(source):
    text = str(source or "").strip().lower()
    if not text:
        return False
    return not any(
        term in text
        for term in ("احتياطي", "fallback", "غير محدد", "غير محسوب")
    )


def _finite_float(value):
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _clip01(x):
    return max(0.0, min(1.0, x))


def prepare_model_inputs(data):
    """يجهّز مدخلات النموذج: يحدد المدخلات الحية/اليدوية ويضع قيماً محايدة لغير الحية."""
    data = dict(data)
    sources = data.get("sources")
    sources = dict(sources) if isinstance(sources, dict) else {}
    data["sources"] = sources

    live = []
    if _source_is_live(sources.get("vix")) and _finite_float(data.get("vix")) is not None:
        live.append("vix")
    if _source_is_live(sources.get("dxy_change")) and _finite_float(data.get("dxy_change")) is not None:
        live.append("dxy_change")
    if _source_is_live(sources.get("nasdaq")) and _finite_float(data.get("sp500_change_5d")) is not None:
        live.append("sp500_change_5d")

    corr = _finite_float(data.get("gold_equity_corr"))
    corr_source = str(sources.get("gold_equity_corr", ""))
    corr_live = (
        (corr_source.startswith("محسوب") or corr_source.startswith("إدخال يدوي"))
        and corr is not None
        and -1.0 <= corr <= 1.0
    )

    live_if_sourced = {
        key
        for key in NEUTRAL_INPUTS
        if key != "gold_equity_corr"
        and _source_is_live(sources.get(key))
        and _finite_float(data.get(key)) is not None
    }

    for key, value in NEUTRAL_INPUTS.items():
        if key == "gold_equity_corr" and corr_live:
            continue
        if key in live_if_sourced:
            continue
        data[key] = value

    if corr_live:
        live.append("gold_equity_corr")
    live.extend(sorted(k for k in live_if_sourced if k in MODEL_INPUTS))

    data["live_inputs"] = live
    data["corr_is_live"] = corr_live
    return data


def soft_regime_stress(vix, sp500_change_5d, gold_equity_corr, algo_intensity, open_interest_ratio):
    """حساب درجة توتر مستمرة في [0, 1] تمنع القفزات الحادة عند العتبات."""
    vix_s = _clip01((vix - 18.0) / 20.0)
    eq_s = _clip01((-sp500_change_5d) / 0.06)
    corr_s = _clip01((gold_equity_corr - 0.15) / 0.40)
    algo_s = _clip01((algo_intensity - 0.50) / 0.40)
    oi_s = _clip01((open_interest_ratio - 1.20) / 0.80)

    stress = 0.30 * vix_s + 0.25 * eq_s + 0.20 * corr_s + 0.10 * algo_s + 0.15 * oi_s
    return round(_clip01(stress), 4)


def detect_regime(vix, sp500_change_5d, gold_equity_corr, algo_intensity, open_interest_ratio):
    score = 0
    if vix > 35:
        score += 3
    elif vix > 25:
        score += 2
    elif vix > 20:
        score += 1

    if sp500_change_5d < -0.05:
        score += 3
    elif sp500_change_5d < -0.02:
        score += 2
    elif sp500_change_5d < 0:
        score += 1

    if gold_equity_corr > 0.4:
        score += 3
    elif gold_equity_corr > 0.2:
        score += 2

    if algo_intensity > 0.75:
        score += 2
    elif algo_intensity > 0.6:
        score += 1

    if open_interest_ratio > 1.8:
        score += 3
    elif open_interest_ratio > 1.4:
        score += 2

    if score >= 8:
        return MarketRegime.CRISIS
    if score >= 4:
        return MarketRegime.STRESS
    return MarketRegime.NORMAL


def economic_model(dxy_change, tip_change, cpi_change, fed_stance, regime, fed_stance_change=None, stress_score=None):
    """النموذج الاقتصادي: يعتمد على الفروق المتزامنة ويخفف أثره تدريجياً مع ارتفاع التوتر."""
    betas = {
        MarketRegime.NORMAL: {"dxy": -0.85, "tip": -1.20, "cpi": 0.55, "fed": 0.20},
        MarketRegime.STRESS: {"dxy": -0.60, "tip": -0.90, "cpi": 0.70, "fed": 0.15},
        MarketRegime.CRISIS: {"dxy": -0.30, "tip": -0.40, "cpi": 0.30, "fed": 0.05},
    }[regime]

    # عند توفر تغير موقف الفيدرالي لـ 5 جلسات نستخدمه بدلاً من المستوى الثابت لمنع الانحياز المستمر.
    fed_input = fed_stance_change if fed_stance_change is not None else fed_stance
    raw = (
        betas["dxy"] * dxy_change
        + betas["tip"] * tip_change
        + betas["cpi"] * cpi_change
        + betas["fed"] * fed_input * FED_STANCE_SCALE
    )
    if stress_score is not None:
        # تخفيف ناعم إضافي في الأزمات بدل القفزات المتقطعة.
        raw *= 1.0 - 0.35 * _clip01(stress_score)
    return raw


def flow_model(open_interest_ratio, volume_spike, etf_outflow_ratio, regime, gld_signed_flow=0.0):
    """نموذج التدفقات ثنائي الاتجاه: يرصد ضغوط البيع القسري وكذلك التدفقات الشرائية الداخلة."""
    oi_pressure = max(0.0, open_interest_ratio - 1.0) * 0.4 - max(0.0, 1.0 - open_interest_ratio) * 0.15
    vol_pressure = max(0.0, volume_spike - 1.5) * 0.3 if gld_signed_flow <= 0 else -max(0.0, volume_spike - 1.5) * 0.15
    etf_pressure = etf_outflow_ratio * 0.3  # سالب عند دخول السيولة، موجب عند خروجها

    net_pressure = oi_pressure + vol_pressure + etf_pressure
    mult = {
        MarketRegime.CRISIS: 0.15,
        MarketRegime.STRESS: 0.08,
        MarketRegime.NORMAL: 0.02,
    }[regime]

    signed_component = gld_signed_flow * 0.008
    total = -net_pressure * mult + signed_component
    return 0.0 if abs(total) < 1e-12 else total


def ai_tech_model(
    ai_bubble_score,
    ai_earnings_surprise,
    ipo_sentiment,
    gold_ai_correlation,
    regime,
    nasdaq_change_5d=0.0,
    gold_equity_corr=0.0,
):
    direct = -ai_bubble_score * 0.05 + ai_earnings_surprise * 0.03
    crash_risk = 0.0
    if ai_bubble_score > 0.8 and ai_earnings_surprise < 0:
        crash_risk = (ai_bubble_score - 0.8) * gold_ai_correlation * 0.25

    contagion = 0.0
    if nasdaq_change_5d < -0.02 and gold_equity_corr > 0.2:
        contagion = (nasdaq_change_5d + 0.02) * gold_equity_corr * 0.5
        if regime == MarketRegime.CRISIS:
            contagion *= 1.25
    elif nasdaq_change_5d > 0.01 and ai_bubble_score < 0.7 and gold_equity_corr > 0.1:
        # دعم سيولة إيجابي محدود عند هدوء السوق وصعود التكنولوجيا دون فقاعة مفرطة.
        contagion = min(0.003, (nasdaq_change_5d - 0.01) * gold_equity_corr * 0.15)

    return direct - crash_risk - ipo_sentiment * 0.02 + contagion


def dynamic_weights(regime, stress_score=None):
    """أوزان الطبقات: ناعمة ومستمرة عند توفر stress_score، أو متوافقة مع الحالة المنفصلة."""
    if stress_score is not None:
        s = _clip01(stress_score)
        w_econ = round(0.60 - 0.45 * s, 4)
        w_flow = round(0.15 + 0.45 * s, 4)
        return {"economic": w_econ, "flow": w_flow, "ai": 0.25}
    return {
        MarketRegime.NORMAL: {"economic": 0.60, "flow": 0.15, "ai": 0.25},
        MarketRegime.STRESS: {"economic": 0.40, "flow": 0.35, "ai": 0.25},
        MarketRegime.CRISIS: {"economic": 0.15, "flow": 0.60, "ai": 0.25},
    }[regime]


def forced_selling_radar(volume_spike, price_change, open_interest_ratio, sp500_change):
    score = 0
    if volume_spike > 2.0:
        score += 3
    elif volume_spike > 1.5:
        score += 2
    if price_change < -0.02:
        score += 2
    elif price_change < -0.01:
        score += 1
    if sp500_change < -0.03:
        score += 3
    elif sp500_change < -0.015:
        score += 2
    if open_interest_ratio > 1.5:
        score += 2

    if score >= 7:
        return {"status": "CRITICAL", "score": score, "msg": "⛔ بيع قسري نشط. لا تشترِ الآن. انتظر 48-72 ساعة."}
    if score >= 4:
        return {"status": "WARNING", "score": score, "msg": "⚡ ضغط بيع محتمل. راقب السوق."}
    return {"status": "CLEAR", "score": score, "msg": "✅ السوق مستقر نسبياً. يمكن التفكير في الشراء."}


def stagflation_index(
    core_pce=3.1,
    gdp_growth=3.4,
    unemployment_change=-0.1,
    real_rate=0.78,
    oil=95.8,
):
    score = 0
    if core_pce > 3.0:
        score += 25
    elif core_pce > 2.5:
        score += 15
    if gdp_growth < 1.0:
        score += 25
    elif gdp_growth < 2.0:
        score += 15
    if unemployment_change > 0.5:
        score += 25
    elif unemployment_change > 0.3:
        score += 15
    if real_rate > 1.5:
        score += 15
    elif real_rate > 0.5:
        score += 10
    if oil > 120:
        score += 10
    elif oil > 100:
        score += 5
    return min(100, score)


def compute_sma(closes, window):
    if not closes or window <= 0 or len(closes) < window:
        return None
    tail = closes[-window:]
    return sum(tail) / window


def compute_rsi(closes, period=14):
    if not closes or period <= 0 or len(closes) <= period:
        return None
    gains = []
    losses = []
    for i in range(1, period + 1):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(0.0, diff)) / period
        avg_loss = (avg_loss * (period - 1) + max(0.0, -diff)) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _realized_vol_20d(closes, fallback=DEFAULT_DAILY_VOL):
    if not closes or len(closes) < 21:
        return fallback
    tail = closes[-21:]
    rets = [math.log(tail[i] / tail[i - 1]) for i in range(1, len(tail)) if tail[i] > 0 and tail[i - 1] > 0]
    if len(rets) < 10:
        return fallback
    mean_r = sum(rets) / len(rets)
    var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    return max(0.004, math.sqrt(max(0.0, var)))


def technical_analysis(closes, current_price=None):
    clean = [float(val) for val in (closes or []) if _finite_float(val) is not None and float(val) > 0]
    if not clean:
        return {
            "available": False,
            "rsi_14": None,
            "ma50": None,
            "ma200": None,
            "vol_20d": None,
            "trend": "neutral",
            "momentum": "neutral",
            "price_vs_ma50_pct": None,
            "price_vs_ma200_pct": None,
        }

    price = _finite_float(current_price)
    if price is None or price <= 0:
        price = clean[-1]

    rsi_14 = compute_rsi(clean, 14)
    ma50 = compute_sma(clean, 50)
    ma200 = compute_sma(clean, 200)
    vol_20d = _realized_vol_20d(clean)

    vs_ma50 = ((price / ma50) - 1.0) * 100.0 if ma50 else None
    vs_ma200 = ((price / ma200) - 1.0) * 100.0 if ma200 else None

    if ma50 and ma200:
        if price > ma50 and ma50 > ma200:
            trend = "bullish"
        elif price < ma50 and ma50 < ma200:
            trend = "bearish"
        else:
            trend = "neutral"
    elif ma50:
        trend = "bullish" if price > ma50 else "bearish" if price < ma50 else "neutral"
    else:
        trend = "neutral"

    if rsi_14 is None:
        momentum = "neutral"
    elif rsi_14 <= 30.0:
        momentum = "oversold"
    elif rsi_14 < 35.0:
        momentum = "soft_oversold"
    elif rsi_14 >= 70.0:
        momentum = "overbought"
    else:
        momentum = "neutral"

    return {
        "available": rsi_14 is not None or ma50 is not None,
        "rsi_14": round(rsi_14, 2) if rsi_14 is not None else None,
        "ma50": round(ma50, 2) if ma50 is not None else None,
        "ma200": round(ma200, 2) if ma200 is not None else None,
        "vol_20d": round(vol_20d, 6),
        "trend": trend,
        "momentum": momentum,
        "price_vs_ma50_pct": round(vs_ma50, 2) if vs_ma50 is not None else None,
        "price_vs_ma200_pct": round(vs_ma200, 2) if vs_ma200 is not None else None,
    }


def _apply_technical_filter(base_change, tech):
    if not tech.get("available"):
        return base_change, 0.0, 1.0

    rsi_14 = tech.get("rsi_14")
    trend = tech.get("trend")

    brake_mult = 1.0
    if rsi_14 is not None:
        if base_change < 0 and rsi_14 <= 30.0:
            brake_mult = 0.35
        elif base_change < 0 and rsi_14 < 35.0:
            brake_mult = 0.60
        elif base_change > 0 and rsi_14 >= 70.0:
            brake_mult = 0.50

    damped_change = base_change * brake_mult
    mean_reversion = 0.0
    if rsi_14 is not None:
        if rsi_14 <= 30.0:
            mean_reversion += 0.005
        elif rsi_14 >= 70.0:
            mean_reversion -= 0.003

    trend_nudge = 0.0
    if trend == "bullish":
        trend_nudge = 0.0015
    elif trend == "bearish":
        trend_nudge = -0.0015

    tech_delta = (damped_change - base_change) + mean_reversion + trend_nudge
    return base_change + tech_delta, tech_delta, brake_mult


def _layer_agreement(signals, final_change):
    """نسبة توافق الطبقات النشطة في الاتجاه (بين 0 و1)."""
    active = [s for s in signals if abs(s) > 1e-6]
    if not active or abs(final_change) <= 1e-6:
        return 0.5
    same_sign = sum(1 for s in active if (s > 0 and final_change > 0) or (s < 0 and final_change < 0))
    return same_sign / len(active)


def gold_x_model(data, chart_closes=None, include_tail_risk=True):
    regime = detect_regime(
        data["vix"],
        data["sp500_change_5d"],
        data["gold_equity_corr"],
        data["algo_intensity"],
        data["open_interest_ratio"],
    )
    stress_score = soft_regime_stress(
        data["vix"],
        data["sp500_change_5d"],
        data["gold_equity_corr"],
        data["algo_intensity"],
        data["open_interest_ratio"],
    )

    fed_chg = _finite_float(data.get("fed_stance_change"))
    econ = economic_model(
        data["dxy_change"],
        data["tip_change"],
        data["cpi_change"],
        data["fed_stance"],
        regime,
        fed_stance_change=fed_chg,
        stress_score=stress_score,
    )

    flow = flow_model(
        data["open_interest_ratio"],
        data["volume_spike"],
        data["etf_outflow_ratio"],
        regime,
        gld_signed_flow=float(data.get("gld_signed_flow", 0.0) or 0.0),
    )

    ai = ai_tech_model(
        data["ai_bubble_score"],
        data["ai_earnings_surprise"],
        data["ipo_sentiment"],
        data["gold_ai_correlation"],
        regime,
        nasdaq_change_5d=data.get("sp500_change_5d", 0.0),
        gold_equity_corr=data.get("gold_equity_corr", 0.0),
    )

    w = dynamic_weights(regime, stress_score=stress_score)
    base_change = w["economic"] * econ + w["flow"] * flow + w["ai"] * ai

    closes = chart_closes if chart_closes is not None else data.get("chart_closes")
    tech = technical_analysis(closes, current_price=data.get("current_price"))
    change, tech_delta, brake_mult = _apply_technical_filter(base_change, tech)
    change = max(-MAX_5D_CHANGE, min(MAX_5D_CHANGE, change))

    radar = forced_selling_radar(
        data["volume_spike"],
        change,
        data["open_interest_ratio"],
        data["sp500_change_5d"],
    )

    tail_risk = predict_tail_risk_20d(chart_closes=closes) if include_tail_risk else {"ok": False}

    warnings = []
    if data["ai_bubble_score"] > 0.85:
        warnings.append("🔴 فقاعة AI في خطر")
    if data["gold_ai_correlation"] > 0.5 or data["gold_equity_corr"] > 0.5:
        warnings.append("🟡 ارتباط الذهب بالأسهم مرتفع")
    if data["open_interest_ratio"] > 1.8:
        warnings.append("🟠 مراكز مفتوحة ضخمة")
    if data["vix"] > 35:
        warnings.append("🔴 VIX في منطقة ذعر")
    if data["treasury_yield"] > 5.0:
        warnings.append("🔴 عائد السندات فوق 5%")
    if tech.get("momentum") in ("oversold", "soft_oversold"):
        warnings.append(f"🟢 تشبع بيعي فني (RSI={tech['rsi_14']}) — احتمال ارتداد")
    elif tech.get("momentum") == "overbought":
        warnings.append(f"🟠 تشبع شرائي فني (RSI={tech['rsi_14']}) — حذر من التراجع")
    if tail_risk.get("ok") and tail_risk.get("gate_passed") and tail_risk.get("level") == "مرتفع":
        warnings.append(f"🟠 رادار المخاطر (20 جلسة): احتمال هبوط ≥5% مرتفع ({tail_risk['probability']:.1%})")

    current_price = float(data["current_price"])
    predicted = current_price * (1.0 + change)
    vol_20d = tech.get("vol_20d") or _finite_float(data.get("vol_20d")) or DEFAULT_DAILY_VOL
    sigma_5d = vol_20d * math.sqrt(5.0)
    predicted_low = predicted * math.exp(-sigma_5d)
    predicted_high = predicted * math.exp(sigma_5d)

    # مقياس الثقة الإحصائية: تغطية البيانات × توافق الطبقات × استقرار الحالة × هدوء التقلب.
    live_inputs = set(data.get("live_inputs", DEFAULT_LIVE_INPUTS)) & set(MODEL_INPUTS)
    live_count = len(live_inputs)
    total_count = len(MODEL_INPUTS)
    if tech.get("available"):
        live_count += 1
        total_count += 1
    coverage = live_count / total_count

    agreement = _layer_agreement([econ, flow, ai, tech_delta], change)
    calm_factor = min(1.0, 0.012 / max(vol_20d, 0.006))
    regime_stability = 1.0 - 0.45 * stress_score
    confidence = min(10.0, 10.0 * coverage * (0.45 + 0.55 * agreement) * regime_stability * calm_factor)

    if radar["status"] == "CRITICAL":
        rec = "⛔ لا تشترِ. بيع قسري نشط. انتظر 48-72 ساعة."
    elif tech.get("momentum") == "oversold" and change < 0:
        rec = "🟡 تشبع بيعي فني — انتظر تأكيد الارتداد قبل قرار البيع/الشراء."
    elif tail_risk.get("ok") and tail_risk.get("gate_passed") and tail_risk.get("level") == "مرتفع" and change > 0:
        rec = "🟡 اتجاه صعودي حذر — اشترِ على دفعات متباعدة بسبب ارتفاع خطر الـ 20 جلسة."
    elif change > 0.015 and confidence > 4.0:
        rec = "🟢 شراء (حسب خطة الدفعات)"
    elif change < -0.015 and confidence > 4.0:
        rec = "🔴 لا تشترِ الآن. انتظر استقرار السوق."
    else:
        rec = "🟡 انتظار / حياد"

    sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    stag_fields = (
        ("core_pce", "core_pce"),
        ("gdp_growth", "gdp_growth"),
        ("unemployment_change", "unemployment_change"),
        ("real_rate", "real_rate"),
        ("oil", "oil_price"),
    )
    stag_kwargs = {}
    stag_live_count = 0
    for arg_name, data_key in stag_fields:
        val = _finite_float(data.get(data_key))
        if val is not None:
            stag_kwargs[arg_name] = val
            if _source_is_live(sources.get(data_key)):
                stag_live_count += 1
    stag_live = stag_live_count >= 2

    return {
        "regime": regime.value,
        "stress_score": stress_score,
        "change_pct": change * 100.0,
        "predicted_price": predicted,
        "predicted_low": predicted_low,
        "predicted_high": predicted_high,
        "sigma_5d_pct": sigma_5d * 100.0,
        "confidence": confidence,
        "coverage": coverage,
        "agreement": agreement,
        "live_inputs_count": live_count,
        "model_inputs_count": total_count,
        "recommendation": rec,
        "radar": radar,
        "tail_risk_20d": tail_risk,
        "warnings": warnings,
        "technical": tech,
        "stagflation_probability": stagflation_index(**stag_kwargs),
        "stagflation_is_live": stag_live,
        "breakdown": {
            "economic": round(econ, 4),
            "flow": round(flow, 4),
            "ai": round(ai, 4),
            "technical": round(tech_delta, 4),
            "brake_multiplier": brake_mult,
            "weights": w,
        },
    }
