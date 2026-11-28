import yfinance as yf
import json
from datetime import datetime

def fetch_ticker(ticker, period="5d", interval="1d"):
    try:
        data = yf.Ticker(ticker).history(period=period, interval=interval)
        if not data.empty:
            return data
    except:
        pass
    return None

def fetch_and_save():
    print("Fetching live data...")
    data = {}
    chart_data = {}
    
    # 1. جلب البيانات اللحظية (كما كان يفعل سابقاً)
    try:
        gold_5d = fetch_ticker("GC=F", "5d", "1d")
        dxy = fetch_ticker("DX-Y.NYB")
        nasdaq = fetch_ticker("^IXIC")
        vix = fetch_ticker("^VIX")
        tnx = fetch_ticker("^TNX")

        if gold_5d is not None and len(gold_5d) > 1:
            data['current_price'] = float(gold_5d['Close'].iloc[-1])
            data['price_change'] = float((gold_5d['Close'].iloc[-1] / gold_5d['Close'].iloc[-2] - 1))
        else:
            data['current_price'] = 3628.0
            data['price_change'] = 0.0

        data['dxy_value'] = float(dxy['Close'].iloc[-1]) if dxy is not None else 104.3
        data['dxy_change'] = float((dxy['Close'].iloc[-1] / dxy['Close'].iloc[-5] - 1)) if dxy is not None and len(dxy) >= 5 else 0.0
        data['nasdaq_value'] = float(nasdaq['Close'].iloc[-1]) if nasdaq is not None else 22000.0
        data['sp500_change_5d'] = float((nasdaq['Close'].iloc[-1] / nasdaq['Close'].iloc[-5] - 1)) if nasdaq is not None and len(nasdaq) >= 5 else 0.0
        data['vix'] = float(vix['Close'].iloc[-1]) if vix is not None else 20.0
        data['treasury_yield'] = float(tnx['Close'].iloc[-1]) if tnx is not None else 4.92
        data['gold_equity_corr'] = 0.45
        data['gold_ai_correlation'] = 0.45
        data['volume_spike'] = 1.0
        data['sources'] = {"gold": "Yahoo", "vix": "Yahoo", "dxy": "Yahoo", "nasdaq": "Yahoo", "treasury": "Yahoo"}
    except Exception as e:
        print(f"Error in live data: {e}")

    # 2. جلب بيانات الشارت (التحليل الفني)
    try:
        print("Fetching chart data...")
        # نجلب سنتين من البيانات اليومية (تكفي لرسم الشارت اليومي والأسبوعي والشهري)
        gold_hist = fetch_ticker("GC=F", "2y", "1d")
        if gold_hist is not None:
            # تحويل التواريخ إلى نصوص لسهولة قراءتها في JSON
            gold_hist.index = gold_hist.index.strftime("%Y-%m-%d")
            chart_data = {
                "dates": gold_hist.index.tolist(),
                "open": gold_hist['Open'].round(2).tolist(),
                "high": gold_hist['High'].round(2).tolist(),
                "low": gold_hist['Low'].round(2).tolist(),
                "close": gold_hist['Close'].round(2).tolist()
            }
    except Exception as e:
        print(f"Error in chart data: {e}")

    # حفظ الملفات
    with open('data.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=4)
    
    with open('chart_data.json', 'w', encoding='utf-8') as f:
        json.dump(chart_data, f, ensure_ascii=False)

    print("Files updated successfully!")

if __name__ == "__main__":
    fetch_and_save()