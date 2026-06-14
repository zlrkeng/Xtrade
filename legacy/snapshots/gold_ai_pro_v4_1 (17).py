"""
GOLD AI PRO v4.1 — Winter + Harmonic v2 + Volume v2
═══════════════════════════════════════════════════════
[v4.1 UPGRADE]
  HARMONIC v2:
    ✦ รองรับ M15/M30 ขึ้นไป (adaptive swing order ตาม TF)
    ✦ Quality Score 0-100% วัดจากระยะห่างของ ratio กับค่า ideal
    ✦ เพิ่ม Pattern: ABCD, Three Drives, Deep Crab, Alt Bat
    ✦ Multi-TF Scan พร้อมกัน → หา Confluence ข้าม TF
    ✦ Volume Confirmation ที่จุด D
    ✦ Trend Alignment Score
    ✦ Dedup ป้องกัน pattern ซ้ำซ้อน
    ✦ Minimum XA range filter ตาม TF

  VOLUME v2:
    ✦ Volume-Price Divergence (Bullish/Bearish)
    ✦ Delta Momentum (acceleration/deceleration)
    ✦ Volume Exhaustion / Climax Detection
    ✦ Consecutive Streak Analysis (ซื้อ/ขายติดต่อกี่ bar)
    ✦ VWAP Distance Band (±1σ ±2σ)
    ✦ Improved Weighted Scoring ที่ dynamic ตาม market condition
    ✦ Confirmation Level (1-5 stars)
"""

import MetaTrader5 as mt5
import pandas as pd
import numpy as np
import streamlit as st
from datetime import datetime, timedelta
import time
import json
import os
import plotly.graph_objects as go

# ═══════════════════════════════════════════════════════
# GLOBAL CONFIG
# ═══════════════════════════════════════════════════════
SYMBOL      = "GOLDm#"
PROB_SYMBOL = "XAUUSD"

TIMEFRAME       = mt5.TIMEFRAME_H4
BARS            = 2000
ADR_BASE        = 5
ATR_PERIOD      = 14
LOOKBACK        = 250
ADR_CV          = 1.0
K_FLOOR         = 1.00
ACCOUNT_BALANCE = 10000
RISK_PERCENT    = 1.0
TRADE_LOG_FILE  = "winter_trade_log.json"
GATE_THR        = 50
ANTI_CHASE_PCT  = 0.2
CZ_THRESHOLD    = 6.0
SWING_ORDER     = 20

VOLUME_SPIKE_MULT = 1.5
OBV_TREND_PERIOD  = 20
MFI_OVERBOUGHT    = 80
MFI_OVERSOLD      = 20

C = {
    'gold':'#FFD700','green':'#00FF88','red':'#FF4444',
    'cyan':'#00CCFF','yellow':'#FFFF00','orange':'#FF8800',
    'white':'#FFFFFF','gray':'#888888','blue':'#4488FF',
    'purple':'#CC88FF','bg':'#0a0e1a',
    'ice':'#A8DAFF','snow':'#E8F4FF',
    'buy':'#00FF88','sell':'#FF4444','neutral':'#FFFF00',
}

if not mt5.initialize():
    st.error("❌ MT5 Connection Failed"); st.stop()

def ensure_mt5():
    """Auto-reconnect MT5 ถ้าหลุด"""
    try:
        info = mt5.terminal_info()
        if info is None:
            mt5.initialize()
            return mt5.terminal_info() is not None
        return True
    except:
        try: mt5.initialize(); return True
        except: return False

def colored(txt,col): return f"<span style='color:{col}'>{txt}</span>"
def G(t):   return colored(t,C['green'])
def R(t):   return colored(t,C['red'])
def Cy(t):  return colored(t,C['cyan'])
def Y(t):   return colored(t,C['yellow'])
def Go(t):  return colored(t,C['gold'])
def Ice(t): return colored(t,C['ice'])
def Gy(t):  return colored(t,C['gray'])
def md(html): st.markdown(html,unsafe_allow_html=True)

# ═══════════════════════════════════════════════════════
# DATA FUNCTIONS (unchanged from v4)
# ═══════════════════════════════════════════════════════
def get_ohlcv(symbol,tf,bars):
    ensure_mt5()
    rates=mt5.copy_rates_from_pos(symbol,tf,0,bars)
    if rates is None or len(rates)==0: return None
    df=pd.DataFrame(rates); df['time']=pd.to_datetime(df['time'],unit='s')
    df.drop_duplicates('time',inplace=True); return df.reset_index(drop=True)

@st.cache_data(ttl=60)
def get_daily_ohlcv(symbol,days=400):
    ensure_mt5()
    rates=mt5.copy_rates_from_pos(symbol,mt5.TIMEFRAME_D1,0,days)
    if rates is None or len(rates) < 30: return None
    df=pd.DataFrame(rates); df['time']=pd.to_datetime(df['time'],unit='s'); return df.reset_index(drop=True)

@st.cache_data(ttl=3600)
def get_weekly_ohlcv(symbol,weeks=60):
    ensure_mt5()
    rates=mt5.copy_rates_from_pos(symbol,mt5.TIMEFRAME_W1,0,weeks)
    if rates is None or len(rates) < 5: return None
    df=pd.DataFrame(rates); df['time']=pd.to_datetime(df['time'],unit='s'); return df.reset_index(drop=True)

@st.cache_data(ttl=3600)
def get_monthly_ohlcv(symbol,months=36):
    ensure_mt5()
    rates=mt5.copy_rates_from_pos(symbol,mt5.TIMEFRAME_MN1,0,months)
    if rates is None or len(rates) < 3: return None
    df=pd.DataFrame(rates); df['time']=pd.to_datetime(df['time'],unit='s'); return df.reset_index(drop=True)

def calc_pivot(row):
    H,L,Cl=row['high'],row['low'],row['close']
    P=(H+L+Cl)/3; R1=2*P-L; R2=P+(H-L); R3=H+2*(P-L)
    S1=2*P-H; S2=P-(H-L); S3=L-2*(H-P)
    return dict(P=round(P,2),R1=round(R1,2),R2=round(R2,2),R3=round(R3,2),
                S1=round(S1,2),S2=round(S2,2),S3=round(S3,2))

def get_winter_levels(d_df,w_df,m_df):
    return {'D':calc_pivot(d_df.iloc[-2]),'W':calc_pivot(w_df.iloc[-2]),'M':calc_pivot(m_df.iloc[-2])}

def calc_adr(d_df,base=5):
    """
    ADR + Percentile rank (Bloomberg standard)
    Returns: (adr_value, percentile_rank)
    Percentile = วันนี้ range อยู่ที่ percentile เท่าไหร่ของ 250 วัน
    """
    adr_val = round((d_df['high']-d_df['low']).iloc[-(base+1):-1].mean(),2)
    # Percentile of today's range vs last 250 days
    ranges = (d_df['high']-d_df['low']).iloc[-251:-1]
    today_range = d_df['high'].iloc[-1] - d_df['low'].iloc[-1]
    if len(ranges) > 10 and today_range > 0:
        pct_rank = round((ranges < today_range).sum() / len(ranges) * 100, 1)
    else:
        pct_rank = 50.0
    return adr_val, pct_rank

def calc_atr_wilder(df,period=14):
    df=df.copy(); df['pc']=df['close'].shift(1)
    df['tr']=df[['high','low','pc']].apply(
        lambda r: max(r['high']-r['low'],abs(r['high']-r['pc']),abs(r['low']-r['pc']))
        if pd.notna(r['pc']) else r['high']-r['low'],axis=1)
    df['atr']=df['tr'].ewm(alpha=1/period,min_periods=period,adjust=False).mean()
    return round(df['atr'].iloc[-1],2),df['atr']

def calc_reach(d_df,adr):
    today=d_df.iloc[-1]; yc=d_df.iloc[-2]['close']
    lr=today['high']-today['low']; ur=abs(today['close']-today['open'])
    return (round(abs(today['close']-yc)/adr*100,1) if adr>0 else 0,
            round(ur/adr*100,1) if adr>0 else 0,
            round(lr/adr*100,1) if adr>0 else 0)

# ═══════════════════════════════════════════════════════
# ★ STOCHASTIC OSCILLATOR (%K / %D)
# ═══════════════════════════════════════════════════════

def calc_stochastic(df, k_period=14, d_period=3, smooth=3):
    """
    Stochastic Oscillator — วัด momentum เทียบกับ range

    %K = (Close - Lowest Low) / (Highest High - Lowest Low) × 100
    %D = SMA(%K, d_period)

    Interpretation:
      >80 = Overbought → อาจกลับตัวลง
      <20 = Oversold → อาจกลับตัวขึ้น
      %K cross above %D = Bullish signal
      %K cross below %D = Bearish signal
    """
    if df is None or len(df) < k_period + d_period:
        return {'k': 50, 'd': 50, 'signal': 'NEUTRAL', 'cross': None, 'zone': 'MID'}

    df = df.copy()
    low_min = df['low'].rolling(k_period).min()
    high_max = df['high'].rolling(k_period).max()

    # Raw %K
    raw_k = ((df['close'] - low_min) / (high_max - low_min).replace(0, np.nan)) * 100
    # Smoothed %K (Slow Stochastic)
    k_val = raw_k.rolling(smooth).mean()
    # %D = SMA of %K
    d_val = k_val.rolling(d_period).mean()

    k = round(k_val.iloc[-1], 1) if pd.notna(k_val.iloc[-1]) else 50
    d = round(d_val.iloc[-1], 1) if pd.notna(d_val.iloc[-1]) else 50
    k_prev = k_val.iloc[-2] if len(k_val) >= 2 and pd.notna(k_val.iloc[-2]) else k
    d_prev = d_val.iloc[-2] if len(d_val) >= 2 and pd.notna(d_val.iloc[-2]) else d

    # Zone
    if k > 80:
        zone = 'OVERBOUGHT'
    elif k < 20:
        zone = 'OVERSOLD'
    else:
        zone = 'MID'

    # Cross detection
    cross = None
    if k_prev <= d_prev and k > d:
        cross = 'BULL_CROSS'  # %K crossed above %D
    elif k_prev >= d_prev and k < d:
        cross = 'BEAR_CROSS'  # %K crossed below %D

    # Signal
    if zone == 'OVERSOLD' and cross == 'BULL_CROSS':
        signal = 'BUY'
    elif zone == 'OVERBOUGHT' and cross == 'BEAR_CROSS':
        signal = 'SELL'
    elif k > d and k < 80:
        signal = 'LEAN BUY'
    elif k < d and k > 20:
        signal = 'LEAN SELL'
    else:
        signal = 'NEUTRAL'

    return {'k': k, 'd': d, 'signal': signal, 'cross': cross, 'zone': zone,
            'k_prev': round(k_prev, 1), 'd_prev': round(d_prev, 1)}

# ═══════════════════════════════════════════════════════
# ★ EMA / SMA SYSTEM + MOVING AVERAGE ANALYSIS
# ═══════════════════════════════════════════════════════

def calc_ma_system(df, ema_periods=[9, 21, 50, 200], sma_periods=[20, 50, 100, 200]):
    """
    Moving Average System — EMA + SMA ครบชุด

    Analysis:
      1. Price vs MA: ราคาอยู่เหนือ/ใต้ MA → trend direction
      2. MA Alignment: MA สั้นอยู่เหนือยาว → trend แข็ง (Golden Cross/Death Cross)
      3. Dynamic S/R: MA ทำหน้าที่เป็น Support/Resistance
      4. MA Ribbon: ชุด EMA ถ่างกว้าง = trend แรง, บีบแคบ = sideway
      5. RSI + Stochastic Confluence: ใช้ร่วมกันเพื่อ confirm

    Returns: dict with all MA values + signals + analysis
    """
    if df is None or len(df) < max(max(ema_periods), max(sma_periods)) + 5:
        return {'error': True}

    df = df.copy()
    curr_price = df['close'].iloc[-1]
    result = {'emas': {}, 'smas': {}, 'curr_price': curr_price}

    # ── Calculate EMAs ──
    for p in ema_periods:
        ema = df['close'].ewm(span=p, adjust=False).mean()
        val = round(ema.iloc[-1], 2)
        val_prev = round(ema.iloc[-2], 2) if len(ema) >= 2 else val
        slope = 'UP' if val > val_prev else 'DOWN' if val < val_prev else 'FLAT'
        above = curr_price > val
        dist = round(curr_price - val, 2)
        dist_pct = round(dist / val * 100, 3) if val > 0 else 0
        result['emas'][p] = {
            'value': val, 'prev': val_prev, 'slope': slope,
            'above': above, 'dist': dist, 'dist_pct': dist_pct
        }

    # ── Calculate SMAs ──
    for p in sma_periods:
        sma = df['close'].rolling(p).mean()
        val = round(sma.iloc[-1], 2) if pd.notna(sma.iloc[-1]) else 0
        val_prev = round(sma.iloc[-2], 2) if len(sma) >= 2 and pd.notna(sma.iloc[-2]) else val
        slope = 'UP' if val > val_prev else 'DOWN' if val < val_prev else 'FLAT'
        above = curr_price > val
        dist = round(curr_price - val, 2)
        result['smas'][p] = {
            'value': val, 'prev': val_prev, 'slope': slope,
            'above': above, 'dist': dist
        }

    # ═══ ANALYSIS ═══

    # 1. Price Position vs Key MAs
    above_ema50 = result['emas'].get(50, {}).get('above', False)
    above_ema200 = result['emas'].get(200, {}).get('above', False)
    above_sma200 = result['smas'].get(200, {}).get('above', False)

    # 2. Golden Cross / Death Cross (EMA 50 vs EMA 200)
    ema50 = result['emas'].get(50, {}).get('value', 0)
    ema200 = result['emas'].get(200, {}).get('value', 0)
    ema50_prev = result['emas'].get(50, {}).get('prev', 0)
    ema200_prev = result['emas'].get(200, {}).get('prev', 0)

    cross_type = None
    if ema50_prev <= ema200_prev and ema50 > ema200:
        cross_type = 'GOLDEN CROSS'  # Bullish
    elif ema50_prev >= ema200_prev and ema50 < ema200:
        cross_type = 'DEATH CROSS'   # Bearish

    # 3. MA Alignment Score (how many MAs are in bullish order)
    all_ema_vals = [(p, result['emas'][p]['value']) for p in sorted(ema_periods)]
    bullish_order = all(all_ema_vals[i][1] >= all_ema_vals[i+1][1]
                        for i in range(len(all_ema_vals)-1))
    bearish_order = all(all_ema_vals[i][1] <= all_ema_vals[i+1][1]
                        for i in range(len(all_ema_vals)-1))

    if bullish_order:
        alignment = 'BULL ALIGNED'  # EMA9 > EMA21 > EMA50 > EMA200
    elif bearish_order:
        alignment = 'BEAR ALIGNED'
    else:
        alignment = 'MIXED'

    # 4. EMA Ribbon Width (trend strength)
    ema_short = result['emas'].get(9, {}).get('value', 0)
    ema_long = result['emas'].get(200, {}).get('value', 0)
    ribbon_width = round(abs(ema_short - ema_long), 2) if ema_long > 0 else 0
    ribbon_pct = round(ribbon_width / ema_long * 100, 3) if ema_long > 0 else 0
    ribbon_strength = 'WIDE' if ribbon_pct > 1.0 else 'NORMAL' if ribbon_pct > 0.3 else 'TIGHT'

    # 5. Dynamic S/R (nearest MA to current price)
    all_ma_levels = []
    for p, data in result['emas'].items():
        all_ma_levels.append(('EMA'+str(p), data['value'], abs(data['dist'])))
    for p, data in result['smas'].items():
        all_ma_levels.append(('SMA'+str(p), data['value'], abs(data['dist'])))
    all_ma_levels.sort(key=lambda x: x[2])
    nearest_support = None
    nearest_resist = None
    for name, val, dist in all_ma_levels:
        if val < curr_price and nearest_support is None:
            nearest_support = (name, val)
        if val > curr_price and nearest_resist is None:
            nearest_resist = (name, val)

    # 6. Overall MA Signal
    bull_count = sum(1 for p in ema_periods if result['emas'][p]['above'])
    bear_count = len(ema_periods) - bull_count

    if bull_count == len(ema_periods) and alignment == 'BULL ALIGNED':
        ma_signal = 'STRONG BUY'
        ma_bull_pct = 85
    elif bull_count >= 3:
        ma_signal = 'BUY'
        ma_bull_pct = 65
    elif bear_count == len(ema_periods) and alignment == 'BEAR ALIGNED':
        ma_signal = 'STRONG SELL'
        ma_bull_pct = 15
    elif bear_count >= 3:
        ma_signal = 'SELL'
        ma_bull_pct = 35
    else:
        ma_signal = 'NEUTRAL'
        ma_bull_pct = 50

    result.update({
        'above_ema50': above_ema50,
        'above_ema200': above_ema200,
        'above_sma200': above_sma200,
        'cross_type': cross_type,
        'alignment': alignment,
        'ribbon_width': ribbon_width,
        'ribbon_pct': ribbon_pct,
        'ribbon_strength': ribbon_strength,
        'nearest_support': nearest_support,
        'nearest_resist': nearest_resist,
        'ma_signal': ma_signal,
        'ma_bull_pct': ma_bull_pct,
        'bull_count': bull_count,
        'bear_count': bear_count,
        'error': False,
    })

    return result

def calc_vwap(df):
    """
    VWAP + Standard Deviation Bands (Bloomberg/Institutional standard)
    Returns: (vwap_price, delta_from_vwap, band_1u, band_1d, band_2u, band_2d)
    """
    if df is None or len(df) < 5:
        fallback = df['close'].iloc[-1] if df is not None and len(df) > 0 else 0
        return fallback, 0, fallback, fallback, fallback, fallback
    df=df.copy(); df['tp']=(df['high']+df['low']+df['close'])/3
    df['date']=df['time'].dt.date; today=df['date'].iloc[-1]; sm=df['date']==today
    fallback_price = round(df['close'].iloc[-1], 2)

    try:
        if sm.sum()>0:
            s=df[sm].copy(); ctv=(s['tp']*s['tick_volume']).cumsum()
            cv=s['tick_volume'].cumsum().replace(0,np.nan); sv=ctv/cv
            v=round(sv.iloc[-1],2) if pd.notna(sv.iloc[-1]) else fallback_price
            vwap_series = sv.ffill().fillna(fallback_price)
            sq_dev = s['tick_volume'] * (s['tp'] - vwap_series)**2
            var = sq_dev.cumsum() / cv.replace(0, np.nan)
            std = var.apply(lambda x: x**0.5 if pd.notna(x) and x>=0 and not np.isinf(x) else 0)
            sigma = round(std.iloc[-1],2) if len(std)>0 and pd.notna(std.iloc[-1]) and not np.isinf(std.iloc[-1]) else 0
        else:
            ctv=(df['tp']*df['tick_volume']).cumsum()
            cv=df['tick_volume'].cumsum().replace(0,np.nan); sv=ctv/cv
            v=round(sv.iloc[-1],2) if pd.notna(sv.iloc[-1]) else fallback_price
            vwap_series = sv.ffill().fillna(fallback_price)
            sq_dev = df['tick_volume'] * (df['tp'] - vwap_series)**2
            var = sq_dev.cumsum() / cv.replace(0, np.nan)
            std = var.apply(lambda x: x**0.5 if pd.notna(x) and x>=0 and not np.isinf(x) else 0)
            sigma = round(std.iloc[-1],2) if len(std)>0 and pd.notna(std.iloc[-1]) and not np.isinf(std.iloc[-1]) else 0
    except Exception:
        v = fallback_price; sigma = 0

    if np.isnan(v) or np.isinf(v): v = fallback_price
    if np.isnan(sigma) or np.isinf(sigma): sigma = 0
    b1u=round(v+sigma,2); b1d=round(v-sigma,2)
    b2u=round(v+sigma*2,2); b2d=round(v-sigma*2,2)
    return v,round(fallback_price-v,2),b1u,b1d,b2u,b2d

def calc_mr_ms(piv):
    return dict(MR1=round((piv['P']+piv['R1'])/2,2),MR2=round((piv['R1']+piv['R2'])/2,2),
                MR3=round((piv['R2']+piv['R3'])/2,2),MS1=round((piv['S1']+piv['P'])/2,2),
                MS2=round((piv['S2']+piv['S1'])/2,2),MS3=round((piv['S3']+piv['S2'])/2,2))

def find_cz(winter,threshold=6.0):
    all_levels=[]
    for tf_name,piv in winter.items():
        for lv,price in piv.items():
            all_levels.append({'tf':tf_name,'lv':lv,'price':price,'label':f"{tf_name}({lv})"})
    cz_list=[]; used=set()
    for i in range(len(all_levels)):
        if i in used: continue
        cluster=[all_levels[i]]
        for j in range(i+1,len(all_levels)):
            if j in used: continue
            if abs(all_levels[i]['price']-all_levels[j]['price'])<=threshold:
                cluster.append(all_levels[j]); used.add(j)
        if len(cluster)>=2:
            lo=min(x['price'] for x in cluster); hi=max(x['price'] for x in cluster)
            cz_list.append({'label':"+".join(x['label'] for x in cluster),'low':lo,'high':hi,'dist':round(abs(hi-lo),2)})
        used.add(i)
    cz_list.sort(key=lambda x:x['high'],reverse=True); return cz_list

def calc_atr_stop(last_price,atr_d1,k=1.0):
    af=round(atr_d1*k,2); return round(last_price-af,2),round(last_price+af,2),af

def calc_prob_hl(df_daily,lookback=250,adr=None):
    if adr is None or adr==0: return 50.0,50.0,'B'
    recent=df_daily.tail(lookback+1).reset_index(drop=True); cu=cd=0
    for i in range(1,len(recent)):
        if recent.iloc[i]['high']>recent.iloc[i-1]['high']: cu+=1
        if recent.iloc[i]['low']<recent.iloc[i-1]['low']: cd+=1
    t=cu+cd if (cu+cd)>0 else 1
    return round(cu/t*100,1),round(cd/t*100,1),'B' if cu>=cd else 'S'

def calc_level_probs(df_daily,piv,mr_ms,lookback=250,adr_cv=1.0,adr_base=5):
    """
    Per-level probability: คำนวณ % ของวันที่ราคา touch แต่ละ level
    pPivot = % ของวันที่ range (H-L) ครอบคลุม Pivot point
    pR1 = % ของวันที่ High ≥ R1, pS1 = % ของวันที่ Low ≤ S1, etc.
    """
    recent=df_daily.tail(lookback+adr_base+1).reset_index(drop=True)
    eligible=total=0
    cnt={k:0 for k in ['pR1','pR2','pR3','pS1','pS2','pS3','pMR1','pMR2','pMR3','pMS1','pMS2','pMS3','pPivot']}
    n=len(recent); si=max(adr_base,n-lookback)
    for i in range(si,n):
        base=recent.iloc[i-1]; curr=recent.iloc[i]; total+=1
        if adr_cv>0:
            asl=recent.iloc[max(0,i-adr_base):i]
            if len(asl)>=1:
                radr=(asl['high']-asl['low']).mean()
                if radr>0 and (curr['high']-curr['low'])<adr_cv*radr: continue
        eligible+=1; p_row=calc_pivot(base)
        mr={'MR1':(p_row['P']+p_row['R1'])/2,'MR2':(p_row['R1']+p_row['R2'])/2,'MR3':(p_row['R2']+p_row['R3'])/2,
            'MS1':(p_row['S1']+p_row['P'])/2,'MS2':(p_row['S2']+p_row['S1'])/2,'MS3':(p_row['S3']+p_row['S2'])/2}
        H=curr['high'];L=curr['low']
        # pPivot: daily range ครอบคลุม Pivot (Low ≤ P ≤ High)
        if L <= p_row['P'] <= H: cnt['pPivot']+=1
        for k,v in [('pR1',p_row['R1']),('pR2',p_row['R2']),('pR3',p_row['R3'])]:
            if H>=v: cnt[k]+=1
        for k,v in [('pS1',p_row['S1']),('pS2',p_row['S2']),('pS3',p_row['S3'])]:
            if L<=v: cnt[k]+=1
        for k,v in [('pMR1',mr['MR1']),('pMR2',mr['MR2']),('pMR3',mr['MR3'])]:
            if H>=v: cnt[k]+=1
        for k,v in [('pMS1',mr['MS1']),('pMS2',mr['MS2']),('pMS3',mr['MS3'])]:
            if L<=v: cnt[k]+=1
    if eligible==0: return {k:0 for k in cnt},0,0
    return {k:int(round(v/eligible*100)) for k,v in cnt.items()},eligible,total

def calc_step_probs(df_daily,piv,lookback=250,adr_cv=1.0,adr_base=5):
    hr1=hr1r2=hr2=hr2r3=hs1=hs1s2=hs2=hs2s3=0
    hmr1=hmr1mr2=hmr2=hmr2mr3=hms1=hms1ms2=hms2=hms2ms3=0
    recent=df_daily.tail(lookback+adr_base+1).reset_index(drop=True)
    n=len(recent); si=max(adr_base,n-lookback)
    for i in range(si,n):
        base=recent.iloc[i-1]; curr=recent.iloc[i]
        if adr_cv>0:
            asl=recent.iloc[max(0,i-adr_base):i]
            if len(asl)>=1:
                radr=(asl['high']-asl['low']).mean()
                if radr>0 and (curr['high']-curr['low'])<adr_cv*radr: continue
        p_row=calc_pivot(base)
        mr={'MR1':(p_row['P']+p_row['R1'])/2,'MR2':(p_row['R1']+p_row['R2'])/2,'MR3':(p_row['R2']+p_row['R3'])/2,
            'MS1':(p_row['S1']+p_row['P'])/2,'MS2':(p_row['S2']+p_row['S1'])/2,'MS3':(p_row['S3']+p_row['S2'])/2}
        H=curr['high'];L=curr['low']
        if H>=p_row['R1']:
            hr1+=1;
            if H>=p_row['R2']:hr1r2+=1
        if H>=p_row['R2']:
            hr2+=1;
            if H>=p_row['R3']:hr2r3+=1
        if L<=p_row['S1']:
            hs1+=1;
            if L<=p_row['S2']:hs1s2+=1
        if L<=p_row['S2']:
            hs2+=1;
            if L<=p_row['S3']:hs2s3+=1
        if H>=mr['MR1']:
            hmr1+=1;
            if H>=mr['MR2']:hmr1mr2+=1
        if H>=mr['MR2']:
            hmr2+=1;
            if H>=mr['MR3']:hmr2mr3+=1
        if L<=mr['MS1']:
            hms1+=1;
            if L<=mr['MS2']:hms1ms2+=1
        if L<=mr['MS2']:
            hms2+=1;
            if L<=mr['MS3']:hms2ms3+=1
    def sp(n,d): return round(n/d*100,1) if d>0 else 0.0
    return {'up_r1r2':sp(hr1r2,hr1),'base_r1r2':hr1,'up_r2r3':sp(hr2r3,hr2),'base_r2r3':hr2,
            'dn_s1s2':sp(hs1s2,hs1),'base_s1s2':hs1,'dn_s2s3':sp(hs2s3,hs2),'base_s2s3':hs2,
            'up_mr1mr2':sp(hmr1mr2,hmr1),'base_mr1mr2':hmr1,'up_mr2mr3':sp(hmr2mr3,hmr2),'base_mr2mr3':hmr2,
            'dn_ms1ms2':sp(hms1ms2,hms1),'base_ms1ms2':hms1,'dn_ms2ms3':sp(hms2ms3,hms2),'base_ms2ms3':hms2}

def calc_step_from_touch_probs(probs):
    def cond(pb,pa): return round((pb/100)/(pa/100)*100,1) if pa>0 else 0.0
    return {'up_r1r2':cond(probs['pR2'],probs['pR1']),'up_r2r3':cond(probs['pR3'],probs['pR2']),
            'up_mr1mr2':cond(probs['pMR2'],probs['pMR1']),'up_mr2mr3':cond(probs['pMR3'],probs['pMR2']),
            'dn_s1s2':cond(probs['pS2'],probs['pS1']),'dn_s2s3':cond(probs['pS3'],probs['pS2']),
            'dn_ms1ms2':cond(probs['pMS2'],probs['pMS1']),'dn_ms2ms3':cond(probs['pMS3'],probs['pMS2'])}

# ═══════════════════════════════════════════════════════
# ★ PROBABILITY MATRIX — Static mode (no cv filter)
# ═══════════════════════════════════════════════════════

def calc_matrix_probs(df_daily, piv, mr_ms, lookback=250):
    """
    Probability Matrix — คำนวณแบบ static ไม่ใช้ cv filter
    ตรงกับ output ของ Matrix system (lookback 250, นับทุกวัน)
    """
    return calc_level_probs(df_daily, piv, mr_ms, lookback=lookback, adr_cv=0, adr_base=5)

def calc_matrix_steps(df_daily, piv, lookback=250):
    """Step Extension แบบ Matrix — conditional probability ไม่ filter"""
    return calc_step_probs(df_daily, piv, lookback=lookback, adr_cv=0, adr_base=5)

def gen_quick_edge(curr_price, d_piv, mr_ms, m_probs, m_steps):
    """
    QUICK EDGE — สรุปสั้น: แม่เหล็กใกล้สุด, เป้าหลัก, continuation
    """
    # หา level ที่ใกล้ราคาปัจจุบันที่สุด (= แม่เหล็ก)
    all_levels = [
        ('MR1', mr_ms['MR1']), ('R1', d_piv['R1']), ('MR2', mr_ms['MR2']),
        ('R2', d_piv['R2']), ('P', d_piv['P']),
        ('MS1', mr_ms['MS1']), ('S1', d_piv['S1']), ('MS2', mr_ms['MS2']),
        ('S2', d_piv['S2']),
    ]
    all_levels.sort(key=lambda x: abs(x[1] - curr_price))
    magnet = all_levels[0][0] if all_levels else 'P'
    magnet2 = all_levels[1][0] if len(all_levels) >= 2 else ''

    # เป้าบน/ล่างหลัก
    up_target = 'R1'
    up_prob = m_probs.get('pR1', 0)
    dn_target = 'S1'
    dn_prob = m_probs.get('pS1', 0)

    # Continuation
    r1r2_cont = m_steps.get('up_r1r2', 0)
    s1s2_cont = m_steps.get('dn_s1s2', 0)

    # Build text
    lines = []
    lines.append(f"• แม่เหล็กใกล้สุด = {magnet} / {magnet2}")
    lines.append(f"• เป้าบนหลัก = {up_target} ({up_prob}%)")
    lines.append(f"• เป้าล่างหลัก = {dn_target} ({dn_prob}%)")
    if r1r2_cont > 0:
        qual = 'ดี' if r1r2_cont > 40 else 'ไม่เด่นมาก' if r1r2_cont > 25 else 'ต่ำ'
        lines.append(f"• หากขึ้นถึง R1 continuation {qual} ({r1r2_cont:.1f}%)")
    if s1s2_cont > 0:
        qual = 'ดี' if s1s2_cont > 40 else 'ดีกว่าเล็กน้อย' if s1s2_cont > 25 else 'ต่ำ'
        lines.append(f"• หากลงถึง S1 continuation {qual} ({s1s2_cont:.1f}%)")

    return lines, magnet, magnet2

def gen_one_line_summary(curr_price, d_piv, p_up, p_down, r1r2_cont, s1s2_cont):
    """
    ONE-LINE SUMMARY — สรุป 1 บรรทัดภาษาไทย
    """
    above_pivot = curr_price > d_piv['P']
    dist_pivot = abs(curr_price - d_piv['P'])
    near_pivot = dist_pivot < (d_piv['R1'] - d_piv['P']) * 0.3

    if p_up > 60 and above_pivot:
        return "ตลาดอยู่เหนือ Pivot — โอกาสขึ้นต่อชัดเจน (" + format(p_up, '.1f') + "%) เป้าถัดไป R1"
    elif p_up > 55 and near_pivot:
        pos = "เหนือ" if above_pivot else "ใต้"
        return "ตลาดอยู่" + pos + " Pivot เล็กน้อย — โอกาสแตะบนมากกว่า แต่โซน Pivot ยังเป็นสนามตัดสินหลัก"
    elif p_down > 60 and not above_pivot:
        return "ตลาดอยู่ใต้ Pivot — แรงกดลงชัดเจน (" + format(p_down, '.1f') + "%) ระวัง S1"
    elif p_down > 55:
        return "ตลาดมีแนวโน้มกดลง (" + format(p_down, '.1f') + "%) — ควรรอสัญญาณ rejection ก่อน BUY"
    elif abs(p_up - p_down) < 8:
        return "ตลาด sideways — Bull/Bear ใกล้เคียง (" + format(p_up, '.1f') + "/" + format(p_down, '.1f') + "%) รอ breakout"
    else:
        bias_txt = "ขึ้น" if p_up > p_down else "ลง"
        return "ตลาดเอียงทาง" + bias_txt + " (" + format(max(p_up, p_down), '.1f') + "%) — รอ confirmation จาก structure"

# ═══════════════════════════════════════════════════════
# ★ FIBONACCI SYSTEM v3 — Multi-Structure · Liquidity Zone · Confluence
# ═══════════════════════════════════════════════════════
# Design Principles:
#   1. ใช้ 3 โครงสร้าง: Major (200 bars) + Intermediate (80 bars) + Minor (30 bars)
#   2. Fibonacci = Liquidity Zone ไม่ใช่เส้น → Golden Zone 0.5-0.705
#   3. ลาก Fib เฉพาะ Impulse Move ที่มี BOS ยืนยัน
#   4. Confluence: Fib + Pivot + ICT (OB, FVG) → ★ Rating
#   5. Multi-TF: H4 + D1 + W1 → ต้อง align ≥2 TF

FIB_RETRACE    = [0.236, 0.382, 0.500, 0.618, 0.705, 0.786]
FIB_EXTENSIONS = [1.000, 1.272, 1.618, 2.618]
GOLDEN_ZONE    = (0.500, 0.705)   # โซนที่ institution สะสม order
DEEP_ZONE      = (0.705, 0.786)   # sniper entry zone

def find_structure_swings(df, lookback, fractal_n=5):
    """
    หา Swing High/Low ด้วย fractal detection — ใช้ body เป็นหลัก (กรอง wick)
    Returns: list of swings [{idx, price, type:'HH'/'HL'/'LH'/'LL', body_price}]
    """
    recent = df.tail(lookback).reset_index(drop=True)
    if len(recent) < fractal_n * 3:
        return [], [], 'N/A', None, None

    f_highs = []
    f_lows = []

    for i in range(fractal_n, len(recent) - fractal_n):
        window = recent.iloc[i - fractal_n:i + fractal_n + 1]
        # Swing High: highest high in window
        if recent['high'].iloc[i] == window['high'].max():
            body_top = max(recent['open'].iloc[i], recent['close'].iloc[i])
            wick_ratio = (recent['high'].iloc[i] - body_top) / max(recent['high'].iloc[i] - recent['low'].iloc[i], 0.01)
            f_highs.append({
                'idx': i, 'price': recent['high'].iloc[i],
                'body_price': body_top,  # ใช้ body ไม่ใช่ wick สำหรับ Fib
                'wick_ratio': round(wick_ratio, 3),
                'time': recent['time'].iloc[i] if 'time' in recent.columns else None,
            })
        # Swing Low
        if recent['low'].iloc[i] == window['low'].min():
            body_bot = min(recent['open'].iloc[i], recent['close'].iloc[i])
            wick_ratio = (body_bot - recent['low'].iloc[i]) / max(recent['high'].iloc[i] - recent['low'].iloc[i], 0.01)
            f_lows.append({
                'idx': i, 'price': recent['low'].iloc[i],
                'body_price': body_bot,
                'wick_ratio': round(wick_ratio, 3),
                'time': recent['time'].iloc[i] if 'time' in recent.columns else None,
            })

    if not f_highs or not f_lows:
        # Fallback
        hi_idx = recent['high'].idxmax()
        lo_idx = recent['low'].idxmin()
        sh = recent['high'].iloc[hi_idx]
        sl_v = recent['low'].iloc[lo_idx]
        d = 'UP' if lo_idx < hi_idx else 'DOWN'
        return f_highs, f_lows, d, sh, sl_v

    # Label HH/HL/LH/LL
    for i in range(1, len(f_highs)):
        f_highs[i]['label'] = 'HH' if f_highs[i]['price'] > f_highs[i-1]['price'] else 'LH'
    if f_highs: f_highs[0]['label'] = 'H'

    for i in range(1, len(f_lows)):
        f_lows[i]['label'] = 'HL' if f_lows[i]['price'] > f_lows[i-1]['price'] else 'LL'
    if f_lows: f_lows[0]['label'] = 'L'

    # Determine direction from last 4 swings
    best_high = max(f_highs, key=lambda x: x['price'])
    best_low = min(f_lows, key=lambda x: x['price'])
    direction = 'UP' if best_low['idx'] < best_high['idx'] else 'DOWN'

    return f_highs, f_lows, direction, best_high['price'], best_low['price']

def find_impulse_move(swings_h, swings_l, direction, min_swings=2):
    """
    หา Impulse Move ที่มี BOS ยืนยัน — ลาก Fib เฉพาะช่วงนี้
    Impulse = swing sequence ที่มี HH+HL (ขาขึ้น) หรือ LL+LH (ขาลง)
    Returns: (impulse_high, impulse_low, is_valid)
    """
    if len(swings_h) < 2 or len(swings_l) < 2:
        if swings_h and swings_l:
            return max(s['price'] for s in swings_h), min(s['price'] for s in swings_l), False
        return None, None, False

    if direction == 'UP':
        # หา HH ล่าสุดที่มี HL ก่อนหน้า = impulse move
        hh_list = [s for s in swings_h if s.get('label') in ['HH', 'H']]
        hl_list = [s for s in swings_l if s.get('label') in ['HL', 'L']]
        if hh_list and hl_list:
            impulse_high = hh_list[-1]['price']
            # หา HL ที่เก่ากว่า HH ล่าสุด = จุดเริ่มต้น impulse
            valid_lows = [s for s in hl_list if s['idx'] < hh_list[-1]['idx']]
            if valid_lows:
                impulse_low = valid_lows[-1]['price']
                return impulse_high, impulse_low, True
        # Fallback
        return max(s['price'] for s in swings_h), min(s['price'] for s in swings_l[-3:]), False
    else:
        ll_list = [s for s in swings_l if s.get('label') in ['LL', 'L']]
        lh_list = [s for s in swings_h if s.get('label') in ['LH', 'H']]
        if ll_list and lh_list:
            impulse_low = ll_list[-1]['price']
            valid_highs = [s for s in lh_list if s['idx'] < ll_list[-1]['idx']]
            if valid_highs:
                impulse_high = valid_highs[-1]['price']
                return impulse_high, impulse_low, True
        return max(s['price'] for s in swings_h[-3:]), min(s['price'] for s in swings_l), False

def calc_fib_zones(swing_high, swing_low, direction):
    """
    คำนวณ Fib เป็น "โซน" ไม่ใช่เส้น
    Returns: list of zones [{ratio, price, zone_high, zone_low, zone_name}]
    """
    if swing_high is None or swing_low is None: return [], []
    rng = swing_high - swing_low
    if rng <= 0: return [], []

    zone_width = rng * 0.015  # ±1.5% of range = zone width

    retrace_zones = []
    for r in FIB_RETRACE:
        if direction == 'UP':
            price = round(swing_high - rng * r, 2)
        else:
            price = round(swing_low + rng * r, 2)

        zone_h = round(price + zone_width, 2)
        zone_l = round(price - zone_width, 2)

        # Zone classification
        if GOLDEN_ZONE[0] <= r <= GOLDEN_ZONE[1]:
            zone_name = 'GOLDEN'
        elif DEEP_ZONE[0] <= r <= DEEP_ZONE[1]:
            zone_name = 'DEEP'
        elif r <= 0.382:
            zone_name = 'SHALLOW'
        else:
            zone_name = 'STANDARD'

        retrace_zones.append({
            'ratio': r, 'label': format(r*100, '.1f') + '%',
            'price': price, 'zone_high': zone_h, 'zone_low': zone_l,
            'zone_name': zone_name, 'type': 'Retrace',
        })

    ext_zones = []
    for r in FIB_EXTENSIONS:
        if direction == 'UP':
            price = round(swing_low + rng * r, 2)
        else:
            price = round(swing_high - rng * r, 2)
        ext_zones.append({
            'ratio': r, 'label': format(r*100, '.1f') + '%',
            'price': price, 'zone_high': round(price + zone_width, 2),
            'zone_low': round(price - zone_width, 2),
            'zone_name': 'EXTENSION', 'type': 'Extend',
        })

    return retrace_zones, ext_zones

def calc_fib_touch_prob(df_daily, zones, direction, swing_high, swing_low,
                        lookback=250, adr_cv=1.0, adr_base=5):
    """Touch Probability สำหรับ Fib zones"""
    if not zones: return {}
    recent = df_daily.tail(lookback + adr_base + 1).reset_index(drop=True)
    n = len(recent)
    si = max(adr_base, n - lookback)
    cnt = {z['label']: 0 for z in zones}
    eligible = 0
    for i in range(si, n):
        curr = recent.iloc[i]
        if adr_cv > 0:
            asl = recent.iloc[max(0, i - adr_base):i]
            if len(asl) >= 1:
                radr = (asl['high'] - asl['low']).mean()
                if radr > 0 and (curr['high'] - curr['low']) < adr_cv * radr:
                    continue
        eligible += 1
        H = curr['high']; L = curr['low']
        for z in zones:
            # Touch = price entered the zone
            if L <= z['zone_high'] and H >= z['zone_low']:
                cnt[z['label']] += 1
    if eligible == 0: return {z['label']: 0 for z in zones}
    return {k: int(round(v / eligible * 100)) for k, v in cnt.items()}

def build_stable_fib_table(df_d, df_w, df_d_prob, d_piv, mr_ms,
                           lookback=250, adr_cv=1.0, adr_base=5, cz_thr=6.0):
    """
    ★ MASTER FUNCTION v3: Multi-Structure Fibonacci

    3 Structures:
      Major:   D1 200 bars, fractal_n=7 → ดูเทรนด์ใหญ่
      Inter:   D1 80 bars, fractal_n=5  → หาจังหวะพักตัว
      Minor:   D1 30 bars, fractal_n=3  → หาจุดเข้า

    + W1 structure สำหรับ confluence

    Output: list of levels with confluence rating ★-★★★★
    """
    # ═══ Structure 1: MAJOR (D1 200 bars) — Trend Bias ═══
    mj_sh, mj_sl, mj_dir, mj_high, mj_low = find_structure_swings(df_d, lookback=200, fractal_n=7)
    mj_imp_h, mj_imp_l, mj_valid = find_impulse_move(mj_sh, mj_sl, mj_dir)
    mj_ret, mj_ext = calc_fib_zones(mj_imp_h, mj_imp_l, mj_dir)

    # ═══ Structure 2: INTERMEDIATE (D1 80 bars) — Retracement Zone ═══
    it_sh, it_sl, it_dir, it_high, it_low = find_structure_swings(df_d, lookback=80, fractal_n=5)
    it_imp_h, it_imp_l, it_valid = find_impulse_move(it_sh, it_sl, it_dir)
    it_ret, it_ext = calc_fib_zones(it_imp_h, it_imp_l, it_dir)

    # ═══ Structure 3: MINOR (D1 30 bars) — Entry Zone ═══
    mn_sh, mn_sl, mn_dir, mn_high, mn_low = find_structure_swings(df_d, lookback=30, fractal_n=3)
    mn_imp_h, mn_imp_l, mn_valid = find_impulse_move(mn_sh, mn_sl, mn_dir)
    mn_ret, mn_ext = calc_fib_zones(mn_imp_h, mn_imp_l, mn_dir)

    # ═══ W1 Structure — Higher TF Confluence ═══
    w1_sh, w1_sl, w1_dir, w1_high, w1_low = find_structure_swings(df_w, lookback=30, fractal_n=3) if df_w is not None and len(df_w) >= 15 else ([], [], 'N/A', None, None)
    w1_imp_h, w1_imp_l, w1_valid = find_impulse_move(w1_sh, w1_sl, w1_dir) if w1_high else (None, None, False)
    w1_ret, w1_ext = calc_fib_zones(w1_imp_h, w1_imp_l, w1_dir)

    # ═══ Touch Probability ═══
    all_zones = mj_ret + it_ret + mn_ret
    probs = calc_fib_touch_prob(df_d_prob, all_zones, mj_dir, mj_high, mj_low,
                                 lookback, adr_cv, adr_base) if mj_high else {}

    # ═══ Pivot levels for confluence ═══
    pivot_levels = {}
    pivot_levels.update(d_piv)
    pivot_levels.update(mr_ms)

    # ═══ Build Unified Level Table ═══
    # Each level gets a confidence score based on:
    #   +1 per structure that confirms (Major/Inter/Minor/W1) → max 4
    #   +1 if matches a Pivot/MR/MS level
    #   +1 if in Golden Zone (0.5-0.705)

    unified = []

    def register_zones(zones, struct_name, valid_impulse):
        for z in zones:
            z['struct'] = struct_name
            z['impulse_valid'] = valid_impulse
            z['prob'] = probs.get(z['label'], 0)
            # Pivot confluence
            z['piv_match'] = None
            for pk, pv in pivot_levels.items():
                if z['zone_low'] - cz_thr <= pv <= z['zone_high'] + cz_thr:
                    z['piv_match'] = pk
                    break
            unified.append(z)

    register_zones(mj_ret, 'MAJOR', mj_valid)
    register_zones(it_ret, 'INTER', it_valid)
    register_zones(mn_ret, 'MINOR', mn_valid)
    register_zones(w1_ret, 'W1', w1_valid)
    register_zones(mj_ext, 'MAJOR', mj_valid)
    register_zones(it_ext, 'INTER', it_valid)

    # ═══ Cross-Structure Confluence ═══
    # Group levels by price proximity → ถ้าหลาย structure ชี้ราคาเดียวกัน = strong
    merged = []
    used = set()

    for i, lv in enumerate(unified):
        if i in used: continue
        cluster = [lv]
        sources = {lv['struct']}
        for j, lv2 in enumerate(unified):
            if j <= i or j in used: continue
            if abs(lv['price'] - lv2['price']) <= cz_thr:
                cluster.append(lv2)
                sources.add(lv2['struct'])
                used.add(j)
        used.add(i)

        # Calculate confluence stars
        stars = len(sources)  # 1-4 structures
        if lv.get('piv_match'): stars += 1
        if lv.get('zone_name') == 'GOLDEN': stars += 1
        if lv.get('impulse_valid'): stars = min(stars + 1, 6)
        stars = min(stars, 5)  # cap at 5

        # Average price from cluster
        avg_price = round(sum(c['price'] for c in cluster) / len(cluster), 2)
        best_prob = max(c.get('prob', 0) for c in cluster)
        zone_w = max(c['zone_high'] for c in cluster) - min(c['zone_low'] for c in cluster)

        merged.append({
            'label': lv['label'], 'ratio': lv['ratio'], 'price': avg_price,
            'type': lv['type'], 'prob': best_prob,
            'zone_name': lv.get('zone_name', ''),
            'zone_high': round(avg_price + zone_w/2, 2),
            'zone_low': round(avg_price - zone_w/2, 2),
            'sources': sorted(sources), 'stars': stars,
            'piv_match': lv.get('piv_match'),
            'impulse_valid': any(c.get('impulse_valid') for c in cluster),
            'struct_count': len(sources),
        })

    # Sort: stars desc → prob desc → price
    merged.sort(key=lambda x: (-x['stars'], -x['prob']))

    # Swing info for display
    swing_info = {
        'd1': {'high': mj_high, 'low': mj_low, 'dir': mj_dir},
        'w1': {'high': w1_high, 'low': w1_low, 'dir': w1_dir},
        'structures': {
            'major': {'high': mj_imp_h, 'low': mj_imp_l, 'dir': mj_dir, 'valid': mj_valid, 'bars': 200},
            'inter': {'high': it_imp_h, 'low': it_imp_l, 'dir': it_dir, 'valid': it_valid, 'bars': 80},
            'minor': {'high': mn_imp_h, 'low': mn_imp_l, 'dir': mn_dir, 'valid': mn_valid, 'bars': 30},
        },
        'trend_align': mj_dir == it_dir == mn_dir,  # True = ทุก structure เห็นตรงกัน
    }

    return merged, swing_info

def detect_trend(df, n=20):
    """Legacy wrapper — calls detect_market_structure and returns simple format"""
    ms = detect_market_structure(df, n)
    return ms['trend'], ms['pattern']

def detect_market_structure(df, n=20):
    """
    ★ Full Market Structure Analysis (Institutional Grade)

    Returns dict with:
    - trend: UP / DOWN / CHOP / NEUTRAL
    - pattern: HH/HL, LL/LH, etc.
    - swing_map: all recent swing points with labels
    - bos_count: consecutive BOS in current direction
    - choch: Change of Character detected?
    - phase: IMPULSE / CORRECTION / RANGING
    - strength: 0-100 trend strength score
    - structure_text: human-readable summary

    Logic:
    1. Find all swing H/L via fractal
    2. Label each swing: HH, HL, LH, LL relative to previous
    3. Count consecutive same-direction BOS
    4. Detect CHoCH = first opposite BOS after a series
    5. Phase = Impulse if last move is BOS direction, Correction if retracing
    6. Strength = weighted score of BOS count + swing consistency + momentum
    """
    lookback = min(n * 5, len(df))
    recent = df.tail(lookback).reset_index(drop=True)

    # ── Find Swing Points ──
    highs = []
    lows = []
    for i in range(n, len(recent) - n):
        wh = recent['high'].iloc[i-n:i+n+1].values
        if recent['high'].iloc[i] == max(wh):
            highs.append({'idx': i, 'price': recent['high'].iloc[i],
                          'time': recent['time'].iloc[i] if 'time' in recent.columns else None})
        wl = recent['low'].iloc[i-n:i+n+1].values
        if recent['low'].iloc[i] == min(wl):
            lows.append({'idx': i, 'price': recent['low'].iloc[i],
                          'time': recent['time'].iloc[i] if 'time' in recent.columns else None})

    result = {
        'trend': 'NEUTRAL', 'pattern': 'N/A',
        'swing_highs': highs, 'swing_lows': lows,
        'swing_map': [],       # labeled swings in order
        'bos_count': 0,        # consecutive BOS same direction
        'bos_dir': 'NONE',     # BULL or BEAR
        'choch': False,        # Change of Character detected
        'choch_price': 0,
        'phase': 'RANGING',    # IMPULSE / CORRECTION / RANGING
        'strength': 0,         # 0-100
        'structure_text': 'Insufficient data',
    }

    if len(highs) < 2 or len(lows) < 2:
        return result

    # ── Label Each Swing ──
    # Highs: HH (higher high) or LH (lower high)
    h_labels = []
    for i in range(len(highs)):
        if i == 0:
            h_labels.append({'type': 'H', 'label': 'H', 'price': highs[i]['price'], 'idx': highs[i]['idx']})
        else:
            if highs[i]['price'] > highs[i-1]['price']:
                h_labels.append({'type': 'H', 'label': 'HH', 'price': highs[i]['price'], 'idx': highs[i]['idx']})
            elif highs[i]['price'] < highs[i-1]['price']:
                h_labels.append({'type': 'H', 'label': 'LH', 'price': highs[i]['price'], 'idx': highs[i]['idx']})
            else:
                h_labels.append({'type': 'H', 'label': 'EH', 'price': highs[i]['price'], 'idx': highs[i]['idx']})

    l_labels = []
    for i in range(len(lows)):
        if i == 0:
            l_labels.append({'type': 'L', 'label': 'L', 'price': lows[i]['price'], 'idx': lows[i]['idx']})
        else:
            if lows[i]['price'] > lows[i-1]['price']:
                l_labels.append({'type': 'L', 'label': 'HL', 'price': lows[i]['price'], 'idx': lows[i]['idx']})
            elif lows[i]['price'] < lows[i-1]['price']:
                l_labels.append({'type': 'L', 'label': 'LL', 'price': lows[i]['price'], 'idx': lows[i]['idx']})
            else:
                l_labels.append({'type': 'L', 'label': 'EL', 'price': lows[i]['price'], 'idx': lows[i]['idx']})

    # Merge and sort by idx
    swing_map = sorted(h_labels + l_labels, key=lambda x: x['idx'])
    result['swing_map'] = swing_map[-8:]  # keep last 8 swings

    # ── Trend from last 2 swings ──
    last_h = h_labels[-1] if h_labels else None
    prev_h = h_labels[-2] if len(h_labels) >= 2 else None
    last_l = l_labels[-1] if l_labels else None
    prev_l = l_labels[-2] if len(l_labels) >= 2 else None

    hh = last_h and prev_h and last_h['price'] > prev_h['price']
    lh = last_h and prev_h and last_h['price'] < prev_h['price']
    hl = last_l and prev_l and last_l['price'] > prev_l['price']
    ll = last_l and prev_l and last_l['price'] < prev_l['price']

    if hh and hl:
        result['trend'] = 'UP'
        result['pattern'] = 'HH/HL'
    elif ll and lh:
        result['trend'] = 'DOWN'
        result['pattern'] = 'LL/LH'
    elif hh and ll:
        result['trend'] = 'CHOP'
        result['pattern'] = 'HH/LL (Expanding)'
    elif lh and hl:
        result['trend'] = 'CHOP'
        result['pattern'] = 'LH/HL (Contracting)'
    else:
        result['trend'] = 'NEUTRAL'
        result['pattern'] = 'N/A'

    # ── Count Consecutive BOS ──
    # Bullish BOS = HH (each HH is a break of previous swing high)
    bull_bos = sum(1 for h in h_labels[-6:] if h['label'] == 'HH')
    bear_bos = sum(1 for l in l_labels[-6:] if l['label'] == 'LL')
    if bull_bos >= bear_bos:
        result['bos_count'] = bull_bos
        result['bos_dir'] = 'BULL'
    else:
        result['bos_count'] = bear_bos
        result['bos_dir'] = 'BEAR'

    # ── CHoCH Detection ──
    # CHoCH = first opposite swing label after a series of same direction
    # e.g., HH→HH→HH→LH = CHoCH bearish (first LH after bull run)
    if len(h_labels) >= 3:
        if h_labels[-1]['label'] == 'LH' and h_labels[-2]['label'] == 'HH':
            result['choch'] = True
            result['choch_price'] = h_labels[-1]['price']
    if len(l_labels) >= 3 and not result['choch']:
        if l_labels[-1]['label'] == 'HL' and l_labels[-2]['label'] == 'LL':
            result['choch'] = True
            result['choch_price'] = l_labels[-1]['price']

    # ── Phase Detection ──
    # IMPULSE: price moving in BOS direction + recent candles confirm
    # CORRECTION: price retracing against BOS direction
    # RANGING: no clear BOS or mixed
    curr_price = recent['close'].iloc[-1]
    if result['bos_count'] >= 2:
        if result['bos_dir'] == 'BULL':
            # In uptrend: impulse if price near highs, correction if pulling back
            last_sh = highs[-1]['price'] if highs else curr_price
            last_sl = lows[-1]['price'] if lows else curr_price
            mid = (last_sh + last_sl) / 2
            if curr_price > mid:
                result['phase'] = 'IMPULSE'
            else:
                result['phase'] = 'CORRECTION'
        else:
            last_sh = highs[-1]['price'] if highs else curr_price
            last_sl = lows[-1]['price'] if lows else curr_price
            mid = (last_sh + last_sl) / 2
            if curr_price < mid:
                result['phase'] = 'IMPULSE'
            else:
                result['phase'] = 'CORRECTION'
    else:
        result['phase'] = 'RANGING'

    # ── Strength Score (0-100) ──
    # Components:
    # BOS count (max 5 = 40pts)
    # Swing consistency (all HH+HL or LL+LH = 30pts)
    # No CHoCH = 15pts
    # Phase = Impulse = 15pts
    strength = 0
    strength += min(result['bos_count'], 5) * 8          # 0-40
    hh_count = sum(1 for h in h_labels[-4:] if h['label'] == 'HH')
    hl_count = sum(1 for l in l_labels[-4:] if l['label'] == 'HL')
    ll_count = sum(1 for l in l_labels[-4:] if l['label'] == 'LL')
    lh_count = sum(1 for h in h_labels[-4:] if h['label'] == 'LH')
    if result['trend'] == 'UP':
        consistency = (hh_count + hl_count) / max(len(h_labels[-4:]) + len(l_labels[-4:]), 1)
    elif result['trend'] == 'DOWN':
        consistency = (ll_count + lh_count) / max(len(h_labels[-4:]) + len(l_labels[-4:]), 1)
    else:
        consistency = 0
    strength += int(consistency * 30)                      # 0-30
    if not result['choch']:
        strength += 15                                     # 0-15
    if result['phase'] == 'IMPULSE':
        strength += 15                                     # 0-15
    result['strength'] = min(100, strength)

    # ── Structure Text ──
    s_label = 'STRONG' if result['strength'] >= 60 else 'MODERATE' if result['strength'] >= 35 else 'WEAK'
    choch_txt = ' ⚠️CHoCH@' + format(result['choch_price'], '.2f') if result['choch'] else ''
    result['structure_text'] = (
        result['trend'] + ' (' + result['pattern'] + ') '
        + str(result['bos_count']) + ' BOS '
        + result['phase'] + ' '
        + s_label + ' [' + str(result['strength']) + '/100]'
        + choch_txt
    )

    return result

def mtf_trend(symbol):
    """Multi-TF market structure analysis"""
    tfs = {'M15': (mt5.TIMEFRAME_M15, 8), 'M30': (mt5.TIMEFRAME_M30, 8),
           'H1': (mt5.TIMEFRAME_H1, 12), 'H2': (mt5.TIMEFRAME_H2, 12), 'H4': (mt5.TIMEFRAME_H4, 15)}
    result = {}
    for name, (tf, order) in tfs.items():
        rates = mt5.copy_rates_from_pos(symbol, tf, 0, max(200, order * 6))
        if rates is not None and len(rates) >= order * 4:
            df_tf = pd.DataFrame(rates)
            df_tf['time'] = pd.to_datetime(df_tf['time'], unit='s')
            ms = detect_market_structure(df_tf, n=order)
            result[name] = ms['trend']
        else:
            result[name] = 'N/A'
    return result

# ═══════════════════════════════════════════════════════
# ★ ICT ZONES — FVG / IFVG / Order Block / Demand-Supply
# ═══════════════════════════════════════════════════════

def ict_detect_fvg(df, scan_bars=50):
    """
    Fair Value Gap: gap ระหว่าง candle[i] กับ candle[i+2]
    Bullish FVG: candle[i+2].low > candle[i].high (gap up → price should fill down)
    Bearish FVG: candle[i+2].high < candle[i].low (gap down → price should fill up)

    Returns list of FVGs sorted by distance to current price (nearest first)
    """
    if len(df) < 5: return []
    results = []
    curr = df.iloc[-1]['close']
    scan = min(scan_bars, len(df) - 3)

    for i in range(len(df) - scan, len(df) - 2):
        c1 = df.iloc[i]
        c3 = df.iloc[i + 2]

        # Bullish FVG
        if c3['low'] > c1['high']:
            top = round(c3['low'], 2)
            bot = round(c1['high'], 2)
            mid = (top + bot) / 2
            # Check if filled
            filled = False
            for j in range(i + 3, min(i + 20, len(df))):
                if df.iloc[j]['low'] <= bot:
                    filled = True; break
            results.append({
                'dir': 'BULL', 'top': top, 'bot': bot, 'mid': mid,
                'filled': filled, 'type': 'IFVG' if filled else 'FVG',
                'dist': round(abs(curr - mid), 2),
                'idx': i, 'time': df.iloc[i]['time'] if 'time' in df.columns else None,
                'detail': ('IFVG' if filled else 'FVG') + ' Bull ' + str(bot) + '-' + str(top),
            })

        # Bearish FVG
        if c3['high'] < c1['low']:
            top = round(c1['low'], 2)
            bot = round(c3['high'], 2)
            mid = (top + bot) / 2
            filled = False
            for j in range(i + 3, min(i + 20, len(df))):
                if df.iloc[j]['high'] >= top:
                    filled = True; break
            results.append({
                'dir': 'BEAR', 'top': top, 'bot': bot, 'mid': mid,
                'filled': filled, 'type': 'IFVG' if filled else 'FVG',
                'dist': round(abs(curr - mid), 2),
                'idx': i, 'time': df.iloc[i]['time'] if 'time' in df.columns else None,
                'detail': ('IFVG' if filled else 'FVG') + ' Bear ' + str(bot) + '-' + str(top),
            })

    results.sort(key=lambda x: x['dist'])
    return results

def ict_detect_ob(df, scan_bars=40):
    """
    Order Block: แท่งเทียนฝั่งตรงข้ามสุดท้ายก่อน impulse move
    Bullish OB: last bearish candle → strong bullish expansion (body > 1.5× avg)
    Bearish OB: last bullish candle → strong bearish expansion

    Returns list sorted by distance to current price
    """
    if len(df) < 10: return []
    results = []
    curr = df.iloc[-1]['close']
    avg_body = (df['close'] - df['open']).abs().iloc[-50:].mean()
    if avg_body <= 0: return []

    scan = min(scan_bars, len(df) - 2)

    for i in range(len(df) - scan, len(df) - 1):
        bar = df.iloc[i]
        nxt = df.iloc[i + 1]
        impulse = abs(nxt['close'] - nxt['open'])
        if impulse < avg_body * 1.5: continue

        # Bullish OB: bearish candle → bullish impulse
        if nxt['close'] > nxt['open'] and bar['close'] < bar['open']:
            ob_h = round(max(bar['open'], bar['close']), 2)
            ob_l = round(min(bar['open'], bar['close']), 2)
            mid = (ob_h + ob_l) / 2
            # Mitigated? price came back and closed below OB
            mitigated = False
            for j in range(i + 2, min(i + 30, len(df))):
                if df.iloc[j]['close'] < ob_l:
                    mitigated = True; break
            results.append({
                'dir': 'BULL', 'high': ob_h, 'low': ob_l, 'mid': mid,
                'mitigated': mitigated, 'dist': round(abs(curr - mid), 2),
                'idx': i, 'time': bar['time'] if 'time' in df.columns else None,
                'detail': 'Bull OB ' + str(ob_l) + '-' + str(ob_h) + (' [mitigated]' if mitigated else ' [fresh]'),
            })

        # Bearish OB
        if nxt['close'] < nxt['open'] and bar['close'] > bar['open']:
            ob_h = round(max(bar['open'], bar['close']), 2)
            ob_l = round(min(bar['open'], bar['close']), 2)
            mid = (ob_h + ob_l) / 2
            mitigated = False
            for j in range(i + 2, min(i + 30, len(df))):
                if df.iloc[j]['close'] > ob_h:
                    mitigated = True; break
            results.append({
                'dir': 'BEAR', 'high': ob_h, 'low': ob_l, 'mid': mid,
                'mitigated': mitigated, 'dist': round(abs(curr - mid), 2),
                'idx': i, 'time': bar['time'] if 'time' in df.columns else None,
                'detail': 'Bear OB ' + str(ob_l) + '-' + str(ob_h) + (' [mitigated]' if mitigated else ' [fresh]'),
            })

    results.sort(key=lambda x: x['dist'])
    return results

def ict_detect_demand_supply(df, ms_result, scan_bars=50):
    """
    Demand Zone: origin of last bullish BOS expansion
    Supply Zone: origin of last bearish BOS expansion

    Uses market structure to find BOS, then traces back to origin candle(s)
    Returns list of zones sorted by distance
    """
    if len(df) < 20: return []
    results = []
    curr = df.iloc[-1]['close']

    # Use swing points from market structure
    s_highs = ms_result.get('swing_highs', [])
    s_lows = ms_result.get('swing_lows', [])

    # Find recent BOS points
    bos_bull = []
    for i in range(1, len(s_highs)):
        if s_highs[i]['price'] > s_highs[i-1]['price']:
            bos_bull.append(s_highs[i])
    bos_bear = []
    for i in range(1, len(s_lows)):
        if s_lows[i]['price'] < s_lows[i-1]['price']:
            bos_bear.append(s_lows[i])

    # Demand zones from bullish BOS
    for bos in bos_bull[-4:]:
        bos_idx = bos['idx']
        for k in range(bos_idx + 1, min(bos_idx + 12, len(df))):
            if df.iloc[k]['close'] < df.iloc[k]['open']:  # bearish candle = origin
                z_h = round(max(df.iloc[k]['open'], df.iloc[k]['close']), 2)
                z_l = round(min(df.iloc[k]['open'], df.iloc[k]['close']), 2)
                if z_h - z_l < 0.5: continue
                mid = (z_h + z_l) / 2
                # Mitigate check
                mitigated = False
                for j in range(k - 1, max(0, k - 30), -1):
                    if df.iloc[j]['close'] < z_l - (z_h - z_l) * 0.3:
                        mitigated = True; break
                if not mitigated:
                    results.append({
                        'type': 'DEMAND', 'dir': 'BULL', 'high': z_h, 'low': z_l,
                        'mid': mid, 'dist': round(abs(curr - mid), 2),
                        'mitigated': False, 'idx': k,
                        'time': df.iloc[k]['time'] if 'time' in df.columns else None,
                        'detail': 'Demand ' + str(z_l) + '-' + str(z_h) + ' [fresh]',
                    })
                break

    # Supply zones from bearish BOS
    for bos in bos_bear[-4:]:
        bos_idx = bos['idx']
        for k in range(bos_idx + 1, min(bos_idx + 12, len(df))):
            if df.iloc[k]['close'] > df.iloc[k]['open']:  # bullish candle = origin
                z_h = round(max(df.iloc[k]['open'], df.iloc[k]['close']), 2)
                z_l = round(min(df.iloc[k]['open'], df.iloc[k]['close']), 2)
                if z_h - z_l < 0.5: continue
                mid = (z_h + z_l) / 2
                mitigated = False
                for j in range(k - 1, max(0, k - 30), -1):
                    if df.iloc[j]['close'] > z_h + (z_h - z_l) * 0.3:
                        mitigated = True; break
                if not mitigated:
                    results.append({
                        'type': 'SUPPLY', 'dir': 'BEAR', 'high': z_h, 'low': z_l,
                        'mid': mid, 'dist': round(abs(curr - mid), 2),
                        'mitigated': False, 'idx': k,
                        'time': df.iloc[k]['time'] if 'time' in df.columns else None,
                        'detail': 'Supply ' + str(z_l) + '-' + str(z_h) + ' [fresh]',
                    })
                break

    results.sort(key=lambda x: x['dist'])
    return results

def ict_find_confluence(zones, d_piv, mr_ms, fib_levels, threshold=15):
    """
    หา zone ที่ซ้อนกับ Pivot/Fib levels (confluence)
    threshold = ระยะ pts ที่ถือว่า "ซ้อนกัน"
    """
    ref_levels = []
    for k, v in d_piv.items():
        ref_levels.append((k, v))
    for k, v in mr_ms.items():
        ref_levels.append((k, v))
    for lv in fib_levels:
        if lv.get('stars', 0) >= 2:
            ref_levels.append(('Fib ' + lv['label'], lv['price']))

    for z in zones:
        matches = []
        z_lo = z.get('low', z.get('bot', 0))
        z_hi = z.get('high', z.get('top', 0))
        for name, price in ref_levels:
            if z_lo - threshold <= price <= z_hi + threshold:
                matches.append(name)
        z['confluence'] = matches
        z['conf_count'] = len(matches)
    return zones

def ict_detect_liquidity_levels(df, ms_result, scan_bars=80, eq_threshold=0.15):
    """
    ★ Liquidity Level Map — ICT Core Concept

    Identifies WHERE stop losses cluster (= where Smart Money will target):

    1. Buy-Side Liquidity (BSL): above swing highs → Buy stops cluster here
       Smart Money pushes price UP to grab these stops, then reverses DOWN

    2. Sell-Side Liquidity (SSL): below swing lows → Sell stops cluster here
       Smart Money pushes price DOWN to grab these stops, then reverses UP

    3. Equal Highs (EQH): 2+ swing highs at similar price (within eq_threshold %)
       = STRONG liquidity pool (many stops at same level)

    4. Equal Lows (EQL): 2+ swing lows at similar price
       = STRONG liquidity pool

    5. Relative Liquidity: higher TF swing = more liquidity = higher priority target

    Returns:
       bsl: list of buy-side liquidity levels (above price)
       ssl: list of sell-side liquidity levels (below price)
       eqh: list of equal highs clusters
       eql: list of equal lows clusters
    """
    if len(df) < 20:
        return {'bsl': [], 'ssl': [], 'eqh': [], 'eql': []}

    curr = df.iloc[-1]['close']

    # Get swing points
    s_highs = ms_result.get('swing_highs', [])
    s_lows = ms_result.get('swing_lows', [])

    # ── BSL: each swing high = buy-side liquidity above it ──
    bsl = []
    for sh in s_highs:
        if sh['price'] > curr:  # above current price = target for sweep
            bsl.append({
                'price': round(sh['price'], 2),
                'type': 'BSL',
                'dist': round(sh['price'] - curr, 2),
                'strength': 'NORMAL',
                'detail': 'BSL ' + format(sh['price'], '.2f'),
            })

    # ── SSL: each swing low = sell-side liquidity below it ──
    ssl = []
    for sl in s_lows:
        if sl['price'] < curr:  # below current price
            ssl.append({
                'price': round(sl['price'], 2),
                'type': 'SSL',
                'dist': round(curr - sl['price'], 2),
                'strength': 'NORMAL',
                'detail': 'SSL ' + format(sl['price'], '.2f'),
            })

    # ── EQH: cluster of swing highs at similar price ──
    eqh = []
    used_h = set()
    for i in range(len(s_highs)):
        if i in used_h: continue
        cluster = [s_highs[i]]
        for j in range(i + 1, len(s_highs)):
            if j in used_h: continue
            pct_diff = abs(s_highs[i]['price'] - s_highs[j]['price']) / s_highs[i]['price'] * 100
            if pct_diff <= eq_threshold:
                cluster.append(s_highs[j])
                used_h.add(j)
        if len(cluster) >= 2:
            avg_price = round(sum(c['price'] for c in cluster) / len(cluster), 2)
            eqh.append({
                'price': avg_price,
                'type': 'EQH',
                'count': len(cluster),
                'dist': round(abs(curr - avg_price), 2),
                'strength': 'STRONG' if len(cluster) >= 3 else 'MODERATE',
                'detail': 'EQH ×' + str(len(cluster)) + ' @' + format(avg_price, '.2f'),
            })
            # Upgrade BSL entries that match this cluster
            for b in bsl:
                if abs(b['price'] - avg_price) <= avg_price * eq_threshold / 100:
                    b['strength'] = 'STRONG (EQH ×' + str(len(cluster)) + ')'
        used_h.add(i)

    # ── EQL: cluster of swing lows at similar price ──
    eql = []
    used_l = set()
    for i in range(len(s_lows)):
        if i in used_l: continue
        cluster = [s_lows[i]]
        for j in range(i + 1, len(s_lows)):
            if j in used_l: continue
            pct_diff = abs(s_lows[i]['price'] - s_lows[j]['price']) / s_lows[i]['price'] * 100
            if pct_diff <= eq_threshold:
                cluster.append(s_lows[j])
                used_l.add(j)
        if len(cluster) >= 2:
            avg_price = round(sum(c['price'] for c in cluster) / len(cluster), 2)
            eql.append({
                'price': avg_price,
                'type': 'EQL',
                'count': len(cluster),
                'dist': round(abs(curr - avg_price), 2),
                'strength': 'STRONG' if len(cluster) >= 3 else 'MODERATE',
                'detail': 'EQL ×' + str(len(cluster)) + ' @' + format(avg_price, '.2f'),
            })
            for s in ssl:
                if abs(s['price'] - avg_price) <= avg_price * eq_threshold / 100:
                    s['strength'] = 'STRONG (EQL ×' + str(len(cluster)) + ')'
        used_l.add(i)

    # Sort by distance (nearest first)
    bsl.sort(key=lambda x: x['dist'])
    ssl.sort(key=lambda x: x['dist'])
    eqh.sort(key=lambda x: x['dist'])
    eql.sort(key=lambda x: x['dist'])

    return {'bsl': bsl[:6], 'ssl': ssl[:6], 'eqh': eqh[:4], 'eql': eql[:4]}


def ict_scan_all(df_h4, df_d, ms_h4, d_piv, mr_ms, fib_levels, curr_price, adr, vol_scale=1.0):
    """
    Full ICT scan: FVG + IFVG + OB + Demand/Supply on H4 + D1
    vol_scale: Volatility regime scale factor (1.0=normal, 2.0=extreme)
    """
    result = {'fvg': [], 'ifvg': [], 'ob': [], 'demand': [], 'supply': [], 'all_near': []}

    # H4 scan
    h4_fvg = ict_detect_fvg(df_h4, scan_bars=60)
    h4_ob = ict_detect_ob(df_h4, scan_bars=50)
    h4_ds = ict_detect_demand_supply(df_h4, ms_h4, scan_bars=60)

    # D1 scan (fewer bars, bigger zones)
    if df_d is not None and len(df_d) >= 30:
        ms_d1 = detect_market_structure(df_d, n=10)
        d1_fvg = ict_detect_fvg(df_d, scan_bars=30)
        d1_ob = ict_detect_ob(df_d, scan_bars=25)
        d1_ds = ict_detect_demand_supply(df_d, ms_d1, scan_bars=30)
        # Tag D1 zones
        for z in d1_fvg: z['tf'] = 'D1'
        for z in d1_ob: z['tf'] = 'D1'
        for z in d1_ds: z['tf'] = 'D1'
    else:
        d1_fvg = d1_ob = d1_ds = []

    # Tag H4 zones
    for z in h4_fvg: z['tf'] = 'H4'
    for z in h4_ob: z['tf'] = 'H4'
    for z in h4_ds: z['tf'] = 'H4'

    # Categorize
    all_fvg = h4_fvg + d1_fvg
    for f in all_fvg:
        if f['filled']:
            result['ifvg'].append(f)
        else:
            result['fvg'].append(f)

    result['ob'] = [o for o in (h4_ob + d1_ob) if not o.get('mitigated', True)]
    for ds in (h4_ds + d1_ds):
        if ds['type'] == 'DEMAND':
            result['demand'].append(ds)
        else:
            result['supply'].append(ds)

    # Filter: zones within adaptive distance (scaled by volatility regime)
    max_dist = adr * 2 * vol_scale if adr > 0 else 500
    all_zones = result['fvg'] + result['ifvg'] + result['ob'] + result['demand'] + result['supply']
    near = [z for z in all_zones if z['dist'] <= max_dist]

    # Confluence scoring with adaptive threshold
    conf_threshold = int(15 * vol_scale)  # wider match in high volatility
    near = ict_find_confluence(near, d_piv, mr_ms, fib_levels, threshold=conf_threshold)
    near.sort(key=lambda x: (-x['conf_count'], x['dist']))
    result['all_near'] = near[:12]  # top 12 nearest

    # ★ Liquidity Levels (H4 + D1)
    h4_liq = ict_detect_liquidity_levels(df_h4, ms_h4)
    result['liquidity'] = h4_liq
    if df_d is not None and len(df_d) >= 30:
        ms_d1_liq = detect_market_structure(df_d, n=10) if 'ms_d1' not in dir() else ms_d1
        d1_liq = ict_detect_liquidity_levels(df_d, ms_d1_liq)
        # Merge D1 liquidity (higher priority)
        for b in d1_liq['bsl']:
            b['tf'] = 'D1'; b['strength'] = b.get('strength', '') + ' (D1)'
        for s in d1_liq['ssl']:
            s['tf'] = 'D1'; s['strength'] = s.get('strength', '') + ' (D1)'
        result['liquidity']['bsl'] = sorted(
            h4_liq['bsl'] + d1_liq['bsl'], key=lambda x: x['dist'])[:8]
        result['liquidity']['ssl'] = sorted(
            h4_liq['ssl'] + d1_liq['ssl'], key=lambda x: x['dist'])[:8]
        result['liquidity']['eqh'] = sorted(
            h4_liq['eqh'] + d1_liq['eqh'], key=lambda x: x['dist'])[:6]
        result['liquidity']['eql'] = sorted(
            h4_liq['eql'] + d1_liq['eql'], key=lambda x: x['dist'])[:6]

    return result


# ═══════════════════════════════════════════════════════
# ★ VRVP — Volume Range Visible Profile
# ═══════════════════════════════════════════════════════

def calc_vrvp(df, bins=24):
    """
    Volume Range Visible Profile (VRVP)

    คำนวณ volume distribution ตาม price level:
    - แบ่ง price range เป็น bins
    - นับ volume ที่เกิดในแต่ละ bin
    - แยก buy volume (close > open) vs sell volume (close < open)
    - หา POC (Point of Control) = bin ที่มี volume สูงสุด
    - หา Value Area (70% of total volume) = VA High / VA Low
    - หา HVN (High Volume Node) / LVN (Low Volume Node)

    Returns dict:
      bins: list of {price_low, price_high, price_mid, total_vol, buy_vol, sell_vol, pct}
      poc: price level with highest volume
      va_high: upper bound of 70% value area
      va_low: lower bound of 70% value area
      hvn: list of high volume nodes (volume > 1.5× average)
      lvn: list of low volume nodes (volume < 0.5× average)
      total_vol: sum of all volume
    """
    if df is None or len(df) < 10:
        return {'bins': [], 'poc': 0, 'va_high': 0, 'va_low': 0,
                'hvn': [], 'lvn': [], 'total_vol': 0}

    price_high = df['high'].max()
    price_low = df['low'].min()
    price_range = price_high - price_low
    if price_range <= 0:
        return {'bins': [], 'poc': 0, 'va_high': 0, 'va_low': 0,
                'hvn': [], 'lvn': [], 'total_vol': 0}

    bin_size = price_range / bins
    bin_data = []

    for i in range(bins):
        b_low = price_low + i * bin_size
        b_high = b_low + bin_size
        b_mid = (b_low + b_high) / 2
        bin_data.append({
            'price_low': round(b_low, 2), 'price_high': round(b_high, 2),
            'price_mid': round(b_mid, 2),
            'total_vol': 0, 'buy_vol': 0, 'sell_vol': 0, 'pct': 0
        })

    # Distribute volume to bins
    total_vol = 0
    for _, row in df.iterrows():
        vol = row.get('tick_volume', row.get('volume', 0))
        if vol <= 0: continue
        bar_mid = (row['high'] + row['low']) / 2
        is_buy = row['close'] > row['open']

        # Distribute: each bar contributes to bins it overlaps
        for b in bin_data:
            # Bar overlaps this bin?
            overlap_low = max(row['low'], b['price_low'])
            overlap_high = min(row['high'], b['price_high'])
            if overlap_high > overlap_low:
                bar_range = row['high'] - row['low']
                if bar_range > 0:
                    frac = (overlap_high - overlap_low) / bar_range
                else:
                    frac = 1.0 / bins
                alloc = vol * frac
                b['total_vol'] += alloc
                if is_buy:
                    b['buy_vol'] += alloc
                else:
                    b['sell_vol'] += alloc
                total_vol += alloc

    if total_vol <= 0:
        return {'bins': bin_data, 'poc': 0, 'va_high': 0, 'va_low': 0,
                'hvn': [], 'lvn': [], 'total_vol': 0}

    # Percentage + find POC
    poc_vol = 0
    poc_price = 0
    for b in bin_data:
        b['pct'] = round(b['total_vol'] / total_vol * 100, 2)
        if b['total_vol'] > poc_vol:
            poc_vol = b['total_vol']
            poc_price = b['price_mid']

    # Value Area (70% of total volume centered around POC)
    sorted_bins = sorted(bin_data, key=lambda x: x['total_vol'], reverse=True)
    va_vol = 0
    va_target = total_vol * 0.70
    va_bins = []
    for b in sorted_bins:
        va_bins.append(b)
        va_vol += b['total_vol']
        if va_vol >= va_target:
            break
    va_high = max(b['price_high'] for b in va_bins) if va_bins else price_high
    va_low = min(b['price_low'] for b in va_bins) if va_bins else price_low

    # HVN / LVN
    avg_vol = total_vol / bins if bins > 0 else 0
    hvn = [b for b in bin_data if b['total_vol'] > avg_vol * 1.5]
    lvn = [b for b in bin_data if 0 < b['total_vol'] < avg_vol * 0.5]

    return {
        'bins': bin_data,
        'poc': round(poc_price, 2),
        'poc_vol': round(poc_vol, 0),
        'va_high': round(va_high, 2),
        'va_low': round(va_low, 2),
        'hvn': hvn[:5],
        'lvn': lvn[:5],
        'total_vol': round(total_vol, 0),
    }


def get_vwap_zone(vwap_price,piv,mr_ms):
    levels={'R3':piv['R3'],'R2':piv['R2'],'MR3':mr_ms['MR3'],'R1':piv['R1'],'MR2':mr_ms['MR2'],
            'MR1':mr_ms['MR1'],'P':piv['P'],'MS1':mr_ms['MS1'],'S1':piv['S1'],'MS2':mr_ms['MS2'],
            'S2':piv['S2'],'MS3':mr_ms['MS3'],'S3':piv['S3']}
    sl=sorted(levels.items(),key=lambda x:x[1]); zone='Below S3'
    for i in range(len(sl)-1):
        if sl[i][1]<=vwap_price<=sl[i+1][1]: zone=f"{sl[i][0]}-{sl[i+1][0]}"; break
    if vwap_price>sl[-1][1]: zone=f"Above {sl[-1][0]}"
    return zone

def generate_hint(signal,trend,p_up,p_down,confidence,reach_live,gate_thr=50):
    if reach_live>gate_thr: return 'WAIT',f'(CHASE-gate) reach={reach_live:.1f}%'
    elif signal=='BUY' and trend in ['UP','NEUTRAL'] and p_up>55: return 'BUY',f'bias↑ conf={confidence}%'
    elif signal=='SELL' and trend in ['DOWN','NEUTRAL'] and p_down>55: return 'SELL',f'bias↓ conf={confidence}%'
    else: return 'WAIT','no clear setup'

def score_signal(df,piv,mr_ms,trend,p_up):
    last=df.iloc[-1]; bull=bear=0; reasons=[]; curr=last['close']
    if curr>piv['P']:     bull+=20; reasons.append(f"✅ Above Pivot P ({piv['P']:.2f})")
    else:                 bear+=20; reasons.append(f"⚠️ Below Pivot P ({piv['P']:.2f})")
    if curr>mr_ms['MR1']: bull+=10; reasons.append(f"✅ Above MR1 ({mr_ms['MR1']:.2f})")
    else:                 bear+=10; reasons.append(f"⚠️ Below MR1 ({mr_ms['MR1']:.2f})")
    if trend=='UP':       bull+=15; reasons.append("✅ Trend UP (HH/HL)")
    elif trend=='DOWN':   bear+=15; reasons.append("⚠️ Trend DOWN (LL/LH)")
    if p_up>60: bull+=20; reasons.append(f"✅ Prob(H) = {p_up:.1f}%")
    elif p_up<40: bear+=20; reasons.append(f"⚠️ Prob(L) = {100-p_up:.1f}%")
    df2=df.copy(); df2['ema200']=df2['close'].ewm(span=200,adjust=False).mean()
    ema200=round(df2['ema200'].iloc[-1],2)
    if curr>ema200: bull+=15; reasons.append(f"✅ Above EMA200 ({ema200:.2f})")
    else:           bear+=15; reasons.append(f"⚠️ Below EMA200 ({ema200:.2f})")
    # RSI — Wilder's RMA (เหมือน Bloomberg / TradingView / MT5 Built-in)
    delta=df['close'].diff()
    gain=delta.where(delta>0,0).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    loss=-delta.where(delta<0,0).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    rsi_v=round((100-100/(1+gain/loss)).iloc[-1],1)
    if rsi_v<35: bull+=10; reasons.append(f"✅ RSI Oversold {rsi_v}")
    elif rsi_v>65: bear+=10; reasons.append(f"⚠️ RSI Overbought {rsi_v}")
    df2['vol_dir']=np.where(df2['close']>df2['open'],1,-1)
    cdelta=(df2['tick_volume']*df2['vol_dir']).rolling(10).sum().iloc[-1]
    if cdelta>0: bull+=10; reasons.append("✅ Bullish Volume")
    else:        bear+=10; reasons.append("⚠️ Bearish Volume")
    net=bull-bear
    if net>30 and bull>=50:    sig='BUY'; conf=min(bull,100)
    elif net<-30 and bear>=50: sig='SELL'; conf=min(bear,100)
    else:                      sig='WAIT'; conf=50
    return sig,conf,bull,bear,rsi_v,reasons

def get_context(curr,piv,mr_ms,trend):
    bu=trend in ['UP','NEUTRAL']; bc='↑' if bu else '↓'; bt='บน' if bu else 'ล่าง'
    if curr>piv['R1']:   return f">> Context: R1-R2: bias{bc} ({bt}) โฟกัส {'R2' if bu else 'R1'}={piv['R2' if bu else 'R1']:.2f}"
    elif curr>mr_ms['MR1']: return f">> Context: MR1-R1: bias{bc} ({bt}) โฟกัส R1={piv['R1']:.2f}"
    elif curr>piv['P']:  return f">> Context: P-MR1: bias{bc} ({bt}) โฟกัส {'MR1/R1' if bu else 'MS1/S1'}"
    elif curr>mr_ms['MS1']: return f">> Context: MS1-P: bias{bc} ({bt}) โฟกัส {'P' if bu else 'S1'}={piv['P' if bu else 'S1']:.2f}"
    else: return f">> Context: Below MS1: bias{bc} ({bt}) โฟกัส {'S1' if bu else 'S2'}={piv['S1' if bu else 'S2']:.2f}"

def calc_anti_chase(piv,pct=0.2):
    br2=round(piv['R2']*pct/100,2); bs2=round(piv['S2']*pct/100,2)
    return br2,bs2,round(piv['R2']-piv['P'],2),round(piv['P']-piv['S2'],2)

# ═══════════════════════════════════════════════════════
# ★ TD SEQUENTIAL (Tom DeMark) — Setup 9 + Countdown 13
# ═══════════════════════════════════════════════════════
def calc_td_sequential(df, compare_period=4):
    """
    TD Sequential Pro implementation:

    PHASE 1 — TD SETUP (Count 1-9):
      Buy Setup:  close[i] < close[i - compare_period] for 9 consecutive bars
      Sell Setup: close[i] > close[i - compare_period] for 9 consecutive bars
      Signal at count 9 = potential exhaustion

    PHASE 2 — TD COUNTDOWN (Count 1-13):
      After buy setup 9:  count bars where close[i] <= low[i-2]
      After sell setup 9: count bars where close[i] >= high[i-2]
      Does NOT need to be consecutive
      Signal at count 13 = strong reversal signal

    PERFECTION:
      Buy Setup 9 perfect if: low[8] or low[9] < low[6] and low[7]
      Sell Setup 9 perfect if: high[8] or high[9] > high[6] and high[7]

    Returns: dict with full state + signals
    """
    n = len(df)
    if n < compare_period + 15:
        return {'setup_count': 0, 'setup_type': 'NONE', 'countdown_count': 0,
                'countdown_type': 'NONE', 'signal': 'NONE', 'signal_strength': 0,
                'perfect': False, 'bars': [], 'active_countdown': False}

    close = df['close'].values
    high = df['high'].values
    low = df['low'].values

    # ── Phase 1: TD Setup ──
    setup_count = 0
    setup_type = 'NONE'  # 'BUY' or 'SELL'
    setup_bars = []  # list of (bar_idx, count, type)
    setup_completed = False
    setup_complete_idx = -1
    last_setup_type = 'NONE'

    # Track all setup counts for display
    bar_setup = [0] * n  # +1..+9 for sell setup, -1..-9 for buy setup

    buy_count = 0
    sell_count = 0

    for i in range(compare_period, n):
        if close[i] < close[i - compare_period]:
            buy_count += 1
            sell_count = 0
            bar_setup[i] = -buy_count
            if buy_count == 9:
                setup_completed = True
                setup_complete_idx = i
                last_setup_type = 'BUY'
                buy_count = 0
        elif close[i] > close[i - compare_period]:
            sell_count += 1
            buy_count = 0
            bar_setup[i] = sell_count
            if sell_count == 9:
                setup_completed = True
                setup_complete_idx = i
                last_setup_type = 'SELL'
                sell_count = 0
        else:
            buy_count = 0
            sell_count = 0
            bar_setup[i] = 0

    # Current running setup
    current_buy = 0
    current_sell = 0
    for i in range(n - 1, compare_period - 1, -1):
        if bar_setup[i] < 0:
            current_buy = abs(bar_setup[i])
            break
        elif bar_setup[i] > 0:
            current_sell = bar_setup[i]
            break
        else:
            break

    if current_buy > 0:
        setup_count = current_buy
        setup_type = 'BUY_SETUP'
    elif current_sell > 0:
        setup_count = current_sell
        setup_type = 'SELL_SETUP'

    # ── Perfection check (last completed setup) ──
    perfect = False
    if setup_completed and setup_complete_idx >= 8:
        idx = setup_complete_idx
        if last_setup_type == 'BUY':
            # Buy perfect: low[8] or low[9] < low[6] AND low[7]
            if idx >= 2:
                l6 = low[idx - 3] if idx >= 3 else low[idx]
                l7 = low[idx - 2]
                l8 = low[idx - 1]
                l9 = low[idx]
                perfect = (l8 < l6 and l8 < l7) or (l9 < l6 and l9 < l7)
        elif last_setup_type == 'SELL':
            if idx >= 2:
                h6 = high[idx - 3] if idx >= 3 else high[idx]
                h7 = high[idx - 2]
                h8 = high[idx - 1]
                h9 = high[idx]
                perfect = (h8 > h6 and h8 > h7) or (h9 > h6 and h9 > h7)

    # ── Phase 2: TD Countdown (from last completed setup) ──
    countdown_count = 0
    countdown_type = 'NONE'
    active_countdown = False

    if setup_completed and setup_complete_idx > 0:
        active_countdown = True
        countdown_type = 'BUY_CD' if last_setup_type == 'BUY' else 'SELL_CD'
        for i in range(setup_complete_idx + 1, n):
            if i < 2:
                continue
            if last_setup_type == 'BUY':
                if close[i] <= low[i - 2]:
                    countdown_count += 1
            else:
                if close[i] >= high[i - 2]:
                    countdown_count += 1
            if countdown_count >= 13:
                break

    # ── Signal determination ──
    signal = 'NONE'
    signal_strength = 0  # 0-100

    if countdown_count >= 13:
        signal = 'BUY_13' if last_setup_type == 'BUY' else 'SELL_13'
        signal_strength = 90 if perfect else 80
    elif setup_count == 9:
        signal = 'BUY_9' if setup_type == 'BUY_SETUP' else 'SELL_9'
        signal_strength = 70 if perfect else 55
    elif setup_count >= 7:
        signal = 'NEAR_BUY_9' if setup_type == 'BUY_SETUP' else 'NEAR_SELL_9'
        signal_strength = 35
    elif countdown_count >= 10:
        signal = 'NEAR_BUY_13' if countdown_type == 'BUY_CD' else 'NEAR_SELL_13'
        signal_strength = 50

    return {
        'setup_count': setup_count,
        'setup_type': setup_type,
        'countdown_count': countdown_count,
        'countdown_type': countdown_type,
        'signal': signal,
        'signal_strength': signal_strength,
        'perfect': perfect,
        'last_setup_type': last_setup_type,
        'active_countdown': active_countdown,
        'bar_setup': bar_setup,
    }

def td_multi_tf(symbol):
    """TD Sequential on H1, H4, D1 — หา confluence"""
    tfs = {
        'H1': (mt5.TIMEFRAME_H1, 200),
        'H4': (mt5.TIMEFRAME_H4, 200),
        'D1': (mt5.TIMEFRAME_D1, 100),
    }
    results = {}
    for name, (tf, bars) in tfs.items():
        rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars)
        if rates is not None and len(rates) >= 30:
            df_tf = pd.DataFrame(rates)
            df_tf['time'] = pd.to_datetime(df_tf['time'], unit='s')
            results[name] = calc_td_sequential(df_tf)
        else:
            results[name] = {'setup_count': 0, 'setup_type': 'NONE',
                             'signal': 'NONE', 'signal_strength': 0,
                             'countdown_count': 0, 'countdown_type': 'NONE',
                             'perfect': False, 'active_countdown': False}
    return results


# ═══════════════════════════════════════════════════════
# ★ 14 ATLAS-ALIGNED FUNCTIONS (v4.2)
# ═══════════════════════════════════════════════════════

# [1] VR — Volatility Ratio = today_range / ADR
def calc_vr(d_df, adr):
    today = d_df.iloc[-1]
    today_range = today['high'] - today['low']
    return round(today_range / adr, 2) if adr > 0 else 0.0

# [2] RW — Range Width (cumulative daily range sum)
def calc_rw(d_df, lookback=250):
    recent = d_df.tail(lookback)
    rw = (recent['high'] - recent['low']).sum()
    return round(rw, 1)

# [3] SESS — Session Filter (is market actively trading?)
def calc_session_status():
    """
    Gold sessions: Sydney 22-07, Tokyo 00-09, London 07-16, NY 13-22 UTC
    Returns session name + Y/N active
    """
    now_utc = datetime.utcnow()
    h = now_utc.hour
    sessions = []
    if 22 <= h or h < 7:  sessions.append('Sydney')
    if 0 <= h < 9:        sessions.append('Tokyo')
    if 7 <= h < 16:       sessions.append('London')
    if 13 <= h < 22:      sessions.append('NewYork')
    active = len(sessions) > 0
    overlap = len(sessions) >= 2
    sess_str = '/'.join(sessions) if sessions else 'OFF'
    return active, overlap, sess_str

# [4] Step — count levels crossed today (U=up steps, D=down steps)
def calc_step_count(curr_price, d_piv, mr_ms, yest_close):
    """
    นับจำนวน pivot level ที่ราคาข้ามไป (จาก yesterday close)
    U = ข้ามขึ้นกี่ level, D = ข้ามลงกี่ level
    """
    up_levels = sorted([d_piv['P'], mr_ms['MR1'], d_piv['R1'], mr_ms['MR2'], d_piv['R2'], mr_ms['MR3'], d_piv['R3']])
    dn_levels = sorted([d_piv['P'], mr_ms['MS1'], d_piv['S1'], mr_ms['MS2'], d_piv['S2'], mr_ms['MS3'], d_piv['S3']], reverse=True)
    u_step = sum(1 for lv in up_levels if curr_price >= lv > yest_close)
    d_step = sum(1 for lv in dn_levels if curr_price <= lv < yest_close)
    return u_step, d_step

# [5] Near — find nearest pivot level + distance
def calc_nearest_pivot(curr_price, d_piv, mr_ms):
    all_levels = {}
    all_levels.update(d_piv)
    all_levels.update(mr_ms)
    nearest_name = 'P'
    nearest_dist = abs(curr_price - d_piv['P'])
    for name, price in all_levels.items():
        dist = abs(curr_price - price)
        if dist < nearest_dist:
            nearest_dist = dist
            nearest_name = name
    return nearest_name, round(nearest_dist, 2)

# [6] UpNow / DnNow — LIVE probability adjusted for intraday position
def calc_live_probs(curr_price, d_piv, mr_ms, probs, adr):
    """
    ATLAS UpNow/DnNow: ปรับ probability ตาม distance ของราคาปัจจุบันจาก level
    ยิ่งราคาใกล้ level → prob สูงขึ้น (proximity bonus)
    ยิ่งราคาผ่าน level ไปแล้ว → prob สูงมาก (already passed)
    ครอบคลุม: R1-R3, S1-S3, MR1-MR3, MS1-MS3
    """
    def adj(base_pct, level_price, is_up=True):
        if adr <= 0: return base_pct
        dist = abs(curr_price - level_price)
        ratio = dist / adr
        if is_up and curr_price > level_price:
            # ราคาผ่าน level ไปแล้ว → prob สูงขึ้นมาก
            return min(99, base_pct + (1 - min(ratio, 1)) * 15)
        elif not is_up and curr_price < level_price:
            return min(99, base_pct + (1 - min(ratio, 1)) * 15)
        elif is_up and curr_price <= level_price:
            # ราคายังไม่ถึง → bonus ตามความใกล้
            return max(1, base_pct * (1 - ratio * 0.3))
        else:
            return max(1, base_pct * (1 - ratio * 0.3))
    return {
        # Resistance levels (UpNow)
        'R1': round(adj(probs.get('pR1', 0), d_piv['R1'], True), 1),
        'R2': round(adj(probs.get('pR2', 0), d_piv['R2'], True), 1),
        'R3': round(adj(probs.get('pR3', 0), d_piv['R3'], True), 1),
        'MR1': round(adj(probs.get('pMR1', 0), mr_ms.get('MR1', d_piv['R1']), True), 1),
        'MR2': round(adj(probs.get('pMR2', 0), mr_ms.get('MR2', d_piv['R2']), True), 1),
        'MR3': round(adj(probs.get('pMR3', 0), mr_ms.get('MR3', d_piv['R3']), True), 1),
        # Support levels (DnNow)
        'S1': round(adj(probs.get('pS1', 0), d_piv['S1'], False), 1),
        'S2': round(adj(probs.get('pS2', 0), d_piv['S2'], False), 1),
        'S3': round(adj(probs.get('pS3', 0), d_piv['S3'], False), 1),
        'MS1': round(adj(probs.get('pMS1', 0), mr_ms.get('MS1', d_piv['S1']), False), 1),
        'MS2': round(adj(probs.get('pMS2', 0), mr_ms.get('MS2', d_piv['S2']), False), 1),
        'MS3': round(adj(probs.get('pMS3', 0), mr_ms.get('MS3', d_piv['S3']), False), 1),
    }

# [7] VWAP Direction — slope of VWAP over last N bars
def calc_vwap_direction(df_h4, n=5):
    """Dir:Up / Dir:Down / Dir:No based on VWAP slope"""
    df = df_h4.copy()
    df['tp'] = (df['high'] + df['low'] + df['close']) / 3
    cum_tp_vol = (df['tp'] * df['tick_volume']).cumsum()
    cum_vol = df['tick_volume'].cumsum().replace(0, np.nan)
    df['vwap'] = cum_tp_vol / cum_vol
    if len(df) < n + 1: return 'No', 0.0
    v_now = df['vwap'].iloc[-1]
    v_prev = df['vwap'].iloc[-n]
    if pd.isna(v_now) or pd.isna(v_prev): return 'No', 0.0
    delta = v_now - v_prev
    if delta > 0.5: return 'Up', round(delta, 2)
    elif delta < -0.5: return 'Down', round(delta, 2)
    else: return 'No', round(delta, 2)

# [8] Conf mapping — confidence % → Low/Med/High
def map_confidence(conf_pct):
    if conf_pct >= 70: return 'High'
    elif conf_pct >= 45: return 'Med'
    else: return 'Low'

# [9] Time status — OPEN/CLOSED/PRE (market session check)
def calc_time_status():
    now_utc = datetime.utcnow()
    weekday = now_utc.weekday()  # 0=Mon, 6=Sun
    h = now_utc.hour
    if weekday >= 5:  # Sat-Sun
        if weekday == 6 and h >= 22: return 'PRE'
        return 'CLOSED'
    return 'OPEN'

# ═══════════════════════════════════════════════════════
# ★ NEWS FILTER — ป้องกันเข้าเทรดช่วงข่าวแรง
# ═══════════════════════════════════════════════════════
def check_news_filter():
    """
    ตรวจช่วงเวลาข่าวเศรษฐกิจสำคัญ (UTC)
    HIGH IMPACT สำหรับ GOLD: NFP, CPI, FOMC, GDP, PPI, Jobless Claims
    
    Logic:
    - DANGER: ±30 นาทีรอบเวลาข่าว → ห้ามเข้า order ใหม่
    - CAUTION: ±2 ชั่วโมงรอบข่าว → เตือนให้ระวัง
    - CLEAR: ไม่มีข่าวใกล้ → เทรดได้ปกติ
    
    Returns: (status, message, next_event)
      status: 'DANGER' / 'CAUTION' / 'CLEAR'
    """
    now = datetime.utcnow()
    weekday = now.weekday()  # 0=Mon
    hour = now.hour
    minute = now.minute
    day = now.day
    now_min = hour * 60 + minute

    # ── Fixed Schedule (UTC times) ──
    # NFP: First Friday of month, 12:30 UTC (8:30 ET)
    # CPI: ~10th-13th of month, 12:30 UTC
    # FOMC: 8 times/year, 18:00 UTC (2pm ET)
    # Jobless Claims: Every Thursday, 12:30 UTC
    # GDP: ~25th-28th of quarter-end month, 12:30 UTC
    
    events = []
    
    # Jobless Claims — every Thursday 12:30 UTC
    if weekday == 3:
        events.append(('Jobless Claims', 12*60+30))
    
    # NFP — first Friday, check if day <= 7
    if weekday == 4 and day <= 7:
        events.append(('NFP (Non-Farm Payrolls)', 12*60+30))
    
    # CPI — typically 10th-14th of month
    if 10 <= day <= 14 and weekday < 5:
        events.append(('CPI (possible)', 12*60+30))
    
    # FOMC — typically mid-month, Wednesday 18:00 UTC
    if weekday == 2 and 13 <= day <= 22:
        events.append(('FOMC (possible)', 18*60))
    
    # GDP — end of quarter month (Mar, Jun, Sep, Dec) ~25th-28th
    month = now.month
    if month in [3, 6, 9, 12] and 25 <= day <= 30:
        events.append(('GDP (possible)', 12*60+30))
    
    # PPI — ~12th-15th of month
    if 12 <= day <= 16 and weekday < 5:
        events.append(('PPI (possible)', 12*60+30))
    
    # ── Check proximity ──
    status = 'CLEAR'
    message = 'No major news nearby'
    next_event = ''
    
    for event_name, event_min in events:
        diff = abs(now_min - event_min)
        if diff <= 30:
            status = 'DANGER'
            message = f'⛔ {event_name} ±30min — STOP NEW ORDERS'
            next_event = event_name
            break
        elif diff <= 120:
            if status != 'DANGER':
                status = 'CAUTION'
                hrs = diff // 60
                mins = diff % 60
                direction = 'in' if now_min < event_min else 'ago'
                message = f'⚠️ {event_name} {hrs}h{mins}m {direction} — REDUCE SIZE'
                next_event = event_name
    
    return status, message, next_event

def detect_volatility_regime(adr, adr_pctile):
    """
    Volatility Regime Detection — ปรับพฤติกรรมระบบตามสภาวะตลาด
    
    Returns: (regime, scale_factor)
      regime: 'LOW' / 'NORMAL' / 'HIGH' / 'EXTREME'
      scale_factor: ตัวคูณสำหรับ threshold ต่างๆ (เช่น CZ, confluence)
    """
    if adr_pctile >= 90:
        return 'EXTREME', 2.0   # ขยาย threshold 2 เท่า
    elif adr_pctile >= 70:
        return 'HIGH', 1.5      # ขยาย 1.5 เท่า
    elif adr_pctile >= 30:
        return 'NORMAL', 1.0    # ปกติ
    else:
        return 'LOW', 0.7       # ลด threshold (ตลาดเงียบ → zone แคบลง)

# [10] Chase/Adaptive flags from settings
def get_chase_adaptive(gate_thr, adr_cv):
    chase_on = gate_thr < 100
    adaptive_on = adr_cv > 0
    return chase_on, adaptive_on

# [11] Entry reference — last known price for ATR Stop calc
# (This is simply curr_price — displayed explicitly)

# [12] Defs — mode description string
def get_defs_string(adr_cv, lookback):
    mode = 'TOUCH' if adr_cv > 0 else 'ALL'
    auto = 'AUTO' if adr_cv > 0 else 'MANUAL'
    return f"p=Prob {mode} · {auto}"

# ═══════════════════════════════════════════════════════
# ★ MARKET MODE DETECTOR + SNIPER / FLOW SYSTEM
# ═══════════════════════════════════════════════════════

def detect_market_mode(ms, vol_regime, sess_name, sess_active, adr_pctile,
                       trend_dir, trend_pat, curr_price, d_piv):
    """
    ★ Market Mode Detector — เลือก SNIPER / FLOW / NO TRADE อัตโนมัติ

    Score-based:
      Trend Score (0-3): HH/HL ต่อเนื่อง + BOS + Phase
      Momentum Score (0-2): BOS count + Impulse phase
      Volatility Score (0-2): ADR Percentile
      Session Score (0-1): London/NY = 1, Asia = 0

    Total 0-8:
      0-2 = SNIPER (ตลาดนิ่ง → รอจังหวะ)
      3-5 = FLOW (ตลาดวิ่ง → เกาะ trend)
      insufficient = NO TRADE
    """
    scores = {}
    reasons = []

    # ── (A) Structure / Trend Score (0-3) ──
    trend_score = 0
    if trend_pat in ['HH/HL', 'LL/LH']:
        trend_score += 2
        reasons.append(f'Structure: {trend_pat} (+2)')
    elif trend_dir in ['UP', 'DOWN']:
        trend_score += 1
        reasons.append(f'Trend: {trend_dir} (+1)')
    if ms.get('phase') == 'IMPULSE':
        trend_score += 1
        reasons.append('Phase: IMPULSE (+1)')
    scores['trend'] = min(3, trend_score)

    # ── (B) Momentum Score (0-2) ──
    mom_score = 0
    bos_count = ms.get('bos_count', 0)
    if bos_count >= 3:
        mom_score += 2
        reasons.append(f'BOS: {bos_count}x (+2)')
    elif bos_count >= 1:
        mom_score += 1
        reasons.append(f'BOS: {bos_count}x (+1)')
    strength = ms.get('strength', 0)
    if strength >= 60:
        mom_score = min(2, mom_score + 1)
    scores['momentum'] = mom_score

    # ── (C) Volatility Score (0-2) ──
    vol_score = 0
    if vol_regime in ['HIGH', 'EXTREME']:
        vol_score = 2
        reasons.append(f'Vol: {vol_regime} (+2)')
    elif vol_regime == 'NORMAL':
        vol_score = 1
        reasons.append('Vol: NORMAL (+1)')
    else:
        reasons.append('Vol: LOW (+0)')
    scores['volatility'] = vol_score

    # ── (D) Session Score (0-1) ──
    sess_score = 0
    if sess_name in ['London', 'New York', 'London-NY']:
        sess_score = 1
        reasons.append(f'Session: {sess_name} (+1)')
    else:
        reasons.append(f'Session: {sess_name} (+0)')
    scores['session'] = sess_score

    total = sum(scores.values())

    # ── Mode Decision ──
    if not sess_active:
        mode = 'NO TRADE'
        mode_reason = 'ตลาดปิด'
    elif ms.get('choch') and strength < 30:
        mode = 'NO TRADE'
        mode_reason = 'CHoCH + Weak structure → รอ structure ใหม่'
    elif total >= 5:
        mode = 'FLOW'
        mode_reason = f'Trend แรง + Momentum ชัด (score {total}/8)'
    elif total >= 3:
        if vol_regime in ['HIGH', 'EXTREME'] and trend_score >= 2:
            mode = 'FLOW'
            mode_reason = f'Trend + High Vol (score {total}/8)'
        else:
            mode = 'SNIPER'
            mode_reason = f'มี trend แต่ยังไม่แรงพอ (score {total}/8)'
    elif total >= 1:
        mode = 'SNIPER'
        mode_reason = f'ตลาดนิ่ง → รอจังหวะ (score {total}/8)'
    else:
        mode = 'NO TRADE'
        mode_reason = f'ไม่มี edge (score {total}/8)'

    # ── Fib Zone Recommendation ──
    if mode == 'SNIPER':
        fib_zone = '0.618 – 0.705'
        fib_ratios = [0.618, 0.705]
        entry_style = 'รอ confluence ครบ: Fib + Liquidity + FVG/OB + Engulfing'
        rr_target = '1:3 – 1:10'
    elif mode == 'FLOW':
        fib_zone = '0.382 – 0.500'
        fib_ratios = [0.382, 0.500]
        entry_style = 'เข้าเมื่อ pullback + rejection (pin bar/engulfing)'
        rr_target = '1:1 – 1:2 + trail'
    else:
        fib_zone = '—'
        fib_ratios = []
        entry_style = 'ไม่เข้า'
        rr_target = '—'

    return {
        'mode': mode,
        'mode_reason': mode_reason,
        'scores': scores,
        'total_score': total,
        'max_score': 8,
        'reasons': reasons,
        'fib_zone': fib_zone,
        'fib_ratios': fib_ratios,
        'entry_style': entry_style,
        'rr_target': rr_target,
        'bias': trend_dir,
    }


def scan_sniper_setup(df_ltf, ms_htf, fib_levels, ict_zones, curr_price, atr_val):
    """
    ★ SNIPER Scanner — หาจุดเข้าที่แม่นที่สุด

    เงื่อนไข 4 ข้อ (ต้องครบ):
      1. ราคาอยู่ใน Fib Golden/Deep Zone (0.618-0.786)
      2. มี Liquidity Sweep (wick ทะลุ swing แล้วกลับ)
      3. มี FVG หรือ Order Block ในโซน
      4. มี Rejection candle (engulfing / pin bar)

    Returns: setup dict or None
    """
    if df_ltf is None or len(df_ltf) < 20:
        return None

    bias = ms_htf.get('trend', 'N/A')
    if bias not in ['UP', 'DOWN']:
        return None

    # ── Check 1: ราคาอยู่ใน Fib Zone ──
    in_fib_zone = None
    for lv in fib_levels:
        if lv.get('zone_name') in ['GOLDEN', 'DEEP']:
            if lv.get('zone_low', 0) <= curr_price <= lv.get('zone_high', 0):
                in_fib_zone = lv
                break
            # Near check (within 0.3× ATR)
            dist = abs(curr_price - lv['price'])
            if dist < atr_val * 0.3:
                in_fib_zone = lv
                break
    if in_fib_zone is None:
        return {'ready': False, 'missing': 'NOT in Fib zone', 'checks': [False, False, False, False]}

    # ── Check 2: Liquidity Sweep ──
    has_sweep = False
    last_3 = df_ltf.tail(5)
    for _, bar in last_3.iterrows():
        body = abs(bar['close'] - bar['open'])
        total = bar['high'] - bar['low']
        if total > 0:
            wick_ratio = 1 - (body / total)
            if wick_ratio > 0.5:  # wick > 50% of candle = sweep
                has_sweep = True
                break

    # ── Check 3: FVG or OB nearby ──
    has_ict = False
    near_ict = []
    all_near = ict_zones.get('all_near', [])
    for z in all_near:
        z_hi = z.get('high', z.get('top', 0))
        z_lo = z.get('low', z.get('bot', 0))
        if abs(curr_price - (z_hi + z_lo) / 2) < atr_val * 0.5:
            has_ict = True
            near_ict.append(z.get('detail', '')[:25])
            break

    # ── Check 4: Rejection Candle ──
    has_rejection = False
    if len(df_ltf) >= 2:
        c0 = df_ltf.iloc[-1]
        c1 = df_ltf.iloc[-2]
        if bias == 'UP':
            # Bullish engulfing or pin bar
            if c0['close'] > c0['open'] and c0['close'] > c1['high']:
                has_rejection = True
            elif c0['close'] > c0['open'] and (c0['low'] < c1['low']) and (c0['close'] > (c0['high'] + c0['low']) / 2):
                has_rejection = True
        else:
            if c0['close'] < c0['open'] and c0['close'] < c1['low']:
                has_rejection = True
            elif c0['close'] < c0['open'] and (c0['high'] > c1['high']) and (c0['close'] < (c0['high'] + c0['low']) / 2):
                has_rejection = True

    checks = [bool(in_fib_zone), has_sweep, has_ict, has_rejection]
    passed = sum(checks)

    if passed >= 4:
        status = 'EXECUTE'
    elif passed >= 3:
        status = 'READY'
    elif passed >= 2:
        status = 'BUILDING'
    else:
        status = 'SCANNING'

    # SL/TP for Sniper
    entry_price = curr_price
    if bias == 'UP':
        sl = in_fib_zone.get('zone_low', curr_price - atr_val) - atr_val * 0.1
        risk = entry_price - sl
        tp1 = entry_price + risk * 3    # 1:3
        tp2 = ms_htf.get('swing_highs', [{}])[-1].get('price', entry_price + risk * 5) if ms_htf.get('swing_highs') else entry_price + risk * 5
        tp3 = entry_price + risk * 5    # Extension
    else:
        sl = in_fib_zone.get('zone_high', curr_price + atr_val) + atr_val * 0.1
        risk = sl - entry_price
        tp1 = entry_price - risk * 3
        tp2 = ms_htf.get('swing_lows', [{}])[-1].get('price', entry_price - risk * 5) if ms_htf.get('swing_lows') else entry_price - risk * 5
        tp3 = entry_price - risk * 5

    return {
        'ready': passed >= 3,
        'status': status,
        'passed': passed,
        'checks': checks,
        'check_labels': ['Fib Zone', 'Liq Sweep', 'FVG/OB', 'Rejection'],
        'fib_level': in_fib_zone,
        'ict_detail': near_ict,
        'bias': bias,
        'entry': round(entry_price, 2),
        'sl': round(sl, 2),
        'tp1': round(tp1, 2), 'tp2': round(tp2, 2), 'tp3': round(tp3, 2),
        'rr': round(abs(tp1 - entry_price) / max(abs(entry_price - sl), 0.01), 1),
    }


def scan_flow_setup(df_ltf, ms_htf, fib_levels, curr_price, atr_val):
    """
    ★ FLOW Scanner — หาจุดเข้าแบบ trend continuation

    เงื่อนไข 3 ข้อ (ต้องมี ≥2):
      1. ราคา pullback เข้า Fib 0.382-0.500
      2. มี rejection candle (pin bar / doji / engulfing)
      3. Trend structure ยังไม่เสีย (no CHoCH)

    Returns: setup dict or None
    """
    if df_ltf is None or len(df_ltf) < 15:
        return None

    bias = ms_htf.get('trend', 'N/A')
    if bias not in ['UP', 'DOWN']:
        return None

    # ── Check 1: ราคาอยู่ใน Fib 0.382-0.500 zone ──
    in_fib = None
    for lv in fib_levels:
        if lv.get('ratio') in [0.382, 0.500] or lv.get('zone_name') == 'SHALLOW':
            if lv.get('zone_low', 0) <= curr_price <= lv.get('zone_high', 0):
                in_fib = lv
                break
            dist = abs(curr_price - lv['price'])
            if dist < atr_val * 0.4:
                in_fib = lv
                break

    # ── Check 2: Rejection candle ──
    has_reject = False
    if len(df_ltf) >= 2:
        c0 = df_ltf.iloc[-1]
        body = abs(c0['close'] - c0['open'])
        total = c0['high'] - c0['low']
        if total > 0:
            body_ratio = body / total
            if bias == 'UP' and c0['close'] > c0['open'] and body_ratio < 0.4:
                has_reject = True  # pin bar bullish
            elif bias == 'DOWN' and c0['close'] < c0['open'] and body_ratio < 0.4:
                has_reject = True
            # Engulfing
            c1 = df_ltf.iloc[-2]
            if bias == 'UP' and c0['close'] > c1['high'] and c0['open'] < c1['low']:
                has_reject = True
            elif bias == 'DOWN' and c0['close'] < c1['low'] and c0['open'] > c1['high']:
                has_reject = True

    # ── Check 3: Structure intact (no CHoCH) ──
    struct_ok = not ms_htf.get('choch', False)

    checks = [bool(in_fib), has_reject, struct_ok]
    passed = sum(checks)

    if passed >= 3:
        status = 'ENTER'
    elif passed >= 2:
        status = 'READY'
    else:
        status = 'WAIT'

    # SL/TP for Flow
    entry_price = curr_price
    if bias == 'UP':
        sl = curr_price - atr_val * 1.2
        risk = entry_price - sl
        tp1 = entry_price + risk * 1    # 1:1
        tp2 = entry_price + risk * 2    # 1:2
    else:
        sl = curr_price + atr_val * 1.2
        risk = sl - entry_price
        tp1 = entry_price - risk * 1
        tp2 = entry_price - risk * 2

    return {
        'ready': passed >= 2,
        'status': status,
        'passed': passed,
        'checks': checks,
        'check_labels': ['Fib Zone', 'Rejection', 'Structure OK'],
        'fib_level': in_fib,
        'bias': bias,
        'entry': round(entry_price, 2),
        'sl': round(sl, 2),
        'tp1': round(tp1, 2), 'tp2': round(tp2, 2),
        'rr': round(abs(tp1 - entry_price) / max(abs(entry_price - sl), 0.01), 1),
    }


def ai_decision_engine(tool_scores, weighted_bull, news_status, vol_regime, vol_scale,
                       sess_active, sess_overlap, ms, live_pct, gate_thr,
                       trend_dir, conf_grade, curr_price, d_piv, mr_ms, atr_floor):
    """
    AI Decision Layer — รวมทุก signal เป็น 1 คำตอบ

    Input:
      - tool_scores: list of 15 tools (name, bias, weight, bull_pct)
      - weighted_bull: 0-100 (จาก Executive Summary)
      - context: news, volatility, session, market structure

    Output:
      score: -100 to +100 (unified score)
      action: 'STRONG BUY' / 'BUY' / 'WAIT' / 'SELL' / 'STRONG SELL'
      confidence: 0-100
      size: 'FULL' / 'HALF' / 'QUARTER' / 'SKIP'
      timing: 'NOW' / 'WAIT PULLBACK' / 'WAIT NEWS' / 'SKIP'
      reasons: list of key reasons
    """

    # ═══ STEP 1: Base Score from weighted tools (-100 to +100) ═══
    # Transform weighted_bull (0-100) to score (-100 to +100)
    base_score = (weighted_bull - 50) * 2  # 50% → 0, 75% → +50, 25% → -50

    # ═══ STEP 2: Confluence Multiplier ═══
    # วัดว่ากี่ "กลุ่มอิสระ" เห็นตรงกัน
    # กลุ่ม: (1)Trend+MTF (2)Prob+VWAP (3)ICT+Liquidity (4)SMC+Volume (5)TD+Fib
    groups = {
        'trend': ['Trend H4', 'MTF Trend'],
        'prob':  ['Prob H/L', 'VWAP', 'Pivot'],
        'ict':   ['ICT Zones', 'VRVP'],
        'flow':  ['Volume', 'SMC Chain'],
        'reversal': ['TD Sequential', 'Fib D1+W1'],
    }

    group_bias = {}
    for gname, members in groups.items():
        g_scores = [t for t in tool_scores if t['name'] in members]
        if g_scores:
            g_bull = sum(t.get('bull_pct', 50) for t in g_scores) / len(g_scores)
            group_bias[gname] = 'BULL' if g_bull > 55 else 'BEAR' if g_bull < 45 else 'NEUTRAL'
        else:
            group_bias[gname] = 'NEUTRAL'

    bull_groups = sum(1 for v in group_bias.values() if v == 'BULL')
    bear_groups = sum(1 for v in group_bias.values() if v == 'BEAR')
    max_groups = max(bull_groups, bear_groups)

    # Confluence bonus: 3/5 groups = ×1.2, 4/5 = ×1.4, 5/5 = ×1.6
    if max_groups >= 5:
        confluence_mult = 1.6
    elif max_groups >= 4:
        confluence_mult = 1.4
    elif max_groups >= 3:
        confluence_mult = 1.2
    else:
        confluence_mult = 1.0

    score = base_score * confluence_mult

    # ═══ STEP 3: Context Penalties / Bonuses ═══
    reasons = []
    penalties = []

    # News
    if news_status == 'DANGER':
        score *= 0.0  # ลบ score ทั้งหมด
        penalties.append('⛔ News DANGER → score = 0')
    elif news_status == 'CAUTION':
        score *= 0.6
        penalties.append('📰 News CAUTION → score ×0.6')

    # Volatility Regime
    if vol_regime == 'EXTREME':
        score *= 0.7
        penalties.append('🌋 Vol EXTREME → score ×0.7')
    elif vol_regime == 'LOW':
        score *= 0.8
        penalties.append('😴 Vol LOW → score ×0.8')

    # Session
    if not sess_active:
        score *= 0.3
        penalties.append('💤 Market CLOSED → score ×0.3')
    elif sess_overlap:
        score *= 1.15
        reasons.append('🔥 Session OVERLAP → bonus ×1.15')

    # Chase Gate
    if live_pct > gate_thr:
        score *= 0.5
        penalties.append(f'🏃 Chase Gate ({live_pct:.0f}% > {gate_thr}%) → score ×0.5')

    # Market Structure confirmation
    if ms.get('phase') == 'IMPULSE' and ms.get('bos_count', 0) >= 3:
        if (score > 0 and ms.get('bos_dir') == 'BULL') or (score < 0 and ms.get('bos_dir') == 'BEAR'):
            score *= 1.1
            reasons.append('📐 Structure IMPULSE aligned → ×1.1')
    if ms.get('choch'):
        if (score > 0 and ms.get('bos_dir') == 'BEAR') or (score < 0 and ms.get('bos_dir') == 'BULL'):
            score *= 0.7
            penalties.append('⚠️ CHoCH detected → ×0.7')

    # Clamp score
    score = max(-100, min(100, round(score)))

    # ═══ STEP 4: Action Classification ═══
    if score >= 60:
        action = 'STRONG BUY'; action_emoji = '🟢🟢'
    elif score >= 30:
        action = 'BUY'; action_emoji = '🟢'
    elif score >= 10:
        action = 'LEAN BUY'; action_emoji = '🟢'
    elif score <= -60:
        action = 'STRONG SELL'; action_emoji = '🔴🔴'
    elif score <= -30:
        action = 'SELL'; action_emoji = '🔴'
    elif score <= -10:
        action = 'LEAN SELL'; action_emoji = '🔴'
    else:
        action = 'WAIT'; action_emoji = '⚪'

    # ═══ STEP 5: Position Size Recommendation ═══
    abs_score = abs(score)
    if news_status == 'DANGER' or not sess_active:
        size = 'SKIP'
    elif abs_score >= 60 and conf_grade == 'HIGH':
        size = 'FULL'
    elif abs_score >= 40:
        size = 'HALF'
    elif abs_score >= 20:
        size = 'QUARTER'
    else:
        size = 'SKIP'

    # ═══ STEP 6: Timing ═══
    if news_status == 'DANGER':
        timing = 'WAIT NEWS'
    elif not sess_active:
        timing = 'WAIT SESSION'
    elif live_pct > gate_thr:
        timing = 'WAIT PULLBACK'
    elif abs_score >= 30:
        timing = 'NOW'
    else:
        timing = 'WAIT SIGNAL'

    # ═══ STEP 7: Confidence ═══
    confidence = min(99, int(abs_score * 0.8 + confluence_mult * 15))

    # ═══ STEP 8: Key Reasons ═══
    # Top 3 bullish + top 3 bearish tools
    bull_tools = sorted([t for t in tool_scores if t.get('bull_pct', 50) > 55],
                        key=lambda x: x.get('bull_pct', 50) * x['weight'], reverse=True)[:3]
    bear_tools = sorted([t for t in tool_scores if t.get('bull_pct', 50) < 45],
                        key=lambda x: (100 - x.get('bull_pct', 50)) * x['weight'], reverse=True)[:3]

    for t in bull_tools:
        reasons.append(f"▲ {t['icon']} {t['name']}: {t['detail'][:35]}")
    for t in bear_tools:
        reasons.append(f"▼ {t['icon']} {t['name']}: {t['detail'][:35]}")

    return {
        'score': score,
        'action': action,
        'action_emoji': action_emoji,
        'confidence': confidence,
        'size': size,
        'timing': timing,
        'confluence_mult': confluence_mult,
        'group_bias': group_bias,
        'bull_groups': bull_groups,
        'bear_groups': bear_groups,
        'reasons': reasons,
        'penalties': penalties,
    }


# [14] RW status — classify range width
def calc_rw_status(vr):
    if vr >= 1.2: return 'HIGH'
    elif vr >= 0.6: return 'MED'
    elif vr > 0: return 'LOW'
    else: return 'n/a'

def load_log(log_file):
    if os.path.exists(log_file):
        try:
            with open(log_file) as f:
                c=f.read().strip()
                return json.loads(c) if c else []
        except json.JSONDecodeError:
            # Backup corrupted file
            if os.path.exists(log_file):
                backup = log_file + '.bak.' + datetime.now().strftime('%Y%m%d%H%M%S')
                try: os.rename(log_file, backup)
                except: pass
            return []
        except: return []
    return []

def save_trade_log(record):
    """Atomic write: เขียนไฟล์ temp ก่อน แล้วค่อย rename → ป้องกัน corruption"""
    logs = load_log(TRADE_LOG_FILE)
    logs.append(record)
    logs = logs[-500:]  # keep last 500 trades
    tmp_file = TRADE_LOG_FILE + '.tmp'
    try:
        with open(tmp_file, 'w') as f:
            json.dump(logs, f, indent=2)
        # Atomic rename (ถ้า tmp เขียนเสร็จแล้ว → rename ทับ)
        if os.path.exists(TRADE_LOG_FILE):
            os.replace(tmp_file, TRADE_LOG_FILE)
        else:
            os.rename(tmp_file, TRADE_LOG_FILE)
    except Exception as e:
        # Fallback: เขียนตรงๆ
        try:
            with open(TRADE_LOG_FILE, 'w') as f:
                json.dump(logs, f, indent=2)
        except: pass

def execute_trade(signal,entry,sl,tp,lot_size):
    """
    ★ Production-grade order execution
    - Auto-detect digits → normalize all prices
    - Auto-detect filling policy (IOC/FOK/RETURN)
    - Reconnect MT5 if disconnected
    - Validate lot size within broker limits
    """
    if not ensure_mt5():
        return None, "MT5 disconnected — cannot send order"

    si = mt5.symbol_info(SYMBOL)
    if si is None: return None, f"Symbol {SYMBOL} not found"
    if not si.visible: mt5.symbol_select(SYMBOL, True)

    # ── Price Normalization (ต้อง round ตาม digits ของโบรคเกอร์) ──
    digits = si.digits  # เช่น XAUUSD = 2, EURUSD = 5
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick is None: return None, "Cannot get tick data"
    price = round(tick.ask if signal == 'BUY' else tick.bid, digits)
    sl = round(sl, digits)
    tp = round(tp, digits)

    # ── Lot Size Validation ──
    lot_min = si.volume_min
    lot_max = si.volume_max
    lot_step = si.volume_step
    lot_size = max(lot_min, min(lot_max, round(lot_size / lot_step) * lot_step))
    lot_size = round(lot_size, 2)

    # ── Filling Policy Detection ──
    filling_type = si.filling_mode
    if filling_type & mt5.SYMBOL_FILLING_FOK:
        fill_mode = mt5.ORDER_FILLING_FOK
    elif filling_type & mt5.SYMBOL_FILLING_IOC:
        fill_mode = mt5.ORDER_FILLING_IOC
    else:
        fill_mode = mt5.ORDER_FILLING_RETURN

    otype = mt5.ORDER_TYPE_BUY if signal == 'BUY' else mt5.ORDER_TYPE_SELL
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": lot_size,
        "type": otype,
        "price": price,
        "sl": sl,
        "tp": tp,
        "deviation": 20,
        "magic": 234000,
        "comment": f"WINTERv4_{signal}_{datetime.now().strftime('%H%M%S')}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": fill_mode,
    }

    # ── Pre-flight check ──
    check = mt5.order_check(req)
    if check is None:
        return None, f"Order check failed: {mt5.last_error()}"
    if check.retcode != 0:
        return None, f"Pre-check failed [{check.retcode}]: {check.comment}"

    # ── Send ──
    res = mt5.order_send(req)
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        return None, f"Error {res.retcode}: {res.comment}"
    save_trade_log({
        "ts": datetime.now().isoformat(), "ticket": res.order,
        "signal": signal, "entry": price, "sl": sl, "tp": tp, "lot": lot_size
    })
    return res, f"✅ Order #{res.order} sent! {signal} {lot_size}lot @{price}"

def get_positions():
    pos=mt5.positions_get(symbol=SYMBOL); return list(pos) if pos else []

def close_pos(ticket):
    """ปิด position + บันทึกผลลัพธ์ลง trade log (production-grade)"""
    if not ensure_mt5():
        return None, "MT5 disconnected"
    pos=mt5.positions_get(ticket=ticket)
    if not pos: return None,"Not found"
    p=pos[0]; otype=mt5.ORDER_TYPE_SELL if p.type==mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY
    si = mt5.symbol_info(SYMBOL)
    digits = si.digits if si else 2
    tick=mt5.symbol_info_tick(SYMBOL)
    if tick is None: return None, "Cannot get tick"
    price=round(tick.bid if p.type==mt5.POSITION_TYPE_BUY else tick.ask, digits)
    # Auto-detect filling policy
    fill_mode = mt5.ORDER_FILLING_IOC
    if si:
        fm = si.filling_mode
        if fm & mt5.SYMBOL_FILLING_FOK: fill_mode = mt5.ORDER_FILLING_FOK
        elif fm & mt5.SYMBOL_FILLING_IOC: fill_mode = mt5.ORDER_FILLING_IOC
        else: fill_mode = mt5.ORDER_FILLING_RETURN
    req={"action":mt5.TRADE_ACTION_DEAL,"symbol":SYMBOL,"volume":p.volume,
         "type":otype,"position":ticket,"price":price,"deviation":20,
         "magic":234000,"comment":"WINTERv4_Close",
         "type_time":mt5.ORDER_TIME_GTC,"type_filling":fill_mode}
    res=mt5.order_send(req)
    if res.retcode==mt5.TRADE_RETCODE_DONE:
        # บันทึกผลลัพธ์ลง trade log
        side = "BUY" if p.type==mt5.POSITION_TYPE_BUY else "SELL"
        profit = p.profit
        pips = round(abs(price - p.price_open) * 10, 1) if p.type==mt5.POSITION_TYPE_BUY else round(abs(p.price_open - price) * 10, 1)
        duration_sec = (datetime.now() - datetime.fromtimestamp(p.time)).total_seconds()
        duration_min = round(duration_sec / 60, 1)
        save_trade_log({
            "ts_open": datetime.fromtimestamp(p.time).isoformat(),
            "ts_close": datetime.now().isoformat(),
            "ticket": ticket,
            "signal": side,
            "entry": p.price_open,
            "close": price,
            "sl": p.sl,
            "tp": p.tp,
            "lot": p.volume,
            "profit": profit,
            "pips": pips,
            "duration_min": duration_min,
            "result": "WIN" if profit > 0 else "LOSS" if profit < 0 else "BE",
        })
        return res, f"✅ Closed! P/L: ${profit:.2f}"
    return None, f"Err {res.retcode}"

def get_mt5_deal_history(symbol, days=30):
    """ดึงประวัติ deals จาก MT5 โดยตรง (ย้อนหลัง N วัน)"""
    try:
        from_date = datetime.now() - timedelta(days=days)
        to_date = datetime.now()
        deals = mt5.history_deals_get(from_date, to_date, group=f"*{symbol}*")
        if deals is None or len(deals) == 0:
            return []
        results = []
        for d in deals:
            if d.entry == mt5.DEAL_ENTRY_OUT or d.entry == mt5.DEAL_ENTRY_INOUT:
                results.append({
                    'ticket': d.order,
                    'time': datetime.fromtimestamp(d.time).strftime('%Y-%m-%d %H:%M'),
                    'type': 'BUY' if d.type == mt5.DEAL_TYPE_BUY else 'SELL',
                    'volume': d.volume,
                    'price': d.price,
                    'profit': d.profit,
                    'commission': d.commission,
                    'swap': d.swap,
                    'net': round(d.profit + d.commission + d.swap, 2),
                    'result': 'WIN' if d.profit > 0 else 'LOSS' if d.profit < 0 else 'BE',
                    'comment': d.comment,
                    'magic': d.magic,
                })
        return results
    except Exception as e:
        return []

def calc_full_trade_stats(trade_log_file, mt5_deals=None):
    """
    คำนวณสถิติเทรดครบ:
    - จากไฟล์ log (ออเดอร์จาก Dashboard)
    - จาก MT5 deals (ออเดอร์ทั้งหมด)
    รวมเป็น 1 ชุดสถิติ
    """
    logs = load_log(trade_log_file)
    closed_trades = [t for t in logs if 'profit' in t]

    # Merge MT5 deals (ถ้ามี)
    if mt5_deals:
        existing_tickets = {t.get('ticket', 0) for t in closed_trades}
        for d in mt5_deals:
            if d['ticket'] not in existing_tickets:
                closed_trades.append(d)

    if not closed_trades:
        return {
            'total': 0, 'wins': 0, 'losses': 0, 'be': 0,
            'win_rate': 0, 'loss_rate': 0,
            'total_profit': 0, 'total_loss': 0, 'net_pnl': 0,
            'avg_win': 0, 'avg_loss': 0, 'largest_win': 0, 'largest_loss': 0,
            'profit_factor': 0, 'expectancy': 0, 'avg_rr': 0,
            'max_drawdown': 0, 'max_consecutive_wins': 0, 'max_consecutive_losses': 0,
            'avg_duration': 0, 'sharpe': 0, 'trades': [],
        }

    # Basic counts
    wins = [t for t in closed_trades if t.get('profit', 0) > 0]
    losses = [t for t in closed_trades if t.get('profit', 0) < 0]
    be_trades = [t for t in closed_trades if t.get('profit', 0) == 0]
    total = len(closed_trades)
    win_count = len(wins)
    loss_count = len(losses)

    # Profit/Loss amounts
    win_amounts = [t['profit'] for t in wins]
    loss_amounts = [abs(t['profit']) for t in losses]
    total_profit = sum(win_amounts) if win_amounts else 0
    total_loss = sum(loss_amounts) if loss_amounts else 0
    net_pnl = total_profit - total_loss

    # Averages
    avg_win = total_profit / win_count if win_count > 0 else 0
    avg_loss = total_loss / loss_count if loss_count > 0 else 0
    largest_win = max(win_amounts) if win_amounts else 0
    largest_loss = max(loss_amounts) if loss_amounts else 0

    # Win rate
    win_rate = round(win_count / total * 100, 1) if total > 0 else 0
    loss_rate = round(loss_count / total * 100, 1) if total > 0 else 0

    # Profit Factor
    pf = round(total_profit / total_loss, 2) if total_loss > 0 else 99.0

    # Expectancy = (WR × avg_win) - (LR × avg_loss)
    wr = win_count / total if total > 0 else 0
    lr = loss_count / total if total > 0 else 0
    expectancy = round(wr * avg_win - lr * avg_loss, 2)

    # Avg R:R
    avg_rr = round(avg_win / avg_loss, 2) if avg_loss > 0 else 0

    # Max Drawdown
    equity = [0]
    for t in closed_trades:
        equity.append(equity[-1] + t.get('profit', 0))
    peak = equity[0]; dd = 0
    for e in equity:
        if e > peak: peak = e
        if peak - e > dd: dd = peak - e
    max_dd = round(dd, 2)

    # Max Consecutive
    max_con_w = max_con_l = con_w = con_l = 0
    for t in closed_trades:
        if t.get('profit', 0) > 0:
            con_w += 1; con_l = 0
            if con_w > max_con_w: max_con_w = con_w
        elif t.get('profit', 0) < 0:
            con_l += 1; con_w = 0
            if con_l > max_con_l: max_con_l = con_l
        else:
            con_w = 0; con_l = 0

    # Avg Duration
    durations = [t.get('duration_min', 0) for t in closed_trades if 'duration_min' in t]
    avg_dur = round(sum(durations) / len(durations), 1) if durations else 0

    # Sharpe Ratio
    profits_list = [t.get('profit', 0) for t in closed_trades]
    if len(profits_list) >= 3:
        import statistics
        avg_r = statistics.mean(profits_list)
        std_r = statistics.stdev(profits_list)
        sharpe = round(avg_r / std_r * (252**0.5), 2) if std_r > 0 else 0
    else:
        sharpe = 0

    return {
        'total': total, 'wins': win_count, 'losses': loss_count, 'be': len(be_trades),
        'win_rate': win_rate, 'loss_rate': loss_rate,
        'total_profit': round(total_profit, 2), 'total_loss': round(total_loss, 2),
        'net_pnl': round(net_pnl, 2),
        'avg_win': round(avg_win, 2), 'avg_loss': round(avg_loss, 2),
        'largest_win': round(largest_win, 2), 'largest_loss': round(largest_loss, 2),
        'profit_factor': pf, 'expectancy': expectancy, 'avg_rr': avg_rr,
        'max_drawdown': max_dd,
        'max_consecutive_wins': max_con_w, 'max_consecutive_losses': max_con_l,
        'avg_duration': avg_dur, 'sharpe': sharpe,
        'trades': closed_trades[-50:],  # last 50 trades
    }

def lot_size_calc(entry,sl):
    risk_usd=ACCOUNT_BALANCE*RISK_PERCENT/100; sl_dist=abs(entry-sl)
    if sl_dist==0: return 0.01
    return max(0.01,min(round(risk_usd/(sl_dist*100),2),10.0))


# ══════════════ VOLUME MONITOR v2 ══════════════════════
# ═══════════════════════════════════════════════════════
TF_MAP = {'M1':mt5.TIMEFRAME_M1,'M5':mt5.TIMEFRAME_M5,'M15':mt5.TIMEFRAME_M15,
           'M30':mt5.TIMEFRAME_M30,'H1':mt5.TIMEFRAME_H1,'H4':mt5.TIMEFRAME_H4,'D1':mt5.TIMEFRAME_D1}

def get_tf_data(symbol, tf_name='M1', bars=100):
    ensure_mt5()
    tf = TF_MAP.get(tf_name, mt5.TIMEFRAME_M1)
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars)
    if rates is None or len(rates) < 10: return None
    df = pd.DataFrame(rates); df['time'] = pd.to_datetime(df['time'], unit='s'); return df

def calc_volume_all(df, mfi_period=14, obv_period=20, spike_mult=1.5):
    """คำนวณ indicator ทุกตัวในครั้งเดียว — ลด overhead"""
    df = df.copy()
    # Price direction
    df['pdir'] = np.where(df['close']>df['open'], 1, np.where(df['close']<df['open'], -1, 0))
    df['bull_vol'] = np.where(df['pdir']==1, df['tick_volume'], 0)
    df['bear_vol'] = np.where(df['pdir']==-1, df['tick_volume'], 0)
    df['neut_vol'] = np.where(df['pdir']==0, df['tick_volume'], 0)
    df['cum_delta'] = (df['bull_vol'] - df['bear_vol']).cumsum()

    # OBV
    df['obv'] = 0
    obv_vals = [0] * len(df)
    obv_vals[0] = int(df.iloc[0]['tick_volume'])
    for i in range(1, len(df)):
        if df.iloc[i]['close'] > df.iloc[i-1]['close']:
            obv_vals[i] = obv_vals[i-1] + int(df.iloc[i]['tick_volume'])
        elif df.iloc[i]['close'] < df.iloc[i-1]['close']:
            obv_vals[i] = obv_vals[i-1] - int(df.iloc[i]['tick_volume'])
        else:
            obv_vals[i] = obv_vals[i-1]
    df['obv'] = obv_vals
    df['obv_ema'] = df['obv'].ewm(span=obv_period, adjust=False).mean()

    # Volume MA + Spike
    df['vol_ma'] = df['tick_volume'].rolling(window=20).mean()
    df['vol_ratio'] = df['tick_volume'] / df['vol_ma'].replace(0, np.nan)
    df['vol_spike'] = df['vol_ratio'] > spike_mult

    # MFI
    df['tp'] = (df['high'] + df['low'] + df['close']) / 3
    df['mf'] = df['tp'] * df['tick_volume']
    df['pc'] = df['tp'].diff()
    df['pos_mf'] = np.where(df['pc']>0, df['mf'], 0)
    df['neg_mf'] = np.where(df['pc']<0, df['mf'], 0)
    ps = df['pos_mf'].rolling(window=mfi_period).sum()
    ns = df['neg_mf'].rolling(window=mfi_period).sum().replace(0, np.nan)
    df['mfi'] = 100 - (100 / (1 + ps / ns))

    # A/D Line + CMF
    hlr = (df['high'] - df['low']).replace(0, np.nan)
    df['clv'] = ((df['close']-df['low']) - (df['high']-df['close'])) / hlr
    df['clv'] = df['clv'].fillna(0)
    df['ad_line'] = (df['clv'] * df['tick_volume']).cumsum()
    df['ad_ema'] = df['ad_line'].ewm(span=20, adjust=False).mean()
    df['mf_vol'] = df['clv'] * df['tick_volume']
    vs = df['tick_volume'].rolling(window=20).sum().replace(0, np.nan)
    df['cmf'] = df['mf_vol'].rolling(window=20).sum() / vs

    # ═══ NEW v2 Indicators ═══

    # Delta Momentum (delta ของ delta — acceleration)
    delta_short = (df['bull_vol'] - df['bear_vol']).rolling(5).sum()
    delta_long  = (df['bull_vol'] - df['bear_vol']).rolling(20).sum()
    df['delta_momentum'] = delta_short - delta_long * (5/20)

    # Volume-Price Divergence
    price_roc = df['close'].pct_change(5) * 100
    vol_roc   = df['tick_volume'].pct_change(5) * 100
    df['vp_divergence'] = 0
    # Bullish divergence: price ลง + volume ขึ้น
    df.loc[(price_roc < -0.1) & (vol_roc > 10), 'vp_divergence'] = 1
    # Bearish divergence: price ขึ้น + volume ลง
    df.loc[(price_roc > 0.1) & (vol_roc < -10), 'vp_divergence'] = -1

    # Consecutive streak (กี่ bar ติดที่ buy/sell volume dominant)
    df['streak'] = 0
    streak = 0
    for i in range(len(df)):
        if df.iloc[i]['pdir'] == 1:
            streak = max(1, streak + 1) if streak > 0 else 1
        elif df.iloc[i]['pdir'] == -1:
            streak = min(-1, streak - 1) if streak < 0 else -1
        else:
            streak = 0
        df.iloc[i, df.columns.get_loc('streak')] = streak

    # Volume Exhaustion (climax volume + reversal signal)
    df['exhaustion'] = 0
    for i in range(2, len(df)):
        if df.iloc[i-1]['vol_spike'] if not pd.isna(df.iloc[i-1].get('vol_spike', False)) else False:
            prev_dir = df.iloc[i-1]['pdir']
            curr_dir = df.iloc[i]['pdir']
            if prev_dir == 1 and curr_dir == -1:
                df.iloc[i, df.columns.get_loc('exhaustion')] = -1  # Bearish exhaustion
            elif prev_dir == -1 and curr_dir == 1:
                df.iloc[i, df.columns.get_loc('exhaustion')] = 1   # Bullish exhaustion

    # VWAP distance bands
    if 'tp' in df.columns:
        session_tp_vol = (df['tp'] * df['tick_volume']).cumsum()
        session_vol = df['tick_volume'].cumsum().replace(0, np.nan)
        df['vwap_line'] = session_tp_vol / session_vol
        df['vwap_dist'] = df['close'] - df['vwap_line']
        vwap_std = df['vwap_dist'].rolling(20).std().fillna(0)
        df['vwap_band_upper'] = df['vwap_line'] + vwap_std
        df['vwap_band_lower'] = df['vwap_line'] - vwap_std

    return df

def analyze_volume_v2(df):
    """
    Volume Analysis v2 — Dynamic Weighted Scoring + Confirmation Level
    """
    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) >= 2 else last
    signals = []
    scores = {}  # {name: (buy_pts, sell_pts, max_pts)}

    # 1. Cumulative Delta (30pts)
    cd = last['cum_delta']
    if cd > 0:
        scores['delta'] = (30, 0, 30)
        signals.append(f"✅ Volume Delta: +{cd:.0f} (แรงซื้อ)")
    elif cd < 0:
        scores['delta'] = (0, 30, 30)
        signals.append(f"⚠️ Volume Delta: {cd:.0f} (แรงขาย)")
    else:
        scores['delta'] = (0, 0, 30)

    # 2. OBV Trend (20pts)
    if last['obv'] > last['obv_ema']:
        scores['obv'] = (20, 0, 20)
        signals.append("✅ OBV: ↑ แนวโน้มขึ้น")
    else:
        scores['obv'] = (0, 20, 20)
        signals.append("⚠️ OBV: ↓ แนวโน้มลง")

    # 3. Volume Spike + Direction (15pts)
    vr = last['vol_ratio'] if not pd.isna(last.get('vol_ratio', np.nan)) else 1.0
    if last.get('vol_spike', False):
        if last['pdir'] == 1:
            scores['spike'] = (15, 0, 15)
            signals.append(f"✅ Spike: {vr:.2f}x (Bullish)")
        elif last['pdir'] == -1:
            scores['spike'] = (0, 15, 15)
            signals.append(f"⚠️ Spike: {vr:.2f}x (Bearish)")
        else:
            scores['spike'] = (0, 0, 15)
    else:
        scores['spike'] = (0, 0, 15)

    # 4. MFI (10pts)
    mfi = last['mfi'] if not pd.isna(last.get('mfi', np.nan)) else 50
    if mfi < MFI_OVERSOLD:
        scores['mfi'] = (10, 0, 10)
        signals.append(f"✅ MFI: {mfi:.1f} (Oversold)")
    elif mfi > MFI_OVERBOUGHT:
        scores['mfi'] = (0, 10, 10)
        signals.append(f"⚠️ MFI: {mfi:.1f} (Overbought)")
    else:
        scores['mfi'] = (0, 0, 10)
        signals.append(f"🔹 MFI: {mfi:.1f} (Neutral)")

    # 5. A/D + CMF (10pts)
    if last['ad_line'] > last['ad_ema']:
        scores['ad'] = (5, 0, 5); signals.append("✅ A/D: ↑ Accumulation")
    else:
        scores['ad'] = (0, 5, 5); signals.append("⚠️ A/D: ↓ Distribution")
    cmf = last['cmf'] if not pd.isna(last.get('cmf', np.nan)) else 0
    if cmf > 0.05:
        scores['cmf'] = (5, 0, 5); signals.append(f"✅ CMF: {cmf:.3f}")
    elif cmf < -0.05:
        scores['cmf'] = (0, 5, 5); signals.append(f"⚠️ CMF: {cmf:.3f}")
    else:
        scores['cmf'] = (0, 0, 5)

    # 6. ★ NEW: Delta Momentum (10pts)
    dm = last.get('delta_momentum', 0)
    if not pd.isna(dm):
        if dm > 0:
            scores['delta_mom'] = (10, 0, 10)
            signals.append(f"✅ Delta Momentum: +{dm:.0f} (เร่งตัวซื้อ)")
        elif dm < 0:
            scores['delta_mom'] = (0, 10, 10)
            signals.append(f"⚠️ Delta Momentum: {dm:.0f} (เร่งตัวขาย)")
        else:
            scores['delta_mom'] = (0, 0, 10)
    else:
        scores['delta_mom'] = (0, 0, 10)

    # 7. ★ NEW: Volume-Price Divergence (15pts — high value signal)
    vpd = last.get('vp_divergence', 0)
    if vpd == 1:
        scores['divergence'] = (15, 0, 15)
        signals.append("✅ V-P Divergence: Bullish (ราคาลง + Volume ขึ้น)")
    elif vpd == -1:
        scores['divergence'] = (0, 15, 15)
        signals.append("⚠️ V-P Divergence: Bearish (ราคาขึ้น + Volume ลง)")
    else:
        scores['divergence'] = (0, 0, 15)

    # 8. ★ NEW: Consecutive Streak (5pts)
    streak = last.get('streak', 0)
    if streak >= 3:
        scores['streak'] = (5, 0, 5)
        signals.append(f"✅ Streak: {streak} bars ซื้อติด")
    elif streak <= -3:
        scores['streak'] = (0, 5, 5)
        signals.append(f"⚠️ Streak: {abs(streak)} bars ขายติด")
    else:
        scores['streak'] = (0, 0, 5)

    # 9. ★ NEW: Exhaustion Detection (special — reversal signal)
    exh = last.get('exhaustion', 0)
    exhaustion_note = ''
    if exh == 1:
        scores['exhaustion'] = (10, 0, 10)
        exhaustion_note = "⚡ BULLISH EXHAUSTION — แรงขายหมด!"
        signals.append(f"✅ Exhaustion: Bullish (Climax Sell → Reversal Up)")
    elif exh == -1:
        scores['exhaustion'] = (0, 10, 10)
        exhaustion_note = "⚡ BEARISH EXHAUSTION — แรงซื้อหมด!"
        signals.append(f"⚠️ Exhaustion: Bearish (Climax Buy → Reversal Down)")
    else:
        scores['exhaustion'] = (0, 0, 10)

    # Aggregate scores
    total_buy = sum(v[0] for v in scores.values())
    total_sell = sum(v[1] for v in scores.values())
    total_max = sum(v[2] for v in scores.values())

    total = total_buy + total_sell
    buy_pct = (total_buy / total * 100) if total > 0 else 50
    sell_pct = (total_sell / total * 100) if total > 0 else 50

    # Confirmation level (stars)
    active_buy = sum(1 for v in scores.values() if v[0] > 0)
    active_sell = sum(1 for v in scores.values() if v[1] > 0)
    max_active = max(active_buy, active_sell)
    stars = min(5, max_active)

    if buy_pct > 65:
        signal = 'BUY'
    elif sell_pct > 65:
        signal = 'SELL'
    else:
        signal = 'NEUTRAL'

    return {
        'buy_pct': round(buy_pct, 1), 'sell_pct': round(sell_pct, 1),
        'signal': signal, 'buy_score': total_buy, 'sell_score': total_sell,
        'max_score': total_max, 'signals': signals, 'stars': stars,
        'volume_ratio': vr, 'obv': last['obv'],
        'mfi': mfi, 'cmf': cmf,
        'delta_momentum': dm if not pd.isna(dm) else 0,
        'vp_divergence': vpd, 'streak': streak,
        'exhaustion': exh, 'exhaustion_note': exhaustion_note,
        'scores': scores,
    }


# ═══════════════════════════════════════════════════════
# ★ SMC SCALPER v2 — Sequential Chain (Strategy 1)
# ═══════════════════════════════════════════════════════
# Chain: HTF Sweep → BOS → Order Block → Price at OB
#        → LTF MSS → IFVG → ENTRY
# ═══════════════════════════════════════════════════════

def smc_get_swings(df, n=5):
    """หา swing highs/lows ด้วย fractal"""
    highs, lows = [], []
    for i in range(n, len(df) - n):
        wh = df['high'].iloc[i-n:i+n+1].values
        wl = df['low'].iloc[i-n:i+n+1].values
        if df['high'].iloc[i] == max(wh):
            highs.append({'idx': i, 'price': df['high'].iloc[i], 'time': df['time'].iloc[i]})
        if df['low'].iloc[i] == min(wl):
            lows.append({'idx': i, 'price': df['low'].iloc[i], 'time': df['time'].iloc[i]})
    return highs, lows

def smc_detect_bos(df, swings_h, swings_l):
    """
    Break of Structure: ราคาทำ new high (bullish BOS) หรือ new low (bearish BOS)
    Returns list of BOS events
    """
    bos_list = []
    # Bullish BOS: close > previous swing high
    for i in range(1, len(swings_h)):
        sh = swings_h[i]
        prev_sh = swings_h[i-1]
        if sh['price'] > prev_sh['price']:
            bos_list.append({'type': 'BULL_BOS', 'idx': sh['idx'], 'price': sh['price'],
                             'prev_price': prev_sh['price'], 'time': sh['time']})
    # Bearish BOS: close < previous swing low
    for i in range(1, len(swings_l)):
        sl = swings_l[i]
        prev_sl = swings_l[i-1]
        if sl['price'] < prev_sl['price']:
            bos_list.append({'type': 'BEAR_BOS', 'idx': sl['idx'], 'price': sl['price'],
                             'prev_price': prev_sl['price'], 'time': sl['time']})
    bos_list.sort(key=lambda x: x['idx'])
    return bos_list

def smc_chain_scan(symbol, htf_code, ltf_code, htf_name, ltf_name, bars=300):
    """
    Strategy 1 — Sequential Chain:
    Step 1: HTF Liquidity Sweep
    Step 2: HTF Break of Structure after sweep
    Step 3: HTF Order Block (origin of BOS move)
    Step 4: Price returns to Order Block zone
    Step 5: LTF Market Structure Shift inside OB
    Step 6: LTF IFVG forms (confirmation)
    Step 7: Entry signal at IFVG
    """
    df_htf = get_ohlcv(symbol, htf_code, bars)
    df_ltf = get_ohlcv(symbol, ltf_code, bars)

    if df_htf is None or df_ltf is None or len(df_htf) < 50 or len(df_ltf) < 30:
        return {'error': True, 'pair': htf_name + '+' + ltf_name}

    curr_price = df_ltf.iloc[-1]['close']

    # HTF Swings
    sw_h, sw_l = smc_get_swings(df_htf, n=5)
    if len(sw_h) < 3 or len(sw_l) < 3:
        return {'error': True, 'pair': htf_name + '+' + ltf_name}

    # ═══ STEP 1: HTF Liquidity Sweep ═══
    step1 = None
    # Check last 20 bars for sweep
    for i in range(len(df_htf) - 1, max(len(df_htf) - 25, 1), -1):
        bar = df_htf.iloc[i]
        # Bullish sweep: wick below swing low → close above
        for sl in sw_l[-6:]:
            if sl['idx'] < i - 1 and bar['low'] < sl['price'] and bar['close'] > sl['price']:
                step1 = {'dir': 'BULL', 'type': 'Sweep Low', 'level': round(sl['price'], 2),
                          'idx': i, 'detail': 'Swept ' + format(sl['price'], '.2f') + ' → rejected up'}
                break
        if step1: break
        # Bearish sweep: wick above swing high → close below
        for sh in sw_h[-6:]:
            if sh['idx'] < i - 1 and bar['high'] > sh['price'] and bar['close'] < sh['price']:
                step1 = {'dir': 'BEAR', 'type': 'Sweep High', 'level': round(sh['price'], 2),
                          'idx': i, 'detail': 'Swept ' + format(sh['price'], '.2f') + ' → rejected down'}
                break
        if step1: break

    # ═══ STEP 2: HTF Break of Structure ═══
    step2 = None
    bos_list = smc_detect_bos(df_htf, sw_h, sw_l)
    if step1 and bos_list:
        expected_dir = 'BULL_BOS' if step1['dir'] == 'BULL' else 'BEAR_BOS'
        # หา BOS ที่เกิดหลัง sweep
        for bos in reversed(bos_list):
            if bos['idx'] >= step1['idx'] and bos['type'] == expected_dir:
                step2 = {'dir': step1['dir'], 'idx': bos['idx'], 'price': round(bos['price'], 2),
                          'detail': expected_dir.replace('_', ' ') + ' at ' + format(bos['price'], '.2f')}
                break

    # ═══ STEP 3: HTF Order Block ═══
    step3 = None
    if step2:
        bos_idx = step2['idx']
        if step2['dir'] == 'BULL':
            # Bullish OB = last bearish candle before the BOS move
            for i in range(bos_idx - 1, max(bos_idx - 15, 0), -1):
                bar = df_htf.iloc[i]
                if bar['close'] < bar['open']:  # bearish candle
                    ob_high = max(bar['open'], bar['close'])
                    ob_low = min(bar['open'], bar['close'])
                    step3 = {'dir': 'BULL', 'ob_high': round(ob_high, 2), 'ob_low': round(ob_low, 2),
                              'idx': i, 'detail': 'Bull OB ' + format(ob_low, '.2f') + '-' + format(ob_high, '.2f')}
                    break
        else:
            # Bearish OB = last bullish candle before the BOS move
            for i in range(bos_idx - 1, max(bos_idx - 15, 0), -1):
                bar = df_htf.iloc[i]
                if bar['close'] > bar['open']:  # bullish candle
                    ob_high = max(bar['open'], bar['close'])
                    ob_low = min(bar['open'], bar['close'])
                    step3 = {'dir': 'BEAR', 'ob_high': round(ob_high, 2), 'ob_low': round(ob_low, 2),
                              'idx': i, 'detail': 'Bear OB ' + format(ob_low, '.2f') + '-' + format(ob_high, '.2f')}
                    break

    # ═══ STEP 4: Price at Order Block zone ═══
    step4 = None
    if step3:
        margin = (step3['ob_high'] - step3['ob_low']) * 0.3  # 30% buffer
        zone_high = step3['ob_high'] + margin
        zone_low = step3['ob_low'] - margin
        if zone_low <= curr_price <= zone_high:
            step4 = {'dir': step3['dir'], 'in_zone': True,
                      'detail': 'Price ' + format(curr_price, '.2f') + ' IN OB zone ' + format(zone_low, '.2f') + '-' + format(zone_high, '.2f')}
        else:
            dist = min(abs(curr_price - zone_high), abs(curr_price - zone_low))
            step4 = {'dir': step3['dir'], 'in_zone': False,
                      'detail': 'Price ' + format(curr_price, '.2f') + ' → OB ' + format(dist, '.1f') + ' pts away'}

    # ═══ STEP 5: LTF Market Structure Shift ═══
    step5 = None
    ltf_sw_h, ltf_sw_l = smc_get_swings(df_ltf, n=3)
    if step4 and step4.get('in_zone'):
        last_close = df_ltf.iloc[-1]['close']
        last_high = df_ltf.iloc[-1]['high']
        last_low = df_ltf.iloc[-1]['low']
        if step4['dir'] == 'BULL' and ltf_sw_h:
            # Bullish MSS: break above recent LTF swing high
            recent_sh = ltf_sw_h[-1]
            if last_high > recent_sh['price'] and last_close > recent_sh['price']:
                step5 = {'dir': 'BULL', 'level': round(recent_sh['price'], 2),
                          'detail': 'Bull MSS: broke LTF swing ' + format(recent_sh['price'], '.2f')}
        elif step4['dir'] == 'BEAR' and ltf_sw_l:
            recent_sl = ltf_sw_l[-1]
            if last_low < recent_sl['price'] and last_close < recent_sl['price']:
                step5 = {'dir': 'BEAR', 'level': round(recent_sl['price'], 2),
                          'detail': 'Bear MSS: broke LTF swing ' + format(recent_sl['price'], '.2f')}

    # ═══ STEP 6: LTF IFVG ═══
    step6 = None
    if step5 or (step4 and step4.get('in_zone')):
        # Scan last 20 LTF bars for FVG → check if filled → IFVG
        for i in range(len(df_ltf) - 3, max(len(df_ltf) - 25, 2), -1):
            c1 = df_ltf.iloc[i]
            c2 = df_ltf.iloc[i + 1]
            c3 = df_ltf.iloc[i + 2]
            expected = step3['dir'] if step3 else 'BULL'

            if expected == 'BULL' and c3['low'] > c1['high']:
                gap_top = c3['low']; gap_bot = c1['high']
                # Check filled
                filled = False
                for j in range(i + 3, min(i + 15, len(df_ltf))):
                    if df_ltf.iloc[j]['low'] <= gap_bot:
                        filled = True; break
                if filled:
                    step6 = {'dir': 'BULL', 'top': round(gap_top, 2), 'bot': round(gap_bot, 2),
                              'detail': 'IFVG Bull ' + format(gap_bot, '.2f') + '-' + format(gap_top, '.2f') + ' (support)'}
                    break
            elif expected == 'BEAR' and c3['high'] < c1['low']:
                gap_top = c1['low']; gap_bot = c3['high']
                filled = False
                for j in range(i + 3, min(i + 15, len(df_ltf))):
                    if df_ltf.iloc[j]['high'] >= gap_top:
                        filled = True; break
                if filled:
                    step6 = {'dir': 'BEAR', 'top': round(gap_top, 2), 'bot': round(gap_bot, 2),
                              'detail': 'IFVG Bear ' + format(gap_bot, '.2f') + '-' + format(gap_top, '.2f') + ' (resistance)'}
                    break

    # ═══ STEP 7: Entry Signal ═══
    step7 = None
    if step6:
        if step6['dir'] == 'BULL':
            entry = step6['top']  # Buy limit at top of IFVG
            sl = step6['bot'] - 2  # SL below IFVG
            # TP = nearest buyside liquidity (recent swing high)
            tp = ltf_sw_h[-1]['price'] if ltf_sw_h else entry + 30
            rr = round(abs(tp - entry) / max(abs(entry - sl), 0.01), 2)
            step7 = {'dir': 'BULL', 'entry': round(entry, 2), 'sl': round(sl, 2),
                      'tp': round(tp, 2), 'rr': rr,
                      'detail': 'BUY @ ' + format(entry, '.2f') + ' SL:' + format(sl, '.2f') + ' TP:' + format(tp, '.2f') + ' R:R=' + format(rr, '.1f')}
        else:
            entry = step6['bot']
            sl = step6['top'] + 2
            tp = ltf_sw_l[-1]['price'] if ltf_sw_l else entry - 30
            rr = round(abs(entry - tp) / max(abs(sl - entry), 0.01), 2)
            step7 = {'dir': 'BEAR', 'entry': round(entry, 2), 'sl': round(sl, 2),
                      'tp': round(tp, 2), 'rr': rr,
                      'detail': 'SELL @ ' + format(entry, '.2f') + ' SL:' + format(sl, '.2f') + ' TP:' + format(tp, '.2f') + ' R:R=' + format(rr, '.1f')}

    # ═══ Chain Progress ═══
    steps = [step1, step2, step3, step4 if step4 and step4.get('in_zone') else None, step5, step6, step7]
    completed = sum(1 for s in steps if s is not None)
    chain_dir = step1['dir'] if step1 else 'N/A'

    # Phase-based verdict
    if completed >= 7:
        verdict = '🎯 EXECUTE ' + ('BUY' if chain_dir == 'BULL' else 'SELL')
        alert_level = 3; refresh_sec = 10
    elif completed >= 5:
        verdict = '⚡ ENTRY READY'
        alert_level = 2; refresh_sec = 20
    elif step4 and step4.get('in_zone'):
        verdict = '🔥 PRICE AT OB — Monitoring LTF'
        alert_level = 1; refresh_sec = 15
    elif completed >= 3:
        verdict = '📡 HTF SETUP READY — Waiting for Price'
        alert_level = 0; refresh_sec = 30
    else:
        verdict = 'SCANNING (' + str(completed) + '/7)'
        alert_level = 0; refresh_sec = 30

    return {
        'pair': htf_name + ' + ' + ltf_name, 'error': False,
        'steps': {
            '1_sweep': step1, '2_bos': step2, '3_ob': step3,
            '4_at_ob': step4, '5_mss': step5, '6_ifvg': step6, '7_entry': step7,
        },
        'completed': completed, 'chain_dir': chain_dir,
        'verdict': verdict, 'alert_level': alert_level, 'refresh_sec': refresh_sec,
        'curr_price': round(curr_price, 2),
        'htf_name': htf_name, 'ltf_name': ltf_name,
    }


# ═══════════════════════════════════════════════════════
# STREAMLIT PAGE SETUP
# ═══════════════════════════════════════════════════════
st.set_page_config(page_title="GOLD AI PRO v4.1",layout="wide",page_icon="⚡")

st.markdown(f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700&display=swap');
  html,body,[data-testid="stAppViewContainer"]{{background:{C['bg']} !important;font-family:'JetBrains Mono',monospace;}}
  .main,.block-container{{background:{C['bg']} !important;padding-top:5px;}}
  h1,h2,h3,h4,h5,h6,p,label,span,div{{color:{C['white']};}}
  .stMetric{{background:rgba(168,218,255,0.07);border-radius:6px;border:1px solid rgba(168,218,255,0.25);padding:6px;}}
  .stButton>button{{background:#0d1b2e;color:{C['ice']};border:1px solid {C['ice']};border-radius:5px;font-weight:bold;}}
  .stButton>button:hover{{background:{C['ice']};color:#000;}}
  .winter-block{{background:rgba(168,218,255,0.05);border-left:3px solid {C['ice']};padding:10px 16px;border-radius:4px;font-size:0.82em;line-height:1.6;}}
  .hint-buy{{background:rgba(0,255,136,0.12);border-left:3px solid {C['green']};padding:10px 16px;border-radius:4px;}}
  .hint-sell{{background:rgba(255,68,68,0.12);border-left:3px solid {C['red']};padding:10px 16px;border-radius:4px;}}
  .hint-wait{{background:rgba(168,218,255,0.08);border-left:3px solid {C['yellow']};padding:10px 16px;border-radius:4px;}}
  .section-title{{color:{C['ice']};font-size:0.9em;font-weight:700;letter-spacing:1px;text-transform:uppercase;}}
  .fix-tag{{display:inline-block;background:rgba(255,215,0,0.15);border:1px solid {C['gold']};border-radius:3px;padding:1px 6px;font-size:0.65em;color:{C['gold']};margin-left:4px;vertical-align:middle;}}
  .quality-bar{{height:6px;border-radius:3px;margin-top:4px;}}
  [data-testid="stSidebar"]{{background:#080d18 !important;}}
  .vol-buy-signal{{background:rgba(0,255,136,0.15);border:2px solid {C['buy']};border-radius:10px;padding:15px;text-align:center;}}
  .vol-sell-signal{{background:rgba(255,68,68,0.15);border:2px solid {C['sell']};border-radius:10px;padding:15px;text-align:center;}}
  .vol-neutral-signal{{background:rgba(255,255,0,0.1);border:2px solid {C['neutral']};border-radius:10px;padding:15px;text-align:center;}}
  .indicator-box{{background:rgba(0,200,255,0.05);border-left:3px solid {C['cyan']};padding:10px 15px;border-radius:5px;margin:5px 0;}}
</style>
""",unsafe_allow_html=True)

# ═══════════════════════════════════════════════════════
# SIDEBAR
# ═══════════════════════════════════════════════════════
with st.sidebar:
    md(f"""<div style='background:linear-gradient(135deg,#0a1628,#0d2040);border:1px solid {C["ice"]};border-radius:8px;padding:12px;margin-bottom:16px;text-align:center;'>
      <div style='color:{C["ice"]};font-size:1.15em;font-weight:700;'>⚡ GOLD AI PRO</div>
      <div style='color:{C["gold"]};font-size:0.7em;'>v4.2 — Winter Edition · ICT · Institutional</div></div>""")
    md(f"<div style='color:{C['cyan']};font-weight:700;margin-bottom:4px;'>⚙️ SETTINGS</div>")
    symbol_input=st.text_input("Symbol (Trade/Price)",value=SYMBOL)
    SYMBOL=symbol_input.strip(); PROB_SYMBOL=SYMBOL

    md(f"<div style='color:{C['ice']};font-size:0.8em;font-weight:700;'>Winter Options</div>")
    LOOKBACK=st.slider("Lookback (bars)",1,500,250); K_FLOOR=st.slider("ATR K-Floor",0.5,3.0,1.0,0.1)
    ACCOUNT_BALANCE=st.number_input("Account Balance ($)",value=10000,step=1000)
    RISK_PERCENT=st.slider("Risk %",0.5,5.0,1.0,0.1); GATE_THR=st.slider("Chase Gate (%)",20,100,50)
    ADR_CV=st.slider("ADR Filter cv",0.0,2.0,1.0,0.1); CZ_THRESHOLD=st.slider("CZ Threshold",1.0,20.0,6.0,0.5)
    SWING_ORDER=st.slider("Swing Order (Nova HL)",5,30,20)
    VRVP_BINS=st.slider("VRVP Bins",10,50,24)
    auto_refresh=st.checkbox("🔄 Auto Refresh (30s)",value=False)

    st.divider()

    st.divider()
    md(f"<div style='color:{C['gray']};font-size:0.7em;'>🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>")
    if st.button("🔄 Refresh Now",use_container_width=True): st.rerun()


# ═══════════════════════════════════════════════════════
# WINTER EDITION UI
# ═══════════════════════════════════════════════════════
if True:
    md(f"""<div style='background:linear-gradient(135deg,#0a1628,#0d2040,#152050);border:1px solid {C["ice"]};border-radius:8px;
         padding:12px 20px;margin-bottom:8px;'>
      <div style='display:flex;justify-content:space-between;align-items:center;'>
        <div><span style='color:{C["ice"]};font-size:1.3em;font-weight:700;'>❄️ GOLD AI PRO v4.2 · Winter</span>
          <span class='fix-tag'>ATLAS-14</span></div>
        <div style='text-align:right;'><span style='color:{C["gray"]};font-size:0.75em;'>{SYMBOL} · H4 | {datetime.now().strftime('%Y.%m.%d %H:%M')}</span></div>
      </div>
      <div style='font-size:0.72em;color:{C["cyan"]};margin-top:4px;line-height:1.6;'>
        ADR_ATR · Nova(HL={SWING_ORDER}) · Lk={LOOKBACK} [2ADR] · CZ thr={CZ_THRESHOLD}
      </div>
    </div>""")

    df_h4=get_ohlcv(SYMBOL,TIMEFRAME,BARS); df_d=get_daily_ohlcv(SYMBOL,400)
    df_w=get_weekly_ohlcv(SYMBOL,60); df_m=get_monthly_ohlcv(SYMBOL,36)
    df_d_prob=df_d if PROB_SYMBOL==SYMBOL else (get_daily_ohlcv(PROB_SYMBOL,400) or df_d)
    if any(x is None for x in [df_h4,df_d,df_w,df_m]): st.error("❌ Cannot fetch data"); st.stop()

    last=df_h4.iloc[-1]; curr_price=round(last['close'],2)
    winter=get_winter_levels(df_d,df_w,df_m); d_piv=winter['D']; mr_ms=calc_mr_ms(d_piv)
    adr,adr_pctile=calc_adr(df_d,ADR_BASE); atr_val,_=calc_atr_wilder(df_h4,ATR_PERIOD); atr_d1_val,_=calc_atr_wilder(df_d,ATR_PERIOD)
    vwap_price,vwap_delta,vwap_b1u,vwap_b1d,vwap_b2u,vwap_b2d=calc_vwap(df_h4); vwap_zone=get_vwap_zone(vwap_price,d_piv,mr_ms)
    cz_list=find_cz(winter,threshold=CZ_THRESHOLD)
    long_stop,short_stop,atr_floor=calc_atr_stop(curr_price,atr_d1_val,K_FLOOR)
    buf_r2,buf_s2,delta_r2,delta_s2=calc_anti_chase(d_piv,ANTI_CHASE_PCT)
    cl_pct,used_pct,live_pct=calc_reach(df_d,adr)
    probs,prob_eligible,prob_total=calc_level_probs(df_d_prob,d_piv,mr_ms,LOOKBACK,ADR_CV,ADR_BASE)
    step_probs_rolling=calc_step_probs(df_d_prob,d_piv,LOOKBACK,ADR_CV,ADR_BASE)
    step_probs_touch=calc_step_from_touch_probs(probs)
    p_up,p_down,bias=calc_prob_hl(df_d_prob,LOOKBACK,adr)

    # ★ PROBABILITY MATRIX — static mode (no cv filter)
    mx_probs, mx_eligible, mx_total = calc_matrix_probs(df_d_prob, d_piv, mr_ms, LOOKBACK)
    mx_steps = calc_matrix_steps(df_d_prob, d_piv, LOOKBACK)
    mx_step_touch = calc_step_from_touch_probs(mx_probs)
    mx_up, mx_down, mx_bias = calc_prob_hl(df_d_prob, LOOKBACK, None)  # no adr filter
    trend_dir,trend_pat=detect_trend(df_h4,n=SWING_ORDER)
    ms = detect_market_structure(df_h4, n=SWING_ORDER)  # Full market structure
    mtf_data=mtf_trend(SYMBOL)
    signal,confidence,bull_sc,bear_sc,rsi_v,reasons=score_signal(df_h4,d_piv,mr_ms,trend_dir,p_up)
    hint,hint_detail=generate_hint(signal,trend_dir,p_up,p_down,confidence,live_pct,GATE_THR)
    context_str=get_context(curr_price,d_piv,mr_ms,trend_dir)

    # ★ 14 ATLAS-aligned calculations
    vr_val = calc_vr(df_d, adr)                                         # [1] VR
    rw_val = calc_rw(df_d, LOOKBACK)                                     # [2] RW
    sess_active, sess_overlap, sess_name = calc_session_status()          # [3] SESS
    yest_close = df_d.iloc[-2]['close']
    u_step, d_step = calc_step_count(curr_price, d_piv, mr_ms, yest_close)  # [4] Step
    near_name, near_dist = calc_nearest_pivot(curr_price, d_piv, mr_ms)   # [5] Near
    live_probs = calc_live_probs(curr_price, d_piv, mr_ms, probs, adr)   # [6] UpNow/DnNow
    vwap_dir, vwap_dir_delta = calc_vwap_direction(df_h4, n=5)            # [7] VWAP Dir
    conf_label = map_confidence(confidence)                               # [8] Conf label
    time_status = calc_time_status()                                      # [9] Time status
    news_status, news_msg, news_event = check_news_filter()               # [NEW] News filter
    vol_regime, vol_scale = detect_volatility_regime(adr, adr_pctile)     # [NEW] Volatility regime
    chase_on, adaptive_on = get_chase_adaptive(GATE_THR, ADR_CV)          # [10] Chase/Adaptive
    entry_ref = curr_price                                                # [11] Entry ref
    defs_str = get_defs_string(ADR_CV, LOOKBACK)                          # [12] Defs
    # ★ Trade Stats (single call — replaces calc_hit_rate + calc_risk_metrics)
    _mt5_deals = get_mt5_deal_history(SYMBOL, days=30)
    trade_stats = calc_full_trade_stats(TRADE_LOG_FILE, _mt5_deals)
    hit_wins = trade_stats['wins']
    hit_total = trade_stats['total']
    hit_rate = trade_stats['win_rate']
    risk_m = {
        'sharpe': trade_stats['sharpe'],
        'profit_factor': trade_stats['profit_factor'],
        'max_dd': trade_stats['max_drawdown'],
        'expectancy': trade_stats['expectancy'],
        'source': f"Trade Log ({trade_stats['total']} trades)" if trade_stats['total'] > 0 else 'N/A',
    }
    rw_status = calc_rw_status(vr_val)                                    # [14] RW status
    sess_tag = 'Y' if sess_active else 'N'

    # ★ FIBONACCI D1+W1 Stable System
    fib_levels, fib_swings = build_stable_fib_table(
        df_d, df_w, df_d_prob, d_piv, mr_ms,
        lookback=LOOKBACK, adr_cv=ADR_CV, adr_base=ADR_BASE, cz_thr=CZ_THRESHOLD
    )

    # ★ TD Sequential (H4 + MTF)
    td_h4 = calc_td_sequential(df_h4)
    td_mtf = td_multi_tf(SYMBOL)

    # ★ Moving Average System (H4)
    ma_sys = calc_ma_system(df_h4, ema_periods=[9, 21, 50, 200], sma_periods=[20, 50, 100, 200])

    # ★ ICT Zones (FVG + IFVG + OB + Demand/Supply on H4 + D1)
    ict_zones = ict_scan_all(df_h4, df_d, ms, d_piv, mr_ms, fib_levels, curr_price, adr, vol_scale)

    # ★ VRVP (Volume Range Visible Profile on H4)
    if 'VRVP_BINS' not in dir(): VRVP_BINS = 24
    vrvp = calc_vrvp(df_h4, bins=VRVP_BINS)

    # ★ MARKET MODE + SNIPER/FLOW SCANNER
    market_mode = detect_market_mode(ms, vol_regime, sess_name, sess_active, adr_pctile,
                                      trend_dir, trend_pat, curr_price, d_piv)
    # Scan setups based on mode
    df_m15 = get_ohlcv(SYMBOL, mt5.TIMEFRAME_M15, 100)
    sniper_setup = scan_sniper_setup(df_m15, ms, fib_levels, ict_zones, curr_price, atr_val) if market_mode['mode'] in ['SNIPER','FLOW'] else None
    flow_setup = scan_flow_setup(df_m15, ms, fib_levels, curr_price, atr_val) if market_mode['mode'] in ['FLOW','SNIPER'] else None

    if signal=='BUY': entry_p=curr_price;sl_p=curr_price-atr_floor;tp1_p=d_piv['R1'];tp2_p=d_piv['R2'];tp3_p=d_piv['R3']
    elif signal=='SELL': entry_p=curr_price;sl_p=curr_price+atr_floor;tp1_p=d_piv['S1'];tp2_p=d_piv['S2'];tp3_p=d_piv['S3']
    else: entry_p=sl_p=tp1_p=tp2_p=tp3_p=0
    lot=lot_size_calc(entry_p,sl_p) if signal!='WAIT' else 0

    c1,c2,c3,c4,c5=st.columns([2,2,1.5,1.5,1.5])
    c1.metric("💰 GOLD",f"${curr_price:,.2f}",delta=f"{curr_price-df_h4.iloc[-2]['close']:+.2f}")
    hint_color=C['green'] if hint=='BUY' else C['red'] if hint=='SELL' else C['yellow']
    c2.markdown(f"<div style='text-align:center;padding:6px;'><div style='color:{C['gray']};font-size:0.7em;'>HINT</div><div style='color:{hint_color};font-size:2em;font-weight:700;'>{hint}</div><div style='color:{C['gray']};font-size:0.65em;'>{hint_detail}</div></div>",unsafe_allow_html=True)
    c3.metric("📊 ATR D1",f"${atr_d1_val:.2f}"); c4.metric("📈 ADR(5)",f"${adr:.2f}",delta=f"P{adr_pctile:.0f}%")
    c5.metric("🎯 Conf",f"{confidence}%",delta=f"B:{bull_sc}/S:{bear_sc}")
    st.divider()

    col_l,col_r=st.columns([1.1,1])
    with col_l:
        md(f"<div class='section-title'>❄️ WINTER PIVOT LEVELS (D/W/M)</div>")
        d=winter['D'];wl=winter['W'];ml=winter['M']
        md(f"""<div class='winter-block'>{Ice('Winter:')} D P={Go(format(d['P'],".1f"))} S1={R(format(d['S1'],".1f"))} R1={G(format(d['R1'],".1f"))}<br>
          &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;W P={Go(format(wl['P'],".1f"))} S1={R(format(wl['S1'],".1f"))} R1={G(format(wl['R1'],".1f"))}<br>
          &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;M P={Go(format(ml['P'],".1f"))} S1={R(format(ml['S1'],".1f"))} R1={G(format(ml['R1'],".1f"))}</div>""")
        md(f"<br><div class='section-title'>📍 CZ <span class='fix-tag'>thr={CZ_THRESHOLD}</span></div>")
        if cz_list:
            for i,cz in enumerate(cz_list[:4]):
                cz_lo=f"{cz['low']:.2f}"; cz_hi=f"{cz['high']:.2f}"; cz_d=f"dist={cz['dist']:.2f}"
                md(f"<div style='font-size:0.78em;padding:2px 6px;'>{Ice(f'CZ{i+1}')} {Y(cz['label'])}: {G(cz_lo)}-{G(cz_hi)} [{Cy(cz_d)}]</div>")
        else: md(f"<div style='font-size:0.75em;color:{C['gray']};'>No CZ detected</div>")
    with col_r:
        md(f"<div class='section-title'>🧠 HINT ANALYSIS</div>")
        hcss='hint-buy' if hint=='BUY' else 'hint-sell' if hint=='SELL' else 'hint-wait'
        tcol=C['green'] if trend_dir=='UP' else C['red'] if trend_dir=='DOWN' else C['yellow']
        rs=Y('[EARLY]') if live_pct<50 else colored('[MID]',C['orange']) if live_pct<80 else R('[LATE]')
        tfr=" | ".join([f"{k}={G(v) if v=='UP' else R(v) if v in ['DOWN','DN'] else Y(v)}" for k,v in mtf_data.items()])
        # [3] SESS color
        sess_col = C['green'] if sess_active else C['red']
        # [7] VWAP Dir color
        vdir_col = C['green'] if vwap_dir=='Up' else C['red'] if vwap_dir=='Down' else C['gray']
        # [8] Conf color
        conf_col = C['green'] if conf_label=='High' else C['yellow'] if conf_label=='Med' else C['red']
        # [9] Time color
        time_col = C['green'] if time_status=='OPEN' else C['red'] if time_status=='CLOSED' else C['yellow']
        md(f"""<div class='{hcss}' style='font-size:0.76em;line-height:1.75;'>
          {Ice('HINT:')} {colored(hint,hint_color)} SESS={colored(sess_tag,sess_col)} · {colored(hint_detail,C['gray'])}<br>
          {Ice('Time:')} {colored(time_status,time_col)} &nbsp;|&nbsp;
          {Ice('Step:')} U {Go(str(u_step))} / D {Go(str(d_step))} &nbsp;|&nbsp;
          {Ice('Trend(H4):')} {colored(trend_dir,tcol)} ({trend_pat})<br>
          {Ice('Structure:')} {colored(str(ms['bos_count']),C['green'] if ms['bos_dir']=='BULL' else C['red'])} BOS {colored(ms['bos_dir'],tcol)} &nbsp;|&nbsp;
          Phase: {colored(ms['phase'],C['green'] if ms['phase']=='IMPULSE' else C['yellow'] if ms['phase']=='CORRECTION' else C['gray'])} &nbsp;|&nbsp;
          Str: {colored(str(ms['strength'])+'/100',C['green'] if ms['strength']>=60 else C['yellow'] if ms['strength']>=35 else C['red'])}
          {colored(' ⚠️CHoCH@'+format(ms['choch_price'],'.2f'),C['orange']) if ms['choch'] else ''}<br>
          {Ice('Lk=')}{SWING_ORDER} {Ice('Near=')}{Go(near_name)} &nbsp;|&nbsp;
          {Ice('Vol:')} VR={Go(format(vr_val,'.2f'))} &nbsp;|&nbsp;
          {Ice('Conf:')} {colored(conf_label,conf_col)}<br>
          {Ice('Reach:')} cl {cl_pct:.1f}% | used {used_pct:.1f}% | live {live_pct:.1f}% {rs}<br>
          {Ice('VWAP=')}{vwap_price:.2f} Δ={vwap_delta:+.2f} &nbsp;|&nbsp;
          Dir:{colored(vwap_dir,vdir_col)} &nbsp;|&nbsp;
          Zone: {Y(vwap_zone)}<br>
          {Ice('VWAP Bands:')} {Gy(f'-2σ={vwap_b2d:.2f}')} {Cy(f'-1σ={vwap_b1d:.2f}')} {Go(f'VWAP={vwap_price:.2f}')} {Cy(f'+1σ={vwap_b1u:.2f}')} {Gy(f'+2σ={vwap_b2u:.2f}')}<br>
          {Ice('Gate thr ')}{GATE_THR}% * Chase:{Go('ON' if chase_on else 'OFF')} * Adaptive:{Go('ON' if adaptive_on else 'OFF')} &nbsp;|&nbsp;
          RW:{Y(rw_status)}<br>
          {Ice('News:')} {colored(news_msg, C['red'] if news_status=='DANGER' else C['yellow'] if news_status=='CAUTION' else C['green'])}<br>
          {Ice('Vol Regime:')} {colored(vol_regime+' (×'+format(vol_scale,'.1f')+')', C['red'] if vol_regime=='EXTREME' else C['yellow'] if vol_regime=='HIGH' else C['green'] if vol_regime=='NORMAL' else C['gray'])}<br>
          {colored(context_str,C['ice'])}<br>
          {Ice('TF:')} {tfr}
        </div>""")
    st.divider()

    md(f"<div class='section-title'>🔧 ATR / ADR</div>")
    ca,cb=st.columns(2)
    with ca:
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Ice('Ref ADR(B=5)=')}{adr:.2f} (P{adr_pctile:.0f}%) | {Ice('ATR(14,D1 Wilder)=')}{Go(f'{atr_d1_val:.2f}')} | {Ice('ATR H4=')}{Gy(f'{atr_val:.2f}')}<br>
          {Ice('K-Floor ATR×K (K=')}{K_FLOOR:.2f}{Ice(')')} = {Go(f'{atr_floor:.2f}')}<br>
          {Ice('ATR Stop')} (Entry=Last {Go(format(entry_ref,'.2f'))}):<br>
          &nbsp;&nbsp; {G('Long')} {G(f'{long_stop:.2f}')} &nbsp;|&nbsp; {R('Short')} {R(f'{short_stop:.2f}')}<br>
          {Ice('Anti-chase:')} R2 ±{buf_r2:.2f} (~0.200%) | S2 ±{buf_s2:.2f} (~0.200%)<br>
          {Ice('Δ to R2:')} {G(f'{delta_r2:.2f}')} &nbsp;&nbsp; {Ice('Δ to S2:')} {R(f'{delta_s2:.2f}')}
        </div>""")
    with cb:
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Ice('P=')}{Go(format(d_piv['P'],".2f"))} | {G('R1=')}{d_piv['R1']:.2f} {G('R2=')}{d_piv['R2']:.2f} {G('R3=')}{d_piv['R3']:.2f}<br>
          {R('S1=')}{d_piv['S1']:.2f} {R('S2=')}{d_piv['S2']:.2f} {R('S3=')}{d_piv['S3']:.2f}<br>
          {Ice('MR1=')}{mr_ms['MR1']:.2f} {Ice('MR2=')}{mr_ms['MR2']:.2f} {Ice('MR3=')}{mr_ms['MR3']:.2f}<br>
          {Y('MS1=')}{mr_ms['MS1']:.2f} {Y('MS2=')}{mr_ms['MS2']:.2f} {Y('MS3=')}{mr_ms['MS3']:.2f}
        </div>""")
    st.divider()

    # ★ NEW ROW: LIVE PROBABILITY (UpNow/DnNow) + System Status
    md(f"<div class='section-title'>⚡ PROBABILITY (LIVE UPDATE)</div>")
    lp_l, lp_r = st.columns(2)
    with lp_l:
        lp = live_probs
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
          {Ice('── UpNow (Live) ──')}<br>
          {G('▲')} R1 → {G(format(lp['R1'],'.1f')+'%')} &nbsp; MR1 → {G(format(lp['MR1'],'.1f')+'%')}<br>
          {G('▲')} R2 → {G(format(lp['R2'],'.1f')+'%')} &nbsp; MR2 → {G(format(lp['MR2'],'.1f')+'%')}<br>
          {G('▲')} R3 → {G(format(lp['R3'],'.1f')+'%')} &nbsp; MR3 → {G(format(lp['MR3'],'.1f')+'%')}<br>
          {Ice('── DnNow (Live) ──')}<br>
          {R('▼')} S1 → {R(format(lp['S1'],'.1f')+'%')} &nbsp; MS1 → {R(format(lp['MS1'],'.1f')+'%')}<br>
          {R('▼')} S2 → {R(format(lp['S2'],'.1f')+'%')} &nbsp; MS2 → {R(format(lp['MS2'],'.1f')+'%')}<br>
          {R('▼')} S3 → {R(format(lp['S3'],'.1f')+'%')} &nbsp; MS3 → {R(format(lp['MS3'],'.1f')+'%')}
        </div>""")
    with lp_r:
        # Sharpe color
        sh_col = C['green'] if risk_m['sharpe'] > 1 else C['yellow'] if risk_m['sharpe'] > 0 else C['red']
        # Profit Factor color
        pf_col = C['green'] if risk_m['profit_factor'] > 1.5 else C['yellow'] if risk_m['profit_factor'] > 1 else C['red']
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
          {Ice('── System Status ──')}<br>
          {Ice('VR=')} {Go(format(vr_val,'.2f'))} &nbsp;|&nbsp; {Ice('RW=')} {Y(format(rw_val,'.1f'))} ({Y(rw_status)})<br>
          {Ice('Session:')} {colored(sess_name, C['green'] if sess_active else C['red'])} ({sess_tag}) &nbsp;|&nbsp;
          {'🔥 ' + colored('OVERLAP',C['gold']) if sess_overlap else ''}<br>
          {Ice('Defs:')} {Y(defs_str)}<br>
          {Ice('Hit=')} {Go(format(hit_rate,'.1f')+'%')} ({hit_wins}/{hit_total})<br>
          {Ice('── Risk Metrics ──')}<br>
          {Ice('Sharpe=')} {colored(format(risk_m['sharpe'],'.2f'),sh_col)} &nbsp;|&nbsp;
          {Ice('PF=')} {colored(format(risk_m['profit_factor'],'.2f'),pf_col)} &nbsp;|&nbsp;
          {Ice('MaxDD=')} {R(format(risk_m['max_dd'],'.2f'))}<br>
          {Ice('Exp=')} {Go(format(risk_m['expectancy'],'.2f'))} &nbsp;|&nbsp;
          {Gy(risk_m['source'])}
        </div>""")
    st.divider()

    md(f"<div class='section-title'>📊 PROBABILITIES</div>")
    cp1,cp2=st.columns(2)
    with cp1:
        p=probs
        md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.8;'>
          {Ice(f'── Touch Prob · Lk={LOOKBACK} b={prob_eligible} e={prob_total} cv={ADR_CV:.1f} ──')}<br>
          {G('▲')} MR1={G(str(p['pMR1'])+"%")} R1={G(str(p['pR1'])+"%")} MR2={G(str(p['pMR2'])+"%")} R2={G(str(p['pR2'])+"%")}<br>
          {G('▲')} MR3={G(str(p['pMR3'])+"%")} R3={G(str(p['pR3'])+"%")}<br>
          {R('▼')} MS1={R(str(p['pMS1'])+"%")} S1={R(str(p['pS1'])+"%")} MS2={R(str(p['pMS2'])+"%")} S2={R(str(p['pS2'])+"%")}<br>
          {R('▼')} MS3={R(str(p['pMS3'])+"%")} S3={R(str(p['pS3'])+"%")}<br>
          {Y('● pPivot=')} {Y(str(p.get('pPivot',0))+"%")}<br>
          {Ice('Prob(H/L):')} {G(f'{p_up:.1f}')}% / {R(f'{p_down:.1f}')}% Q={Y(bias)}</div>""")
    with cp2:
        spt=step_probs_touch; sr=step_probs_rolling
        md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.8;'>
          {Ice('── Step Extension (Touch-Ratio) ──')}<br>
          {G('▲ R1→R2')} {spt['up_r1r2']:.1f}% [n={sr['base_r1r2']}] | {G('R2→R3')} {spt['up_r2r3']:.1f}%<br>
          {G('▲ MR1→MR2')} {spt['up_mr1mr2']:.1f}% | {G('MR2→MR3')} {spt['up_mr2mr3']:.1f}%<br>
          {R('▼ S1→S2')} {spt['dn_s1s2']:.1f}% [n={sr['base_s1s2']}] | {R('S2→S3')} {spt['dn_s2s3']:.1f}%<br>
          {R('▼ MS1→MS2')} {spt['dn_ms1ms2']:.1f}% | {R('MS2→MS3')} {spt['dn_ms2ms3']:.1f}%<br><br>
          {Ice('RSI:')} {colored(f'{rsi_v:.1f}',C['red'] if rsi_v>65 else C['green'] if rsi_v<35 else C['white'])}
          | Bull:{bull_sc} Bear:{bear_sc}</div>""")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ PROBABILITY MATRIX — Static (เทียบ Matrix system)
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>🎲 PROBABILITY MATRIX</div>")
    mx_l, mx_r = st.columns(2)
    m = mx_probs
    ms_t = mx_step_touch
    qe_lines, magnet1, magnet2 = gen_quick_edge(curr_price, d_piv, mr_ms, m, mx_steps)
    one_line = gen_one_line_summary(curr_price, d_piv, p_up, p_down,
                                    mx_steps.get('up_r1r2', 0), mx_steps.get('dn_s1s2', 0))

    with mx_l:
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Go('Pivot =')} {Go(format(d_piv['P'],'.2f'))} &nbsp;|&nbsp; {Gy(f'Lk={LOOKBACK} n={mx_eligible} (static)')}<br>
          {Ice('════ UPSIDE — TOUCH PROB ════')}<br>
          &nbsp; {Go(format(mr_ms['MR1'],'.2f'))} (MR1) → {G(str(m['pMR1'])+"%")}<br>
          &nbsp; {Go(format(d_piv['R1'],'.2f'))} (R1) &nbsp;→ {G(str(m['pR1'])+"%")}<br>
          &nbsp; {Go(format(mr_ms['MR2'],'.2f'))} (MR2) → {G(str(m['pMR2'])+"%")}<br>
          &nbsp; {Go(format(d_piv['R2'],'.2f'))} (R2) &nbsp;→ {G(str(m['pR2'])+"%")}<br>
          &nbsp; {Go(format(mr_ms['MR3'],'.2f'))} (MR3) → {G(str(m['pMR3'])+"%")}<br>
          &nbsp; {Go(format(d_piv['R3'],'.2f'))} (R3) &nbsp;→ {G(str(m['pR3'])+"%")}<br>
          {Ice('Step Extension')}<br>
          &nbsp; R1 → R2 ≈ {G(format(ms_t['up_r1r2'],'.1f')+'%')}<br>
          &nbsp; R2 → R3 ≈ {G(format(ms_t['up_r2r3'],'.1f')+'%')}<br>
          {Ice('════ DOWNSIDE — TOUCH PROB ════')}<br>
          &nbsp; {Go(format(mr_ms['MS1'],'.2f'))} (MS1) → {R(str(m['pMS1'])+"%")}<br>
          &nbsp; {Go(format(d_piv['S1'],'.2f'))} (S1) &nbsp;→ {R(str(m['pS1'])+"%")}<br>
          &nbsp; {Go(format(mr_ms['MS2'],'.2f'))} (MS2) → {R(str(m['pMS2'])+"%")}<br>
          &nbsp; {Go(format(d_piv['S2'],'.2f'))} (S2) &nbsp;→ {R(str(m['pS2'])+"%")}<br>
          &nbsp; {Go(format(mr_ms['MS3'],'.2f'))} (MS3) → {R(str(m['pMS3'])+"%")}<br>
          &nbsp; {Go(format(d_piv['S3'],'.2f'))} (S3) &nbsp;→ {R(str(m['pS3'])+"%")}<br>
          {Ice('Step Extension')}<br>
          &nbsp; S1 → S2 ≈ {R(format(ms_t['dn_s1s2'],'.1f')+'%')}<br>
          &nbsp; S2 → S3 ≈ {R(format(ms_t['dn_s2s3'],'.1f')+'%')}
        </div>""")

    with mx_r:
        bal_col = C['green'] if p_up > p_down + 5 else C['red'] if p_down > p_up + 5 else C['yellow']
        bal_txt = 'แตะฝั่งบนได้เปรียบชัดเจนกว่า' if p_up > p_down + 5 else 'แตะฝั่งล่างได้เปรียบชัดเจนกว่า' if p_down > p_up + 5 else 'ทั้งสองฝั่งใกล้เคียง'
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Ice('════ BALANCE READ ════')}<br>
          • Up Hit Rate = {G(format(p_up,'.1f')+'%')}<br>
          • Down Hit Rate = {R(format(p_down,'.1f')+'%')}<br>
          &nbsp; {colored(bal_txt, bal_col)}<br><br>
          {Ice('════ QUICK EDGE ════')}<br>""")
        for qe in qe_lines:
            md(f"&nbsp; {qe}<br>")
        md(f"""<br>{Ice('════ ONE-LINE SUMMARY ════')}<br>
          {colored(one_line, C['gold'])}<br><br>
          {Ice('════ ATLAS vs MATRIX ════')}<br>
          {Gy('ATLAS (cv='+format(ADR_CV,'.1f')+'):')} {G(format(p_up,'.1f'))}% / {R(format(p_down,'.1f'))}% n={prob_eligible}<br>
          {Gy('Matrix (static):')} {G(format(mx_up,'.1f'))}% / {R(format(mx_down,'.1f'))}% n={mx_eligible}
        </div>""")
    st.divider()

    # ★ FIBONACCI v3 — Multi-Structure · Liquidity Zone
    md(f"<div class='section-title'>📐 FIBONACCI v3 · Multi-Structure</div>")
    d1s = fib_swings.get('d1', {})
    w1s = fib_swings.get('w1', {})
    structs = fib_swings.get('structures', {})
    trend_aligned = fib_swings.get('trend_align', False)

    d1_ok = d1s.get('high') is not None
    w1_ok = w1s.get('high') is not None

    if d1_ok or w1_ok:
        # Structure overview
        struct_parts = []
        for sname, sdata in structs.items():
            if sdata.get('high') is None: continue
            sc = C['green'] if sdata['dir'] == 'UP' else C['red']
            valid_tag = ' ✓' if sdata.get('valid') else ''
            struct_parts.append(
                f"{Ice(sname.upper()+'('+str(sdata['bars'])+')')}: "
                f"{colored(sdata['dir']+valid_tag, sc)}"
            )
        align_col = C['green'] if trend_aligned else C['yellow']
        align_txt = '✅ ALIGNED' if trend_aligned else '⚠️ MIXED'

        md(f"""<div style='font-size:0.74em;margin-bottom:8px;padding:6px 10px;background:rgba(255,255,255,0.02);border-radius:6px;'>
          {' &nbsp;|&nbsp; '.join(struct_parts)}<br>
          {Ice('Trend Align:')} {colored(align_txt, align_col)}
          {'  &nbsp;|&nbsp; ' + Ice('W1:') + ' ' + colored(w1s['dir'], C['green'] if w1s['dir']=='UP' else C['red']) if w1_ok else ''}
        </div>""")

        # ── Reliable Zones (★★★+ = multi-structure confluence) ──
        golden = [lv for lv in fib_levels if lv['stars'] >= 3 or lv.get('zone_name') == 'GOLDEN']
        reliable = [lv for lv in fib_levels if lv['stars'] >= 2 and lv not in golden]
        other = [lv for lv in fib_levels if lv['stars'] < 2 and lv not in golden]

        # Golden Zone highlight
        if golden:
            md(f"""<div style='color:{C['gold']};font-weight:700;font-size:0.85em;margin-bottom:4px;'>
               🏆 GOLDEN ZONES — High Confluence ({len(golden)} levels)</div>""")
            for lv in golden:
                stars_txt = '★' * min(lv['stars'], 5)
                src_tags = ''
                src_colors = {'MAJOR': C['cyan'], 'INTER': C['purple'], 'MINOR': C['green'], 'W1': C['gold']}
                for s in lv.get('sources', []):
                    sc = src_colors.get(s, C['gray'])
                    src_tags += f"<span style='display:inline-block;border:1px solid {sc};border-radius:3px;padding:0 4px;font-size:0.8em;color:{sc};margin-right:2px;'>{s}</span>"
                p_col = C['green'] if lv['prob'] >= 55 else C['yellow'] if lv['prob'] >= 30 else C['red']
                zone_name = lv.get('zone_name', '')
                zn_col = C['gold'] if zone_name == 'GOLDEN' else C['orange'] if zone_name == 'DEEP' else C['gray']
                near = abs(curr_price - lv['price']) < adr * 0.12
                near_tag = colored(' ◄ NEAR', C['gold']) if near else ''
                piv_tag = ' × ' + colored(lv['piv_match'], C['gold']) if lv.get('piv_match') else ''
                imp_tag = ' ⚡' if lv.get('impulse_valid') else ''

                md(f"""<div style='font-size:0.76em;padding:5px 10px;margin:3px 0;
                     background:rgba(255,215,0,0.06);border-left:3px solid {C['gold']};
                     border-radius:0 6px 6px 0;'>
                  <div style='display:flex;justify-content:space-between;'>
                    <span>{colored(stars_txt, C['gold'])} {colored(zone_name, zn_col)} {Ice(lv['label'])}
                    = {Go(format(lv['price'],'.2f'))}{piv_tag}{near_tag}{imp_tag}</span>
                    <span>{src_tags} Touch:{colored(str(lv['prob'])+'%', p_col)}</span>
                  </div>
                  <div style='font-size:0.8em;color:{C["gray"]};'>
                    Zone: {Go(format(lv.get('zone_low',0),'.2f'))} – {Go(format(lv.get('zone_high',0),'.2f'))}
                    ({lv.get('struct_count',1)} structures)
                  </div>
                </div>""")

        if reliable:
            md(f"<div style='color:{C['cyan']};font-weight:700;font-size:0.82em;margin:8px 0 4px 0;'>"
               f"📊 RELIABLE ({len(reliable)} levels · ★★)</div>")
            for lv in reliable:
                stars_txt = '★' * lv['stars']
                p_col = C['green'] if lv['prob'] >= 55 else C['yellow'] if lv['prob'] >= 30 else C['red']
                piv_tag = ' × ' + colored(lv['piv_match'], C['gold']) if lv.get('piv_match') else ''
                md(f"""<div style='font-size:0.74em;padding:3px 10px;margin:2px 0;border-left:2px solid {C['cyan']};'>
                  {colored(stars_txt, C['gold'])} {Ice(lv['label'])} = {Go(format(lv['price'],'.2f'))}{piv_tag}
                  Touch:{colored(str(lv['prob'])+'%', p_col)}
                </div>""")

        if not golden and not reliable:
            md(f"<div style='color:{C['gray']};font-size:0.78em;'>ไม่พบ confluence zone — รอ structure ใหม่</div>")

        if other:
            with st.expander(f"📋 Single-Structure ({len(other)} levels)"):
                for lv in other:
                    src = ', '.join(lv.get('sources', ['?']))
                    md(f"<div style='font-size:0.7em;'>{Ice(lv['label'])} {Go(format(lv['price'],'.2f'))} [{src}] T:{lv['prob']}%</div>")
    else:
        md(f"<div style='color:{C['gray']};font-size:0.78em;'>Fibonacci: Insufficient swing data</div>")
    st.divider()

    # ★ TD SEQUENTIAL SECTION
    md(f"<div class='section-title'>🔢 TD SEQUENTIAL (DeMark)</div>")
    td_l, td_r = st.columns([1.2, 1])

    with td_l:
        # H4 primary display
        td = td_h4
        # Setup bar visualization
        setup_c = td['setup_count']
        setup_t = td['setup_type']
        cd_c = td['countdown_count']
        cd_t = td['countdown_type']
        sig = td['signal']
        perf = td['perfect']

        # Signal color/icon
        if 'BUY' in sig:
            sig_col = C['green']
            sig_icon = '🟢'
            sig_txt = sig.replace('_', ' ').replace('BUY ', 'BUY Setup ')
        elif 'SELL' in sig:
            sig_col = C['red']
            sig_icon = '🔴'
            sig_txt = sig.replace('_', ' ').replace('SELL ', 'SELL Setup ')
        elif 'NEAR' in sig:
            sig_col = C['yellow']
            sig_icon = '⏳'
            sig_txt = sig.replace('_', ' ').replace('NEAR ', 'ใกล้ ')
        else:
            sig_col = C['gray']
            sig_icon = '⚪'
            sig_txt = 'No Signal'

        # Setup count dots (1-9)
        dots_html = ''
        if setup_c > 0:
            is_buy_setup = 'BUY' in setup_t
            dot_col = C['green'] if is_buy_setup else C['red']
            for j in range(1, 10):
                if j <= setup_c:
                    dots_html += f"<span style='display:inline-block;width:18px;height:18px;border-radius:50%;background:{dot_col};color:#000;font-size:0.65em;text-align:center;line-height:18px;margin:1px;font-weight:700;'>{j}</span>"
                else:
                    dots_html += f"<span style='display:inline-block;width:18px;height:18px;border-radius:50%;background:rgba(255,255,255,0.08);color:{C['gray']};font-size:0.65em;text-align:center;line-height:18px;margin:1px;'>{j}</span>"

        # Countdown dots (1-13) if active
        cd_dots = ''
        if td['active_countdown'] and cd_c > 0:
            cd_col = C['green'] if 'BUY' in cd_t else C['red']
            for j in range(1, 14):
                if j <= cd_c:
                    cd_dots += f"<span style='display:inline-block;width:16px;height:16px;border-radius:3px;background:{cd_col};color:#000;font-size:0.6em;text-align:center;line-height:16px;margin:1px;font-weight:700;'>{j}</span>"
                else:
                    cd_dots += f"<span style='display:inline-block;width:16px;height:16px;border-radius:3px;background:rgba(255,255,255,0.06);color:{C['gray']};font-size:0.6em;text-align:center;line-height:16px;margin:1px;'>{j}</span>"

        perf_tag = colored(' ★PERFECT', C['gold']) if perf else ''

        md(f"""<div class='winter-block' style='border-left:3px solid {sig_col};font-size:0.78em;line-height:1.8;'>
          {Ice('H4 TD Sequential')}<br>
          <div style='font-size:1.1em;margin:4px 0;'>{sig_icon} {colored(sig_txt, sig_col)}{perf_tag}</div>""")

        if dots_html:
            setup_label = 'Buy' if 'BUY' in setup_t else 'Sell'
            md(f"""<div style='margin:4px 0;'>
              {Ice('Setup')} ({setup_label}): {dots_html}
              <span style='color:{sig_col};font-weight:700;margin-left:4px;'>{setup_c}/9</span>
            </div>""")

        if cd_dots:
            cd_label = 'Buy' if 'BUY' in cd_t else 'Sell'
            md(f"""<div style='margin:4px 0;'>
              {Ice('Countdown')} ({cd_label}): {cd_dots}
              <span style='color:{sig_col};font-weight:700;margin-left:4px;'>{cd_c}/13</span>
            </div>""")

        if not dots_html and not cd_dots:
            md(f"<div style='color:{C['gray']};'>ไม่มี Setup/Countdown ที่ active</div>")

        md("</div>")

    with td_r:
        # MTF TD Summary
        md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.9;
             border-left:3px solid {C["purple"]};'>
          {colored('── TD Multi-TF ──', C['purple'])}<br>""")
        for tf_name in ['H1', 'H4', 'D1']:
            t = td_mtf.get(tf_name, {})
            t_sig = t.get('signal', 'NONE')
            t_setup = t.get('setup_count', 0)
            t_setup_t = t.get('setup_type', 'NONE')
            t_cd = t.get('countdown_count', 0)
            t_perf = t.get('perfect', False)

            if 'BUY' in t_sig:
                tc = C['green']
                te = '🟢'
            elif 'SELL' in t_sig:
                tc = C['red']
                te = '🔴'
            elif 'NEAR' in t_sig:
                tc = C['yellow']
                te = '⏳'
            else:
                tc = C['gray']
                te = '⚪'

            setup_info = ''
            if t_setup > 0:
                s_type = 'B' if 'BUY' in t_setup_t else 'S'
                setup_info = s_type + str(t_setup) + '/9'
            cd_info = ''
            if t.get('active_countdown') and t_cd > 0:
                cd_info = ' CD:' + str(t_cd) + '/13'
            perf_txt = ' ★' if t_perf else ''

            md(f"  {Ice(tf_name)}: {te} {colored(t_sig.replace('_',' '), tc)}"
               f" &nbsp;{Gy(setup_info)}{Gy(cd_info)}{colored(perf_txt, C['gold'])}<br>")

        # Confluence check
        td_sigs = [td_mtf[k].get('signal', 'NONE') for k in ['H1', 'H4', 'D1'] if k in td_mtf]
        td_buy_count = sum(1 for s in td_sigs if 'BUY' in s)
        td_sell_count = sum(1 for s in td_sigs if 'SELL' in s)
        if td_buy_count >= 2:
            md(f"<br>{colored('🔗 TD Confluence: ' + str(td_buy_count) + ' TFs → BUY signal', C['green'])}")
        elif td_sell_count >= 2:
            md(f"<br>{colored('🔗 TD Confluence: ' + str(td_sell_count) + ' TFs → SELL signal', C['red'])}")
        else:
            md(f"<br>{Gy('No TD confluence across TFs')}")

        md("</div>")
    st.divider()


    # ═══════════════════════════════════════════════════════
    # ★ MOVING AVERAGE SYSTEM (EMA + SMA)
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>📈 เส้นค่าเฉลี่ย (EMA + SMA)</div>")
    if not ma_sys.get('error'):
        ma_l, ma_r = st.columns([1.2, 1])
        with ma_l:
            # EMA table — single block
            align_col = C['green'] if ma_sys['alignment'] == 'BULL ALIGNED' else C['red'] if ma_sys['alignment'] == 'BEAR ALIGNED' else C['yellow']
            sig_col = C['green'] if 'BUY' in ma_sys['ma_signal'] else C['red'] if 'SELL' in ma_sys['ma_signal'] else C['gray']

            ema_rows = ''
            for p in [9, 21, 50, 200]:
                e = ma_sys['emas'].get(p)
                if e:
                    pos_txt = G('▲') if e['above'] else R('▼')
                    slope_txt = G('↑') if e['slope'] == 'UP' else R('↓') if e['slope'] == 'DOWN' else Gy('→')
                    ema_rows += f"&nbsp; {pos_txt} EMA{p} = {Go(format(e['value'],'.2f'))} {slope_txt} Δ{e['dist']:+.2f}<br>"

            sma_rows = ''
            for p in [20, 50, 100, 200]:
                s = ma_sys['smas'].get(p)
                if s:
                    pos_txt = G('▲') if s['above'] else R('▼')
                    slope_txt = G('↑') if s['slope'] == 'UP' else R('↓') if s['slope'] == 'DOWN' else Gy('→')
                    sma_rows += f"&nbsp; {pos_txt} SMA{p} = {Go(format(s['value'],'.2f'))} {slope_txt} Δ{s['dist']:+.2f}<br>"

            md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.7;'>
              {Ice('── EMA (เส้นถ่วงน้ำหนัก) ──')}<br>
              {ema_rows}
              <br>{Ice('── SMA (เส้นเฉลี่ย) ──')}<br>
              {sma_rows}
            </div>""")

        with ma_r:
            # Analysis summary — Thai language + Reliability
            rib_col = C['green'] if ma_sys['ribbon_strength'] == 'WIDE' else C['yellow'] if ma_sys['ribbon_strength'] == 'NORMAL' else C['red']
            sup_txt = f"{ma_sys['nearest_support'][0]} = {Go(format(ma_sys['nearest_support'][1],'.2f'))}" if ma_sys['nearest_support'] else Gy('ไม่มี')
            res_txt = f"{ma_sys['nearest_resist'][0]} = {Go(format(ma_sys['nearest_resist'][1],'.2f'))}" if ma_sys['nearest_resist'] else Gy('ไม่มี')

            # Signal Thai
            sig_thai = {'STRONG BUY':'ซื้อแข็ง','BUY':'ซื้อ','NEUTRAL':'กลาง','SELL':'ขาย','STRONG SELL':'ขายแข็ง'}
            align_thai = {'BULL ALIGNED':'เรียงขาขึ้น','BEAR ALIGNED':'เรียงขาลง','MIXED':'สลับกัน'}
            rib_thai = {'WIDE':'กว้าง (trend แรง)','NORMAL':'ปกติ','TIGHT':'แคบ (เตรียม breakout)'}

            # Quick Read — Thai
            if ma_sys['alignment'] == 'BULL ALIGNED' and ma_sys['above_ema200']:
                quick_read = G('EMA เรียงขาขึ้นครบ + ราคาอยู่เหนือ EMA200') + '<br>' + G('→ ขาขึ้นแข็ง — ซื้อเมื่อย่อถึง EMA21/50')
            elif ma_sys['alignment'] == 'BEAR ALIGNED' and not ma_sys['above_ema200']:
                quick_read = R('EMA เรียงขาลงครบ + ราคาอยู่ใต้ EMA200') + '<br>' + R('→ ขาลงแข็ง — ขายเมื่อดีดถึง EMA21/50')
            elif ma_sys['above_ema50'] and not ma_sys['above_ema200']:
                quick_read = Y('ราคาอยู่ระหว่าง EMA50-200 → ช่วงเปลี่ยนผ่าน') + '<br>' + Y('→ รอ Golden Cross หรือ rejection ก่อนเข้า')
            elif not ma_sys['above_ema50'] and ma_sys['above_ema200']:
                quick_read = Y('ราคาหลุด EMA50 แต่ยังเหนือ EMA200 → พักตัว') + '<br>' + Y('→ ถ้ายืนเหนือ EMA200 ได้ = ยังเป็นขาขึ้น')
            else:
                quick_read = Gy('สัญญาณผสม — EMA ไม่เรียงลำดับ → รอให้ชัดก่อน')

            # Cross Thai
            cross_html = ''
            if ma_sys['cross_type'] == 'GOLDEN CROSS':
                cross_html = f"{colored('✨ Golden Cross (EMA50 ตัดขึ้นเหนือ EMA200) → สัญญาณขาขึ้นเริ่มต้น', C['green'])}<br>"
            elif ma_sys['cross_type'] == 'DEATH CROSS':
                cross_html = f"{colored('💀 Death Cross (EMA50 ตัดลงใต้ EMA200) → สัญญาณขาลงเริ่มต้น', C['red'])}<br>"

            # ── Reliability Ranking ──
            # วัดจาก: alignment (30) + ribbon (25) + cross (20) + consistency (25)
            rel_score = 0
            rel_reasons = []

            # Alignment score
            if ma_sys['alignment'] in ['BULL ALIGNED', 'BEAR ALIGNED']:
                rel_score += 30
                rel_reasons.append('EMA เรียงลำดับครบ (+30)')
            elif ma_sys['bull_count'] >= 3 or ma_sys['bear_count'] >= 3:
                rel_score += 15
                rel_reasons.append('EMA เรียง 3/4 (+15)')

            # Ribbon
            if ma_sys['ribbon_strength'] == 'WIDE':
                rel_score += 25
                rel_reasons.append('Ribbon กว้าง = trend แรง (+25)')
            elif ma_sys['ribbon_strength'] == 'NORMAL':
                rel_score += 15
                rel_reasons.append('Ribbon ปกติ (+15)')

            # Cross bonus
            if ma_sys['cross_type']:
                rel_score += 20
                rel_reasons.append('มี Cross = จุดเปลี่ยน (+20)')

            # Consistency (slope ทุก EMA ไปทางเดียว)
            slopes = [ma_sys['emas'][p]['slope'] for p in [9, 21, 50, 200] if p in ma_sys['emas']]
            if all(s == 'UP' for s in slopes) or all(s == 'DOWN' for s in slopes):
                rel_score += 25
                rel_reasons.append('ทุก EMA slope ไปทางเดียว (+25)')
            elif slopes.count(slopes[0]) >= 3 if slopes else False:
                rel_score += 12
                rel_reasons.append('EMA slope ส่วนใหญ่ตรงกัน (+12)')

            # Grade
            if rel_score >= 80:
                rel_grade = 'A'; rel_label = 'เชื่อถือได้สูง'; rel_col = C['green']
            elif rel_score >= 60:
                rel_grade = 'B'; rel_label = 'เชื่อถือได้'; rel_col = C['cyan']
            elif rel_score >= 40:
                rel_grade = 'C'; rel_label = 'พอใช้ได้'; rel_col = C['yellow']
            else:
                rel_grade = 'D'; rel_label = 'ไม่ชัดเจน'; rel_col = C['red']

            md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
              {Ice('── สรุป MA ──')}<br>
              {Ice('สัญญาณ:')} {colored(sig_thai.get(ma_sys['ma_signal'], ma_sys['ma_signal']), sig_col)}<br>
              {Ice('การเรียงตัว:')} {colored(align_thai.get(ma_sys['alignment'], ma_sys['alignment']), align_col)}
              ({G(str(ma_sys['bull_count']))} เหนือ / {R(str(ma_sys['bear_count']))} ใต้)<br>
              {Ice('Ribbon:')} {colored(rib_thai.get(ma_sys['ribbon_strength'], '') + ' (' + format(ma_sys['ribbon_pct'],'.2f') + '%)', rib_col)}<br>
              {cross_html}
              {Ice('── แนวรับ/ต้าน ──')}<br>
              {Ice('แนวรับใกล้สุด:')} {sup_txt}<br>
              {Ice('แนวต้านใกล้สุด:')} {res_txt}<br><br>
              {Ice('── อ่านภาพรวม ──')}<br>
              {quick_read}<br><br>
              {Ice('── ความน่าเชื่อถือ ──')}<br>
              <div style='display:flex;align-items:center;margin:4px 0;'>
                <span style='color:{rel_col};font-size:1.4em;font-weight:800;margin-right:8px;'>{rel_grade}</span>
                <div style='flex:1;'>
                  <div style='display:flex;height:10px;border-radius:5px;overflow:hidden;background:rgba(255,255,255,0.06);'>
                    <div style='width:{rel_score}%;background:{rel_col};border-radius:5px;'></div>
                  </div>
                </div>
                <span style='color:{rel_col};margin-left:8px;font-size:0.9em;'>{rel_score}/100 {rel_label}</span>
              </div>
            </div>""")
    else:
        md(f"<div style='color:{C['gray']};font-size:0.78em;'>MA: Insufficient data</div>")
    st.divider()

    md(f"<div class='section-title'>🗺️ MARKET STRUCTURE & CONTEXT</div>")
    ms_l, ms_r = st.columns([1.2, 1])
    with ms_l:
        # Swing Map visual: HH → HL → HH → LH → ...
        swing_map = ms.get('swing_map', [])
        sw_html = ''
        for sw in swing_map[-8:]:
            lb = sw['label']
            if lb in ['HH', 'HL']:
                sc = C['green']
            elif lb in ['LL', 'LH']:
                sc = C['red']
            else:
                sc = C['gray']
            sw_html += f"<span style='display:inline-block;padding:3px 8px;margin:2px;border-radius:4px;background:rgba(255,255,255,0.06);border:1px solid {sc};font-size:0.72em;'>"
            sw_html += f"<span style='color:{sc};font-weight:700;'>{lb}</span>"
            sw_html += f"<span style='color:{C['gray']};font-size:0.8em;'> {sw['price']:.2f}</span></span>"
            sw_html += " → "
        if sw_html.endswith(" → "):
            sw_html = sw_html[:-4]

        # Phase + Strength bar
        str_pct = ms['strength']
        str_col = C['green'] if str_pct >= 60 else C['yellow'] if str_pct >= 35 else C['red']
        str_label = 'STRONG' if str_pct >= 60 else 'MODERATE' if str_pct >= 35 else 'WEAK'

        md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.8;'>
          {Ice('Swing Map (H4):')}<br>
          <div style='margin:4px 0;'>{sw_html}</div>
          {Ice('Trend:')} {colored(trend_dir,tcol)} ({trend_pat}) &nbsp;|&nbsp;
          {Ice('BOS:')} {colored(str(ms['bos_count'])+' '+ms['bos_dir'],tcol)}<br>
          {Ice('Phase:')} {colored(ms['phase'],C['green'] if ms['phase']=='IMPULSE' else C['yellow'] if ms['phase']=='CORRECTION' else C['gray'])}
          {colored(' ⚠️CHoCH@'+format(ms['choch_price'],'.2f'),C['orange']) if ms['choch'] else ''}<br>
          {Ice('Strength:')}
          <div style='display:inline-flex;width:120px;height:10px;border-radius:5px;overflow:hidden;background:rgba(255,255,255,0.06);vertical-align:middle;margin:0 6px;'>
            <div style='width:{str_pct}%;background:{str_col};border-radius:5px;'></div>
          </div>
          {colored(str(str_pct)+'/100 '+str_label,str_col)}
        </div>""")
    with ms_r:
        tfr2=" | ".join([f"{k}={G(v) if v=='UP' else R(v) if v in ['DOWN','DN'] else Y(v)}" for k,v in mtf_data.items()])
        md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.8;'>
          {colored(context_str,C['ice'])}<br>
          {Ice('TF Alignment:')}<br>
          {tfr2}<br><br>
          {Ice('Structure:')} {Gy(ms['structure_text'])}
        </div>""")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ ICT ZONES — Institutional Order Flow
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>🏦 ICT ZONES (H4 + D1)</div>")
    near_zones = ict_zones.get('all_near', [])

    if near_zones:
        ict_l, ict_r = st.columns([1.2, 1])
        with ict_l:
            # Zone list — nearest first, max 8
            for i, z in enumerate(near_zones[:8]):
                z_type = z.get('type', z.get('dir', ''))
                if z_type in ['FVG', 'IFVG']:
                    z_icon = '🔲' if z_type == 'FVG' else '🔳'
                    z_label = z_type + ' ' + z.get('dir', '')
                elif z_type in ['DEMAND']:
                    z_icon = '🟩'; z_label = 'DEMAND'
                elif z_type in ['SUPPLY']:
                    z_icon = '🟥'; z_label = 'SUPPLY'
                else:
                    # It's an OB
                    if 'high' in z and 'low' in z:
                        z_icon = '🧱'; z_label = z.get('dir', '') + ' OB'
                    else:
                        z_icon = '📍'; z_label = z.get('detail', '')[:20]

                z_dir = z.get('dir', 'N/A')
                z_col = C['green'] if z_dir == 'BULL' else C['red'] if z_dir == 'BEAR' else C['gray']
                z_high = z.get('high', z.get('top', 0))
                z_low = z.get('low', z.get('bot', 0))
                z_dist = z.get('dist', 0)
                z_tf = z.get('tf', 'H4')
                conf_list = z.get('confluence', [])
                conf_txt = ', '.join(conf_list[:3]) if conf_list else 'none'
                conf_stars = '★' * min(z.get('conf_count', 0), 3)

                # Position relative to price
                if curr_price > z_high:
                    pos_txt = colored('▼ BELOW', C['green'])  # zone is support below
                elif curr_price < z_low:
                    pos_txt = colored('▲ ABOVE', C['red'])    # zone is resistance above
                else:
                    pos_txt = colored('● INSIDE', C['gold'])  # price is in zone!

                bg_z = 'rgba(0,255,136,0.04)' if z_dir == 'BULL' else 'rgba(255,68,68,0.04)' if z_dir == 'BEAR' else 'rgba(255,255,255,0.02)'

                md(f"""<div style='font-size:0.74em;padding:5px 10px;margin:2px 0;
                     background:{bg_z};border-left:3px solid {z_col};border-radius:0 6px 6px 0;'>
                  <div style='display:flex;justify-content:space-between;'>
                    <span>{z_icon} {colored(z_label,z_col)} {Gy(z_tf)}</span>
                    <span>{pos_txt} Δ{z_dist:.1f}pts</span>
                  </div>
                  <div style='color:{C["white"]};'>
                    {Go(format(z_low,'.2f'))} – {Go(format(z_high,'.2f'))}
                    {colored(conf_stars, C['gold'])} {Gy(conf_txt)}
                  </div>
                </div>""")

        with ict_r:
            # Summary counts
            n_fvg = len(ict_zones.get('fvg', []))
            n_ifvg = len(ict_zones.get('ifvg', []))
            n_ob = len(ict_zones.get('ob', []))
            n_demand = len(ict_zones.get('demand', []))
            n_supply = len(ict_zones.get('supply', []))

            # Bull/Bear zone balance
            bull_z = sum(1 for z in near_zones if z.get('dir') == 'BULL')
            bear_z = sum(1 for z in near_zones if z.get('dir') == 'BEAR')
            z_bias = 'BULL DOMINANT' if bull_z > bear_z + 1 else 'BEAR DOMINANT' if bear_z > bull_z + 1 else 'BALANCED'
            z_bias_col = C['green'] if 'BULL' in z_bias else C['red'] if 'BEAR' in z_bias else C['yellow']

            # Highest confluence zone
            best_z = near_zones[0] if near_zones else None
            best_txt = ''
            if best_z:
                best_txt = (best_z.get('detail', '')[:30] + ' ★' * min(best_z.get('conf_count', 0), 3)
                           + ' (Δ' + format(best_z.get('dist', 0), '.1f') + ')')

            md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
              {Ice('── ICT Summary ──')}<br>
              🔲 FVG: {G(str(n_fvg))} | 🔳 IFVG: {G(str(n_ifvg))} | 🧱 OB: {Go(str(n_ob))}<br>
              🟩 Demand: {G(str(n_demand))} | 🟥 Supply: {R(str(n_supply))}<br>
              {Ice('Near Zones:')} {Go(str(len(near_zones)))} within 2×ADR<br>
              {Ice('Zone Bias:')} {colored(z_bias, z_bias_col)}
              ({G(str(bull_z))} Bull / {R(str(bear_z))} Bear)<br><br>
              {Ice('★ Best Confluence:')}<br>
              {Go(best_txt) if best_txt else Gy('N/A')}
            </div>""")
    else:
        md(f"<div style='font-size:0.78em;color:{C['gray']};padding:8px;'>No ICT zones detected within 2× ADR range</div>")

    # ── Liquidity Level Map ──
    liq = ict_zones.get('liquidity', {})
    bsl_list = liq.get('bsl', [])
    ssl_list = liq.get('ssl', [])
    eqh_list = liq.get('eqh', [])
    eql_list = liq.get('eql', [])

    if bsl_list or ssl_list or eqh_list or eql_list:
        md(f"<div class='section-title'>💧 LIQUIDITY LEVELS</div>")
        lq_l, lq_r = st.columns(2)
        with lq_l:
            # Buy-Side Liquidity (above price — where Smart Money hunts buys)
            md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.75;'>
              {colored('▲ BUY-SIDE LIQUIDITY (above price)', C['red'])}<br>
              {Gy('Stops of sellers cluster here → SM targets')}""")
            for b in bsl_list[:5]:
                str_col = C['gold'] if 'STRONG' in b.get('strength', '') else C['gray']
                md(f"""<div style='padding:2px 6px;margin:1px 0;border-left:2px solid {C['red']};'>
                  {R(format(b['price'],'.2f'))} Δ{b['dist']:.1f}
                  <span style='color:{str_col};font-size:0.85em;'>{b.get('strength','')}</span>
                </div>""")
            if not bsl_list:
                md(f"<div style='color:{C['gray']};'>— none detected above price —</div>")
            # Equal Highs
            if eqh_list:
                md(f"<br>{colored('═ EQUAL HIGHS (EQH) — STRONG BSL', C['gold'])}")
                for eh in eqh_list[:3]:
                    md(f"""<div style='padding:2px 6px;border-left:2px solid {C['gold']};'>
                      {Go(format(eh['price'],'.2f'))} ×{eh['count']}
                      {colored(eh['strength'], C['gold'])} Δ{eh['dist']:.1f}
                    </div>""")
            md("</div>")

        with lq_r:
            # Sell-Side Liquidity (below price)
            md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.75;'>
              {colored('▼ SELL-SIDE LIQUIDITY (below price)', C['green'])}<br>
              {Gy('Stops of buyers cluster here → SM targets')}""")
            for s in ssl_list[:5]:
                str_col = C['gold'] if 'STRONG' in s.get('strength', '') else C['gray']
                md(f"""<div style='padding:2px 6px;margin:1px 0;border-left:2px solid {C['green']};'>
                  {G(format(s['price'],'.2f'))} Δ{s['dist']:.1f}
                  <span style='color:{str_col};font-size:0.85em;'>{s.get('strength','')}</span>
                </div>""")
            if not ssl_list:
                md(f"<div style='color:{C['gray']};'>— none detected below price —</div>")
            # Equal Lows
            if eql_list:
                md(f"<br>{colored('═ EQUAL LOWS (EQL) — STRONG SSL', C['gold'])}")
                for el in eql_list[:3]:
                    md(f"""<div style='padding:2px 6px;border-left:2px solid {C['gold']};'>
                      {Go(format(el['price'],'.2f'))} ×{el['count']}
                      {colored(el['strength'], C['gold'])} Δ{el['dist']:.1f}
                    </div>""")
            md("</div>")

        # Nearest target summary
        nearest_bsl = bsl_list[0]['price'] if bsl_list else 0
        nearest_ssl = ssl_list[0]['price'] if ssl_list else 0
        n_eqh = len(eqh_list)
        n_eql = len(eql_list)
        md(f"""<div style='font-size:0.74em;padding:6px 12px;background:rgba(168,218,255,0.03);border-radius:6px;margin-top:4px;'>
          {Ice('Nearest Targets:')}
          {R('BSL ▲ ' + format(nearest_bsl,'.2f'))} (Δ{bsl_list[0]['dist']:.1f}) &nbsp;|&nbsp;
          {G('SSL ▼ ' + format(nearest_ssl,'.2f'))} (Δ{ssl_list[0]['dist']:.1f}) &nbsp;|&nbsp;
          {Go('EQH: ' + str(n_eqh))} · {Go('EQL: ' + str(n_eql))}
        </div>""" if bsl_list and ssl_list else "")

    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ VRVP — Volume Range Visible Profile
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>📊 VRVP — Volume Profile (H4)</div>")
    if vrvp['total_vol'] > 0 and vrvp['bins']:
        vp_l, vp_r = st.columns([1.5, 1])
        with vp_l:
            # Horizontal volume bars
            max_pct = max(b['pct'] for b in vrvp['bins']) if vrvp['bins'] else 1
            md(f"<div style='font-size:0.7em;line-height:1.2;'>")
            for b in reversed(vrvp['bins']):  # top to bottom
                bar_w = int(b['pct'] / max_pct * 100) if max_pct > 0 else 0
                buy_ratio = b['buy_vol'] / b['total_vol'] * 100 if b['total_vol'] > 0 else 50
                sell_w = int(bar_w * (100 - buy_ratio) / 100)
                buy_w = bar_w - sell_w

                # Color: POC = gold, VA = blue, outside = gray
                is_poc = abs(b['price_mid'] - vrvp['poc']) < (b['price_high'] - b['price_low'])
                is_va = vrvp['va_low'] <= b['price_mid'] <= vrvp['va_high']
                is_hvn = any(abs(h['price_mid'] - b['price_mid']) < 1 for h in vrvp['hvn'])

                if is_poc:
                    lbl_col = C['gold']; bar_tag = ' ◀ POC'
                elif is_hvn:
                    lbl_col = C['cyan']; bar_tag = ' HVN'
                elif is_va:
                    lbl_col = C['ice']; bar_tag = ''
                else:
                    lbl_col = C['gray']; bar_tag = ''

                # Price at current level?
                at_price = b['price_low'] <= curr_price <= b['price_high']
                price_marker = ' ◀◀ NOW' if at_price else ''

                md(f"""<div style='display:flex;align-items:center;margin:1px 0;'>
                  <span style='width:65px;text-align:right;color:{lbl_col};font-size:0.9em;'>{b['price_mid']:.1f}</span>
                  <div style='flex:1;display:flex;height:10px;margin:0 4px;border-radius:3px;overflow:hidden;background:rgba(255,255,255,0.03);'>
                    <div style='width:{buy_w}%;background:{C["green"]};'></div>
                    <div style='width:{sell_w}%;background:{C["red"]};'></div>
                  </div>
                  <span style='width:50px;color:{C["gray"]};font-size:0.8em;'>{b['pct']:.1f}%{bar_tag}{colored(price_marker,C['gold'])}</span>
                </div>""")
            md("</div>")

        with vp_r:
            # POC + VA + HVN summary
            poc_col = C['green'] if curr_price > vrvp['poc'] else C['red']
            poc_dist = round(curr_price - vrvp['poc'], 2)
            va_position = 'INSIDE VA' if vrvp['va_low'] <= curr_price <= vrvp['va_high'] else 'ABOVE VA' if curr_price > vrvp['va_high'] else 'BELOW VA'
            va_col = C['green'] if va_position == 'INSIDE VA' else C['yellow']

            md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
              {Ice('── VRVP Key Levels ──')}<br>
              {Go('★ POC')} (Point of Control):<br>
              &nbsp;&nbsp; {Go(format(vrvp['poc'],'.2f'))} Δ{colored(format(poc_dist,'+.2f'),poc_col)}<br>
              {Ice('Value Area (70% vol):')}<br>
              &nbsp;&nbsp; {G('VA High=')} {G(format(vrvp['va_high'],'.2f'))}<br>
              &nbsp;&nbsp; {R('VA Low=')} {R(format(vrvp['va_low'],'.2f'))}<br>
              &nbsp;&nbsp; Price: {colored(va_position, va_col)}<br>
              {Ice('── Key Nodes ──')}<br>""")

            # HVN
            for h in vrvp['hvn'][:3]:
                md(f"&nbsp;&nbsp; {Cy('HVN')} {Go(format(h['price_mid'],'.2f'))} ({h['pct']:.1f}%)<br>")
            # LVN
            for l in vrvp['lvn'][:3]:
                md(f"&nbsp;&nbsp; {Gy('LVN')} {Gy(format(l['price_mid'],'.2f'))} ({l['pct']:.1f}%) — low liquidity gap<br>")

            md(f"""<br>{Ice('Trading Logic:')}<br>""")
            if va_position == 'ABOVE VA':
                md(f"&nbsp;&nbsp; {G('Price > VA High → Bullish breakout')}<br>")
                md(f"&nbsp;&nbsp; {Gy('POC = pullback target')}<br>")
            elif va_position == 'BELOW VA':
                md(f"&nbsp;&nbsp; {R('Price < VA Low → Bearish breakdown')}<br>")
                md(f"&nbsp;&nbsp; {Gy('POC = bounce target')}<br>")
            else:
                md(f"&nbsp;&nbsp; {Y('Price INSIDE VA → Range/Mean revert')}<br>")
                md(f"&nbsp;&nbsp; {Gy('Trade toward POC or VA edges')}<br>")
            md("</div>")
    else:
        md(f"<div style='font-size:0.78em;color:{C['gray']};'>VRVP: Insufficient volume data</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ VOLUME MONITOR — Compact Section in Winter Edition
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>📊 VOLUME MONITOR</div>")
    _cached_vol_analysis = None  # cache for Exec Summary
    try:
        vol_df = get_tf_data(SYMBOL, 'M5', 100)
        if vol_df is not None and len(vol_df) >= 20:
            vol_df = calc_volume_all(vol_df, mfi_period=14, obv_period=OBV_TREND_PERIOD, spike_mult=VOLUME_SPIKE_MULT)
            vol_analysis = analyze_volume_v2(vol_df)
            _cached_vol_analysis = vol_analysis  # cache

            vol_sig = vol_analysis['signal']
            vol_emoji = '🟢' if vol_sig == 'BUY' else '🔴' if vol_sig == 'SELL' else '⚪'
            vol_col = C['green'] if vol_sig == 'BUY' else C['red'] if vol_sig == 'SELL' else C['gray']
            vol_stars = '⭐' * vol_analysis['stars'] + '☆' * (5 - vol_analysis['stars'])

            vm_l, vm_r = st.columns([1, 1.2])
            with vm_l:
                md(f"""<div style='text-align:center;padding:10px;background:rgba(0,0,0,0.2);
                     border:2px solid {vol_col};border-radius:10px;'>
                  <div style='font-size:1.8em;'>{vol_emoji}</div>
                  <div style='color:{vol_col};font-size:1.5em;font-weight:700;'>{vol_sig}</div>
                  <div style='font-size:0.9em;margin:4px 0;'>{vol_stars}</div>
                  <div style='color:{C["white"]};font-size:0.82em;'>
                    Buy: {G(format(vol_analysis['buy_pct'],'.1f')+'%')} |
                    Sell: {R(format(vol_analysis['sell_pct'],'.1f')+'%')}
                  </div>
                  <div style='color:{C["gray"]};font-size:0.7em;'>
                    Score: {vol_analysis['buy_score']}/{vol_analysis['max_score']} vs {vol_analysis['sell_score']}/{vol_analysis['max_score']}
                  </div>
                </div>""")
                if vol_analysis['exhaustion_note']:
                    md(f"<div style='background:rgba(255,215,0,0.1);border:1px solid {C['gold']};border-radius:6px;padding:6px;margin-top:6px;text-align:center;font-size:0.78em;'>"
                       f"{colored(vol_analysis['exhaustion_note'], C['gold'])}</div>")

            with vm_r:
                md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.75;'>
                  {Ice('── Volume Signals (M5) ──')}<br>""")
                for s in vol_analysis['signals'][:8]:
                    md(f"&nbsp;&nbsp;{s}<br>")
                md(f"""<br>{Ice('Vol Ratio:')} {Go(format(vol_analysis['volume_ratio'],'.2f'))}x &nbsp;|&nbsp;
                  {Ice('MFI:')} {colored(format(vol_analysis['mfi'],'.1f'), C['green'] if vol_analysis['mfi']<30 else C['red'] if vol_analysis['mfi']>70 else C['white'])}<br>
                  {Ice('CMF:')} {colored(format(vol_analysis['cmf'],'.3f'), C['green'] if vol_analysis['cmf']>0.05 else C['red'] if vol_analysis['cmf']<-0.05 else C['white'])} &nbsp;|&nbsp;
                  {Ice('Delta Mom:')} {colored(format(vol_analysis['delta_momentum'],'.0f'), C['green'] if vol_analysis['delta_momentum']>0 else C['red'])}
                </div>""")
        else:
            md(f"<div style='color:{C['gray']};font-size:0.78em;'>Volume: Cannot fetch M5 data</div>")
    except Exception as e:
        md(f"<div style='color:{C['gray']};font-size:0.78em;'>Volume: {str(e)[:60]}</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ SMC SCALPER — Compact Chain Display in Winter Edition
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>🎯 SMC SCALPER (Strategy 1)</div>")
    TF_PAIRS = [
        ('M15+M1', mt5.TIMEFRAME_M15, mt5.TIMEFRAME_M1, 'M15', 'M1'),
        ('M30+M5', mt5.TIMEFRAME_M30, mt5.TIMEFRAME_M5, 'M30', 'M5'),
    ]
    _cached_smc_results = []  # cache for Exec Summary

    smc_l, smc_r = st.columns(2)
    for idx, (pair_label, htf_code, ltf_code, htf_name, ltf_name) in enumerate(TF_PAIRS):
        col = smc_l if idx == 0 else smc_r
        with col:
            try:
                result = smc_chain_scan(SYMBOL, htf_code, ltf_code, htf_name, ltf_name, 200)
                _cached_smc_results.append(result)  # cache
                if result.get('error'):
                    md(f"<div style='color:{C['gray']};font-size:0.78em;'>{pair_label}: No data</div>")
                    continue

                v = result['verdict']
                completed = result['completed']
                chain_dir = result.get('chain_dir', 'N/A')
                al = result.get('alert_level', 0)

                if al >= 3: v_col = C['green'] if 'BUY' in v else C['red']
                elif al >= 2: v_col = C['gold']
                elif al >= 1: v_col = C['cyan']
                else: v_col = C['gray']

                # Compact chain progress bar
                step_keys = ['1_sweep', '2_bos', '3_ob', '4_at_ob', '5_mss', '6_ifvg', '7_entry']
                dots = ''
                for sk in step_keys:
                    s = result['steps'].get(sk)
                    if s is not None:
                        if sk == '4_at_ob' and not s.get('in_zone', False):
                            dots += f"<span style='display:inline-block;width:12px;height:12px;border-radius:50%;background:{C['yellow']};margin:1px;'></span>"
                        else:
                            dots += f"<span style='display:inline-block;width:12px;height:12px;border-radius:50%;background:{v_col};margin:1px;'></span>"
                    else:
                        dots += f"<span style='display:inline-block;width:12px;height:12px;border-radius:50%;background:rgba(255,255,255,0.08);margin:1px;'></span>"

                md(f"""<div style='background:rgba(0,0,0,0.2);border:1px solid {v_col};
                     border-radius:8px;padding:10px;'>
                  <div style='color:{v_col};font-weight:700;font-size:0.9em;'>{htf_name}+{ltf_name}</div>
                  <div style='color:{v_col};font-size:1.1em;font-weight:700;margin:4px 0;'>{v}</div>
                  <div style='margin:4px 0;'>{dots}</div>
                  <div style='color:{C["gray"]};font-size:0.68em;'>
                    Chain: {completed}/7 | Dir: {chain_dir}
                  </div>""")

                # Show step details compactly
                step_labels = ['💧Sweep','📐BOS','🧱OB','📍@OB','🔀MSS','🔲IFVG','🎯Entry']
                for si, sk in enumerate(step_keys):
                    s = result['steps'].get(sk)
                    if s is not None:
                        det = s.get('detail', '')[:40]
                        md(f"<div style='font-size:0.65em;color:{C['cyan']};'>✅ {step_labels[si]}: {det}</div>")

                # Entry box if ready
                entry_data = result['steps'].get('7_entry')
                if entry_data:
                    e_side = 'BUY' if entry_data['dir'] == 'BULL' else 'SELL'
                    e_col = C['green'] if e_side == 'BUY' else C['red']
                    md(f"""<div style='background:rgba(255,215,0,0.08);border:1px solid {C['gold']};
                         border-radius:6px;padding:6px;margin-top:6px;text-align:center;'>
                      <span style='color:{e_col};font-weight:700;'>{'🟢' if e_side=='BUY' else '🔴'} {e_side}</span>
                      <span style='font-size:0.75em;color:{C["gray"]};'>
                        E:{entry_data['entry']:.2f} SL:{entry_data['sl']:.2f} TP:{entry_data['tp']:.2f} R:R={entry_data['rr']:.1f}
                      </span>
                    </div>""")
                md("</div>")

            except Exception as e:
                md(f"<div style='color:{C['gray']};font-size:0.78em;'>{pair_label}: {str(e)[:50]}</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ MARKET MODE + SNIPER / FLOW SYSTEM
    # ═══════════════════════════════════════════════════════
    mm = market_mode
    mm_mode = mm['mode']
    if mm_mode == 'SNIPER':
        mm_col = C['cyan']; mm_emoji = '🎯'; mm_bg = 'rgba(0,200,255,0.06)'
    elif mm_mode == 'FLOW':
        mm_col = C['green']; mm_emoji = '🌊'; mm_bg = 'rgba(0,255,136,0.06)'
    else:
        mm_col = C['gray']; mm_emoji = '⛔'; mm_bg = 'rgba(255,255,255,0.02)'

    md(f"""<div style='border:2px solid {mm_col};border-radius:10px;padding:16px;margin-bottom:12px;background:{mm_bg};'>
      <div style='text-align:center;'>
        <div style='font-size:2.5em;'>{mm_emoji}</div>
        <div style='color:{mm_col};font-size:1.8em;font-weight:800;letter-spacing:2px;'>{mm_mode} MODE</div>
        <div style='color:{C['gray']};font-size:0.82em;margin:4px 0;'>{mm['mode_reason']}</div>
        <div style='color:{C['gold']};font-size:0.9em;margin:6px 0;'>
          Fib Zone: {mm['fib_zone']} &nbsp;|&nbsp; Target R:R: {mm['rr_target']}
        </div>
        <div style='color:{C['gray']};font-size:0.75em;'>{mm['entry_style']}</div>
      </div>""")

    # Score breakdown
    sc = mm['scores']
    md(f"""<div style='display:flex;justify-content:space-around;margin:12px 0;text-align:center;font-size:0.78em;'>
        <div><div style='color:{C["gray"]};'>TREND</div><div style='color:{mm_col};font-size:1.3em;font-weight:700;'>{sc['trend']}/3</div></div>
        <div><div style='color:{C["gray"]};'>MOMENTUM</div><div style='color:{mm_col};font-size:1.3em;font-weight:700;'>{sc['momentum']}/2</div></div>
        <div><div style='color:{C["gray"]};'>VOLATILITY</div><div style='color:{mm_col};font-size:1.3em;font-weight:700;'>{sc['volatility']}/2</div></div>
        <div><div style='color:{C["gray"]};'>SESSION</div><div style='color:{mm_col};font-size:1.3em;font-weight:700;'>{sc['session']}/1</div></div>
        <div><div style='color:{C["gray"]};'>TOTAL</div><div style='color:{C["gold"]};font-size:1.3em;font-weight:700;'>{mm['total_score']}/{mm['max_score']}</div></div>
      </div>""")

    # SNIPER + FLOW setups side by side
    if mm_mode != 'NO TRADE':
        sn_col, fl_col = st.columns(2)
        with sn_col:
            md(f"<div style='font-size:0.82em;color:{C['cyan']};font-weight:700;'>🎯 SNIPER Setup</div>")
            if sniper_setup:
                sn = sniper_setup
                sn_status_col = C['green'] if sn['status'] in ['EXECUTE','READY'] else C['yellow'] if sn['status'] == 'BUILDING' else C['gray']
                # Checklist dots
                dots = ''
                for i, (chk, lbl) in enumerate(zip(sn['checks'], sn['check_labels'])):
                    dc = C['green'] if chk else C['red']
                    dots += f"<span style='color:{dc};'>{'●' if chk else '○'} {lbl}</span> &nbsp;"
                md(f"""<div style='padding:8px;border:1px solid {sn_status_col};border-radius:6px;font-size:0.74em;'>
                  <div style='color:{sn_status_col};font-weight:700;'>{sn['status']} ({sn['passed']}/4)</div>
                  <div style='margin:4px 0;'>{dots}</div>""")
                if sn['ready']:
                    side = 'BUY' if sn['bias'] == 'UP' else 'SELL'
                    s_col = C['green'] if side == 'BUY' else C['red']
                    md(f"""<div style='background:rgba(255,215,0,0.08);padding:6px;border-radius:4px;margin-top:6px;'>
                      <span style='color:{s_col};font-weight:700;'>{side}</span>
                      E:{Go(format(sn['entry'],'.2f'))}
                      SL:{R(format(sn['sl'],'.2f'))}
                      TP1:{G(format(sn['tp1'],'.2f'))} (1:3)
                      TP2:{G(format(sn['tp2'],'.2f'))}
                      R:R={Go(format(sn['rr'],'.1f'))}
                    </div>""")
                md("</div>")
            else:
                md(f"<div style='color:{C['gray']};font-size:0.74em;'>ยังไม่มี setup — รอราคาเข้า Golden Zone</div>")

        with fl_col:
            md(f"<div style='font-size:0.82em;color:{C['green']};font-weight:700;'>🌊 FLOW Setup</div>")
            if flow_setup:
                fl = flow_setup
                fl_status_col = C['green'] if fl['status'] == 'ENTER' else C['yellow'] if fl['status'] == 'READY' else C['gray']
                dots = ''
                for i, (chk, lbl) in enumerate(zip(fl['checks'], fl['check_labels'])):
                    dc = C['green'] if chk else C['red']
                    dots += f"<span style='color:{dc};'>{'●' if chk else '○'} {lbl}</span> &nbsp;"
                md(f"""<div style='padding:8px;border:1px solid {fl_status_col};border-radius:6px;font-size:0.74em;'>
                  <div style='color:{fl_status_col};font-weight:700;'>{fl['status']} ({fl['passed']}/3)</div>
                  <div style='margin:4px 0;'>{dots}</div>""")
                if fl['ready']:
                    side = 'BUY' if fl['bias'] == 'UP' else 'SELL'
                    s_col = C['green'] if side == 'BUY' else C['red']
                    md(f"""<div style='background:rgba(0,255,136,0.06);padding:6px;border-radius:4px;margin-top:6px;'>
                      <span style='color:{s_col};font-weight:700;'>{side}</span>
                      E:{Go(format(fl['entry'],'.2f'))}
                      SL:{R(format(fl['sl'],'.2f'))}
                      TP1:{G(format(fl['tp1'],'.2f'))} (1:1)
                      TP2:{G(format(fl['tp2'],'.2f'))} (1:2)
                      R:R={Go(format(fl['rr'],'.1f'))}
                    </div>""")
                md("</div>")
            else:
                md(f"<div style='color:{C['gray']};font-size:0.74em;'>ยังไม่มี setup — รอ pullback เข้า 0.382-0.5</div>")

    # Hybrid suggestion
    if sniper_setup and flow_setup and sniper_setup.get('ready') and flow_setup.get('ready'):
        md(f"""<div style='text-align:center;margin-top:8px;padding:8px;border:1px solid {C['gold']};border-radius:6px;font-size:0.78em;'>
          {colored('⚖️ HYBRID: เข้า Flow (ไม้เล็ก) + Sniper (ไม้ใหญ่) = ต้นทุนเฉลี่ยดี + RR สูง', C['gold'])}
        </div>""")

    md("</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ EXECUTIVE SUMMARY — สรุปภาพรวมจากเครื่องมือทั้งหมด
    # ═══════════════════════════════════════════════════════
    md(f"""<div style='background:linear-gradient(135deg,#0d1b2e,#1a0d2e);
         border:2px solid {C["gold"]};border-radius:10px;
         padding:18px 22px;margin-bottom:12px;'>
      <div style='color:{C["gold"]};font-size:1.1em;font-weight:700;letter-spacing:2px;margin-bottom:10px;'>
        📊 EXECUTIVE SUMMARY — สรุปภาพรวม Winter Edition
      </div>""")

    # ── สร้าง scorecard จากทุกเครื่องมือ ──
    tool_scores = []

    # 1. Trend Analysis (weight: 20 — สำคัญสุด)
    trend_bull = trend_dir == 'UP'
    trend_bear = trend_dir == 'DOWN'
    trend_score = 1 if trend_bull else -1 if trend_bear else 0
    trend_text = trend_dir + ' (' + trend_pat + ')'
    tool_scores.append({
        'name': 'Trend H4', 'bias': trend_score, 'detail': trend_text,
        'icon': '📈' if trend_bull else '📉' if trend_bear else '➡️',
        'weight': 20
    })

    # 2. MTF Alignment (weight: 15)
    mtf_up = sum(1 for v in mtf_data.values() if v == 'UP')
    mtf_dn = sum(1 for v in mtf_data.values() if v in ['DOWN', 'DN'])
    mtf_total = len(mtf_data)
    mtf_score = 1 if mtf_up > mtf_dn + 1 else -1 if mtf_dn > mtf_up + 1 else 0
    # Partial: ให้คะแนนแบบ gradient ตามสัดส่วน UP vs DN
    mtf_bull_pct = (mtf_up / mtf_total * 100) if mtf_total > 0 else 50
    mtf_text = str(mtf_up) + ' UP / ' + str(mtf_dn) + ' DN (of ' + str(mtf_total) + ')'
    tool_scores.append({
        'name': 'MTF Trend', 'bias': mtf_score, 'detail': mtf_text,
        'icon': '🗺️', 'weight': 15, 'bull_pct': mtf_bull_pct
    })

    # 3. Prob H/L (weight: 18 — ข้อมูลสถิติ สำคัญมาก)
    prob_score = 1 if p_up > 55 else -1 if p_down > 55 else 0
    prob_text = 'H:' + format(p_up, '.1f') + '% / L:' + format(p_down, '.1f') + '%'
    tool_scores.append({
        'name': 'Prob H/L', 'bias': prob_score, 'detail': prob_text,
        'icon': '🎲', 'weight': 18, 'bull_pct': p_up
    })

    # 4. VWAP Position (weight: 10)
    vwap_above = curr_price > vwap_price
    vwap_score = 1 if vwap_above else -1
    vwap_text = ('Above' if vwap_above else 'Below') + ' VWAP (' + format(vwap_price, '.2f') + ') Dir:' + vwap_dir
    tool_scores.append({
        'name': 'VWAP', 'bias': vwap_score, 'detail': vwap_text,
        'icon': '🌊', 'weight': 10, 'bull_pct': 70 if vwap_above else 30
    })

    # 5. Pivot Position (weight: 12)
    above_pivot = curr_price > d_piv['P']
    piv_score = 1 if above_pivot else -1
    piv_text = ('Above' if above_pivot else 'Below') + ' P=' + format(d_piv['P'], '.2f') + ' Near:' + near_name
    tool_scores.append({
        'name': 'Pivot', 'bias': piv_score, 'detail': piv_text,
        'icon': '📍', 'weight': 12, 'bull_pct': 65 if above_pivot else 35
    })

    # 6. RSI (weight: 8)
    rsi_score = 1 if rsi_v < 35 else -1 if rsi_v > 65 else 0
    rsi_text = format(rsi_v, '.1f')
    if rsi_v < 35: rsi_text += ' (Oversold → Buy)'
    elif rsi_v > 65: rsi_text += ' (Overbought → Sell)'
    else: rsi_text += ' (Neutral)'
    # RSI → bull_pct: RSI 30=80% bull, RSI 50=50%, RSI 70=20%
    rsi_bull = max(5, min(95, 100 - rsi_v))
    tool_scores.append({
        'name': 'RSI(14)', 'bias': rsi_score, 'detail': rsi_text,
        'icon': '📊', 'weight': 8, 'bull_pct': rsi_bull
    })

    # 7. Volatility (weight: 3 — ATLAS standard)
    vr_score = 0
    vr_text = 'VR=' + format(vr_val, '.2f') + ' (' + rw_status + ')'
    if vr_val < 0.5: vr_text += ' → range แคบ ระวัง false break'
    elif vr_val > 1.2: vr_text += ' → volatile สูง โอกาสทะลุ'
    tool_scores.append({
        'name': 'Volatility', 'bias': vr_score, 'detail': vr_text,
        'icon': '⚡', 'weight': 3, 'bull_pct': 50
    })

    # 8. Reach / Chase (weight: 5 — ATLAS anti-chase)
    reach_score = -1 if live_pct > GATE_THR else 0
    reach_text = format(live_pct, '.1f') + '% of ADR'
    if live_pct > GATE_THR: reach_text += ' → CHASE ZONE!'
    elif live_pct > 60: reach_text += ' → เริ่มอิ่มตัว'
    else: reach_text += ' → ยังมี room'
    tool_scores.append({
        'name': 'Reach', 'bias': reach_score, 'detail': reach_text,
        'icon': '🏃', 'weight': 5, 'bull_pct': 50 if live_pct <= GATE_THR else 30
    })

    # 9. Session (weight: 4 — ATLAS session awareness)
    sess_score = 1 if sess_overlap else 0 if sess_active else -1
    sess_text = sess_name + (' · OVERLAP 🔥' if sess_overlap else '')
    tool_scores.append({
        'name': 'Session', 'bias': sess_score, 'detail': sess_text,
        'icon': '🕐', 'weight': 4, 'bull_pct': 50
    })

    # 10. Fib Confluence (weight: 15 — D1+W1 สำคัญ)
    reliable_fib = [lv for lv in fib_levels if lv['stars'] >= 2]
    fib_near = [lv for lv in reliable_fib if abs(curr_price - lv['price']) < adr * 0.15]
    if fib_near:
        fn = fib_near[0]
        if fn['type'] == 'Retrace':
            fib_score = 1 if curr_price > fn['price'] else -1
            fib_bull = 65 if curr_price > fn['price'] else 35
        else:
            fib_score = 1 if fn['price'] > curr_price else -1
            fib_bull = 60 if fn['price'] > curr_price else 40
        fib_text = fn['label'] + ' ★' * fn['stars'] + ' @ ' + format(fn['price'], '.0f') + ' Touch:' + str(fn['prob']) + '%'
    else:
        fib_score = 0
        fib_bull = 50
        fib_text = str(len(reliable_fib)) + ' reliable zones (ไม่มีใกล้ราคาปัจจุบัน)'
    tool_scores.append({
        'name': 'Fib D1+W1', 'bias': fib_score, 'detail': fib_text,
        'icon': '📐', 'weight': 15, 'bull_pct': fib_bull
    })

    # 11. TD Sequential (weight: 12 — reversal detection)
    td_main = td_h4
    td_sig = td_main['signal']
    td_str = td_main['signal_strength']
    if 'BUY' in td_sig:
        td_score = 1
        td_bull = 55 + td_str * 0.4  # max ~91%
    elif 'SELL' in td_sig:
        td_score = -1
        td_bull = 45 - td_str * 0.4  # min ~9%
    else:
        td_score = 0
        td_bull = 50
    td_setup_txt = ''
    if td_main['setup_count'] > 0:
        td_setup_txt = td_main['setup_type'].replace('_SETUP', '') + ' ' + str(td_main['setup_count']) + '/9'
    if td_main['active_countdown']:
        cd_txt = td_main['countdown_type'].replace('_CD', '') + ' ' + str(td_main['countdown_count']) + '/13'
        td_setup_txt += (' + CD:' + cd_txt) if td_setup_txt else ('CD:' + cd_txt)
    if td_main['perfect']:
        td_setup_txt += ' ★PERFECT'
    if not td_setup_txt:
        td_setup_txt = 'No active signal'
    td_detail = td_setup_txt + ' (str:' + str(td_str) + ')'
    tool_scores.append({
        'name': 'TD Sequential', 'bias': td_score, 'detail': td_detail,
        'icon': '🔢', 'weight': 12, 'bull_pct': min(95, max(5, td_bull))
    })

    # 12. ICT Zones (weight: 10 — institutional order flow)
    ict_near = ict_zones.get('all_near', [])
    ict_bull = sum(1 for z in ict_near if z.get('dir') == 'BULL')
    ict_bear = sum(1 for z in ict_near if z.get('dir') == 'BEAR')
    ict_total = len(ict_near)
    if ict_total > 0:
        ict_bull_pct = round(ict_bull / ict_total * 100, 0)
        # Adjust: if price is INSIDE a demand zone → extra bullish
        inside_demand = any(z.get('type') == 'DEMAND' and z.get('low', 0) <= curr_price <= z.get('high', 0) for z in ict_near)
        inside_supply = any(z.get('type') == 'SUPPLY' and z.get('low', 0) <= curr_price <= z.get('high', 0) for z in ict_near)
        if inside_demand: ict_bull_pct = min(85, ict_bull_pct + 20)
        if inside_supply: ict_bull_pct = max(15, ict_bull_pct - 20)
        ict_score = 1 if ict_bull_pct > 60 else -1 if ict_bull_pct < 40 else 0
        ict_detail = str(ict_bull) + ' Bull / ' + str(ict_bear) + ' Bear zones'
        if inside_demand: ict_detail += ' (IN Demand!)'
        elif inside_supply: ict_detail += ' (IN Supply!)'
        best_conf = ict_near[0].get('conf_count', 0) if ict_near else 0
        if best_conf >= 2: ict_detail += ' ★' * min(best_conf, 3)
    else:
        ict_score = 0; ict_bull_pct = 50; ict_detail = 'No zones nearby'

    tool_scores.append({
        'name': 'ICT Zones', 'bias': ict_score, 'detail': ict_detail,
        'icon': '🏦', 'weight': 10, 'bull_pct': max(5, min(95, ict_bull_pct))
    })

    # 13. VRVP — Volume Profile (weight: 8)
    if vrvp['total_vol'] > 0:
        va_position = 'INSIDE' if vrvp['va_low'] <= curr_price <= vrvp['va_high'] else 'ABOVE' if curr_price > vrvp['va_high'] else 'BELOW'
        poc_above = curr_price > vrvp['poc']
        if va_position == 'ABOVE':
            vrvp_score = 1; vrvp_bull = 65
        elif va_position == 'BELOW':
            vrvp_score = -1; vrvp_bull = 35
        else:
            vrvp_score = 1 if poc_above else -1
            vrvp_bull = 55 if poc_above else 45
        vrvp_detail = va_position + ' VA | POC=' + format(vrvp['poc'], '.2f')
    else:
        vrvp_score = 0; vrvp_bull = 50; vrvp_detail = 'No data'
    tool_scores.append({
        'name': 'VRVP', 'bias': vrvp_score, 'detail': vrvp_detail,
        'icon': '📊', 'weight': 8, 'bull_pct': vrvp_bull
    })

    # 14. Volume Monitor (weight: 8) — use cached data from display section
    if _cached_vol_analysis is not None:
        _va = _cached_vol_analysis
        vol_score = 1 if _va['signal'] == 'BUY' else -1 if _va['signal'] == 'SELL' else 0
        vol_bull = _va['buy_pct']
        vol_detail = _va['signal'] + ' (' + format(_va['buy_pct'], '.0f') + '/' + format(_va['sell_pct'], '.0f') + ') ' + '⭐' * _va['stars']
    else:
        vol_score = 0; vol_bull = 50; vol_detail = 'No data'
    tool_scores.append({
        'name': 'Volume', 'bias': vol_score, 'detail': vol_detail,
        'icon': '📊', 'weight': 8, 'bull_pct': max(5, min(95, vol_bull))
    })

    # 15. SMC Scalper (weight: 6) — use cached data from display section
    try:
        _smc1 = _cached_smc_results[0] if len(_cached_smc_results) >= 1 else {'error': True}
        _smc2 = _cached_smc_results[1] if len(_cached_smc_results) >= 2 else {'error': True}
        smc_done1 = _smc1.get('completed', 0) if not _smc1.get('error') else 0
        smc_done2 = _smc2.get('completed', 0) if not _smc2.get('error') else 0
        smc_best = _smc1 if smc_done1 >= smc_done2 else _smc2
        smc_dir = smc_best.get('chain_dir', 'N/A')
        smc_done = max(smc_done1, smc_done2)
        if smc_done >= 5:
            smc_score = 1 if smc_dir == 'BULL' else -1 if smc_dir == 'BEAR' else 0
            smc_bull = 70 if smc_dir == 'BULL' else 30 if smc_dir == 'BEAR' else 50
        elif smc_done >= 3:
            smc_score = 1 if smc_dir == 'BULL' else -1 if smc_dir == 'BEAR' else 0
            smc_bull = 60 if smc_dir == 'BULL' else 40 if smc_dir == 'BEAR' else 50
        else:
            smc_score = 0; smc_bull = 50
        smc_detail = smc_best.get('verdict', 'N/A') + ' (' + str(smc_done) + '/7)'
    except:
        smc_score = 0; smc_bull = 50; smc_detail = 'Error'
    tool_scores.append({
        'name': 'SMC Chain', 'bias': smc_score, 'detail': smc_detail,
        'icon': '🎯', 'weight': 6, 'bull_pct': max(5, min(95, smc_bull))
    })

    # 16. Moving Average (weight: 10)
    if not ma_sys.get('error'):
        ma_score = 1 if 'BUY' in ma_sys['ma_signal'] else -1 if 'SELL' in ma_sys['ma_signal'] else 0
        ma_bull = ma_sys['ma_bull_pct']
        ma_detail = ma_sys['ma_signal'] + ' | ' + ma_sys['alignment']
        if ma_sys['cross_type']:
            ma_detail += ' | ' + ma_sys['cross_type']
    else:
        ma_score = 0; ma_bull = 50; ma_detail = 'No data'
    tool_scores.append({
        'name': 'MA System', 'bias': ma_score, 'detail': ma_detail,
        'icon': '📈', 'weight': 10, 'bull_pct': max(5, min(95, ma_bull))
    })

    # ══════════════════════════════════════════════════
    # ★ WEIGHTED PROBABILITY CALCULATION
    # ══════════════════════════════════════════════════
    # Institutional adjustment: ลด weight ถ้า sample size น้อย
    # Formula: adj_weight = base_weight × min(1, sqrt(sample_size / 100))
    # Prob H/L ใช้ prob_eligible เป็น sample, อื่นๆ = full weight
    for t in tool_scores:
        if t['name'] == 'Prob H/L' and prob_eligible > 0:
            conf_factor = min(1.0, (prob_eligible / 100) ** 0.5)
            t['weight'] = round(t['weight'] * conf_factor, 1)
            t['detail'] += ' [n=' + str(prob_eligible) + ' cf=' + format(conf_factor, '.2f') + ']'

    total_weight = sum(t['weight'] for t in tool_scores)
    weighted_bull = sum(t.get('bull_pct', 50) * t['weight'] for t in tool_scores) / total_weight if total_weight > 0 else 50
    weighted_bear = 100 - weighted_bull

    # Statistical confidence of the overall score
    # Based on: how many tools agree + sample sizes
    agreement = max(
        sum(1 for t in tool_scores if t.get('bull_pct', 50) > 55),
        sum(1 for t in tool_scores if t.get('bull_pct', 50) < 45)
    )
    stat_conf = round(agreement / len(tool_scores) * 100, 0) if tool_scores else 0
    conf_grade = 'HIGH' if stat_conf >= 70 else 'MED' if stat_conf >= 45 else 'LOW'

    # Count-based
    total_bull = sum(1 for t in tool_scores if t['bias'] > 0)
    total_bear = sum(1 for t in tool_scores if t['bias'] < 0)
    total_neut = sum(1 for t in tool_scores if t['bias'] == 0)
    total_tools = len(tool_scores)

    # Verdict based on weighted %
    if weighted_bull >= 65:
        overall = 'STRONG BUY'
        ov_col = C['green']
        ov_emoji = '🟢🟢'
    elif weighted_bull >= 55:
        overall = 'BUY BIAS'
        ov_col = C['green']
        ov_emoji = '🟢'
    elif weighted_bear >= 65:
        overall = 'STRONG SELL'
        ov_col = C['red']
        ov_emoji = '🔴🔴'
    elif weighted_bear >= 55:
        overall = 'SELL BIAS'
        ov_col = C['red']
        ov_emoji = '🔴'
    else:
        overall = 'NEUTRAL / WAIT'
        ov_col = C['yellow']
        ov_emoji = '⚪'

    # Bull/Bear bar widths
    bull_w = max(2, min(98, round(weighted_bull)))
    bear_w = 100 - bull_w

    # ── Overall verdict + % gauge ──
    conf_g_col = C['green'] if conf_grade == 'HIGH' else C['yellow'] if conf_grade == 'MED' else C['red']
    md(f"""<div style='text-align:center;padding:10px 0 8px 0;'>
        <div style='font-size:2.2em;'>{ov_emoji}</div>
        <div style='color:{ov_col};font-size:1.6em;font-weight:700;'>{overall}</div>
        <div style='font-size:0.75em;color:{conf_g_col};margin-top:4px;'>
          Statistical Confidence: {conf_grade} ({stat_conf:.0f}% tool agreement)
        </div>
      </div>""")

    # ── Probability Gauge Bar ──
    md(f"""<div style='margin:8px 20px 4px 20px;'>
        <div style='display:flex;justify-content:space-between;margin-bottom:4px;'>
          <span style='color:{C["green"]};font-size:1.3em;font-weight:700;'>
            ▲ {weighted_bull:.1f}%
          </span>
          <span style='color:{C["gray"]};font-size:0.78em;'>Weighted Probability</span>
          <span style='color:{C["red"]};font-size:1.3em;font-weight:700;'>
            {weighted_bear:.1f}% ▼
          </span>
        </div>
        <div style='display:flex;height:16px;border-radius:8px;overflow:hidden;
             border:1px solid rgba(255,255,255,0.15);'>
          <div style='width:{bull_w}%;background:linear-gradient(90deg,#004D25,#00FF88);'></div>
          <div style='width:{bear_w}%;background:linear-gradient(90deg,#FF4444,#7A1E1E);'></div>
        </div>
        <div style='display:flex;justify-content:space-between;margin-top:3px;'>
          <span style='color:{C["green"]};font-size:0.72em;'>BULLISH ขาขึ้น</span>
          <span style='color:{C["red"]};font-size:0.72em;'>BEARISH ขาลง</span>
        </div>
      </div>""")

    # ── Count summary ──
    md(f"""<div style='text-align:center;margin:6px 0 10px 0;'>
        <span style='color:{C["gray"]};font-size:0.78em;'>
          เครื่องมือ: {colored(str(total_bull), C['green'])} Bullish ·
          {colored(str(total_bear), C['red'])} Bearish ·
          {colored(str(total_neut), C['yellow'])} Neutral
          ({total_tools} tools · Weighted)
        </span>
      </div>""")

    # ── Tool-by-tool scorecard ──
    sc_l, sc_r = st.columns(2)
    half = (total_tools + 1) // 2
    for col_ref, items in [(sc_l, tool_scores[:half]), (sc_r, tool_scores[half:])]:
        with col_ref:
            for t in items:
                if t['bias'] > 0:
                    dot = colored('● BULL', C['green'])
                    bg = 'rgba(0,255,136,0.06)'
                    bdr = C['green']
                elif t['bias'] < 0:
                    dot = colored('● BEAR', C['red'])
                    bg = 'rgba(255,68,68,0.06)'
                    bdr = C['red']
                else:
                    dot = colored('● NEUT', C['yellow'])
                    bg = 'rgba(255,255,0,0.04)'
                    bdr = C['yellow']
                md(f"""<div style='font-size:0.76em;padding:5px 10px;margin:3px 0;
                     background:{bg};border-left:3px solid {bdr};border-radius:0 6px 6px 0;'>
                  <div style='display:flex;justify-content:space-between;align-items:center;'>
                    <span>{t['icon']} {Ice(t['name'])}</span>
                    <span>{dot}</span>
                  </div>
                  <div style='color:{C["gray"]};font-size:0.88em;margin-top:2px;'>{t['detail']}</div>
                </div>""")

    # ── Key Takeaways ──
    takeaways = []
    if weighted_bull >= 65:
        takeaways.append(colored('✅ ขาขึ้น ' + format(weighted_bull, '.1f') + '% — สัญญาณ Bullish แข็ง (' + str(total_bull) + '/' + str(total_tools) + ' tools)', C['green']))
    elif weighted_bear >= 65:
        takeaways.append(colored('⚠️ ขาลง ' + format(weighted_bear, '.1f') + '% — สัญญาณ Bearish แข็ง (' + str(total_bear) + '/' + str(total_tools) + ' tools)', C['red']))
    elif weighted_bull >= 55:
        takeaways.append(colored('🟢 ขาขึ้นมีโอกาสมากกว่า ' + format(weighted_bull, '.1f') + '% vs ' + format(weighted_bear, '.1f') + '%', C['green']))
    elif weighted_bear >= 55:
        takeaways.append(colored('🔴 ขาลงมีโอกาสมากกว่า ' + format(weighted_bear, '.1f') + '% vs ' + format(weighted_bull, '.1f') + '%', C['red']))
    else:
        takeaways.append(colored('⚪ ทั้งสองฝั่งใกล้เคียง (' + format(weighted_bull, '.1f') + '% vs ' + format(weighted_bear, '.1f') + '%) — ควรรอสัญญาณชัด', C['yellow']))
    if live_pct > GATE_THR:
        takeaways.append(colored('🏃 Chase Gate: ADR ใช้ไปมากแล้ว (' + format(live_pct, '.0f') + '%) ระวังเข้าช้า', C['orange']))
    if sess_overlap:
        takeaways.append(colored('🔥 Session Overlap: Volume สูง โอกาสเคลื่อนไหวแรง', C['gold']))
    if not sess_active:
        takeaways.append(colored('💤 ตลาดปิด: ควรรอ session ถัดไป', C['gray']))
    # News Filter Warning
    if news_status == 'DANGER':
        takeaways.insert(0, colored('⛔ NEWS LOCKOUT: ' + news_msg + ' — ห้ามเปิด order ใหม่!', C['red']))
    elif news_status == 'CAUTION':
        takeaways.append(colored('📰 ' + news_msg, C['yellow']))
    # Volatility Regime Warning
    if vol_regime == 'EXTREME':
        takeaways.append(colored('🌋 Volatility EXTREME (P' + format(adr_pctile,'.0f') + '%) — ลด lot size, ขยาย SL', C['red']))
    elif vol_regime == 'HIGH':
        takeaways.append(colored('📈 Volatility HIGH (P' + format(adr_pctile,'.0f') + '%) — ระวังไส้เทียนยาว', C['yellow']))
    if fib_near:
        fn = fib_near[0]
        takeaways.append(colored('📐 ราคาใกล้ Fib ' + fn['label'] + ' ★' * fn['stars'] + ' — potential reaction zone', C['purple']))
    if vr_val < 0.4:
        takeaways.append(colored('⚡ Volatility ต่ำมาก: ระวัง breakout/ช่วง sideways', C['yellow']))
    # TD Sequential takeaway
    if td_h4['signal_strength'] >= 55:
        td_s = td_h4['signal']
        if 'BUY' in td_s:
            td_msg = '🔢 TD Sequential: ' + td_s.replace('_', ' ') + ' — สัญญาณ exhaustion ขาลง (เตรียม BUY)'
            if td_h4['perfect']: td_msg += ' ★PERFECT'
            takeaways.append(colored(td_msg, C['green']))
        elif 'SELL' in td_s:
            td_msg = '🔢 TD Sequential: ' + td_s.replace('_', ' ') + ' — สัญญาณ exhaustion ขาขึ้น (เตรียม SELL)'
            if td_h4['perfect']: td_msg += ' ★PERFECT'
            takeaways.append(colored(td_msg, C['red']))

    if takeaways:
        md(f"<div style='margin-top:10px;padding:8px 14px;background:rgba(168,218,255,0.04);"
           f"border-radius:6px;border:1px solid rgba(168,218,255,0.15);'>"
           f"<div style='color:{C['ice']};font-weight:700;font-size:0.82em;margin-bottom:4px;'>💡 KEY TAKEAWAYS</div>"
           + "<br>".join(takeaways) + "</div>")

    md("</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ AI DECISION LAYER — Single Score Engine
    # ═══════════════════════════════════════════════════════
    ai_dec = ai_decision_engine(
        tool_scores, weighted_bull, news_status, vol_regime, vol_scale,
        sess_active, sess_overlap, ms, live_pct, GATE_THR,
        trend_dir, conf_grade, curr_price, d_piv, mr_ms, atr_floor
    )

    ai_score = ai_dec['score']
    ai_action = ai_dec['action']
    ai_emoji = ai_dec['action_emoji']
    ai_conf = ai_dec['confidence']
    ai_size = ai_dec['size']
    ai_timing = ai_dec['timing']

    # Score color
    if ai_score >= 30: sc_col = C['green']
    elif ai_score <= -30: sc_col = C['red']
    else: sc_col = C['yellow']

    # Size color
    sz_col = C['green'] if ai_size == 'FULL' else C['yellow'] if ai_size in ['HALF','QUARTER'] else C['gray']

    # Timing color
    tm_col = C['green'] if ai_timing == 'NOW' else C['yellow'] if 'WAIT' in ai_timing else C['red']

    md(f"""<div style='border:3px solid {sc_col};border-radius:12px;
         padding:20px 24px;margin-bottom:12px;background:rgba(10,22,40,0.9);'>
      <div style='color:{C['gold']};font-size:1.2em;font-weight:700;letter-spacing:3px;margin-bottom:12px;text-align:center;'>
        🤖 AI DECISION LAYER
      </div>
      <div style='text-align:center;padding:8px 0;'>
        <div style='font-size:3em;'>{ai_emoji}</div>
        <div style='color:{sc_col};font-size:2.2em;font-weight:800;letter-spacing:2px;'>{ai_action}</div>
        <div style='font-size:1.4em;color:{sc_col};margin:8px 0;'>SCORE: {ai_score:+d}/100</div>
      </div>
    </div>""")

    # Score gauge bar (simple table-based)
    bar_left = max(1, (ai_score + 100) // 2)
    bar_right = 100 - bar_left
    md(f"""<div style='max-width:420px;margin:0 auto 12px auto;'>
      <div style='display:flex;justify-content:space-between;font-size:0.65em;color:{C['gray']};'>
        <span>STRONG SELL -100</span><span>0</span><span>+100 STRONG BUY</span>
      </div>
      <div style='display:flex;height:18px;border-radius:9px;overflow:hidden;'>
        <div style='width:{bar_left}%;background:{C['red'] if ai_score<0 else C['gray']};'></div>
        <div style='width:4px;background:{C['gold']};'></div>
        <div style='width:{bar_right}%;background:{C['green'] if ai_score>0 else C['gray']};'></div>
      </div>
    </div>""")

    # Decision details
    gb = ai_dec['group_bias']
    _gray = C['gray']
    _gold = C['gold']
    md(f"""<div style='display:flex;justify-content:space-around;margin:16px 0;text-align:center;'>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>CONFIDENCE</div>
          <div style='color:{sc_col};font-size:1.5em;font-weight:700;'>{ai_conf}%</div>
        </div>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>SIZE</div>
          <div style='color:{sz_col};font-size:1.5em;font-weight:700;'>{ai_size}</div>
        </div>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>TIMING</div>
          <div style='color:{tm_col};font-size:1.5em;font-weight:700;'>{ai_timing}</div>
        </div>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>CONFLUENCE</div>
          <div style='color:{_gold};font-size:1.5em;font-weight:700;'>×{ai_dec['confluence_mult']:.1f}</div>
        </div>
      </div>""")

    # Group confluence map
    md(f"<div style='font-size:0.72em;margin:8px 0;text-align:center;'>")
    for gname, gbias in gb.items():
        gc = C['green'] if gbias == 'BULL' else C['red'] if gbias == 'BEAR' else C['gray']
        gl = '▲' if gbias == 'BULL' else '▼' if gbias == 'BEAR' else '—'
        md(f"<span style='display:inline-block;padding:3px 10px;margin:2px;border-radius:12px;border:1px solid {gc};color:{gc};font-size:0.9em;'>{gl} {gname}</span>")
    _gray = C['gray']
    md(f"<br><span style='color:{_gray};font-size:0.8em;'>{ai_dec['bull_groups']}/5 Bull · {ai_dec['bear_groups']}/5 Bear</span></div>")

    # Reasons + Penalties
    _red = C['red']
    _white = C['white']
    if ai_dec['penalties']:
        md(f"<div style='margin:8px 0;padding:6px 12px;background:rgba(255,0,0,0.05);border-radius:6px;font-size:0.72em;'>")
        for p in ai_dec['penalties']:
            md(f"<span style='color:{_red};'>{p}</span><br>")
        md("</div>")

    if ai_dec['reasons']:
        md(f"<div style='margin:8px 0;padding:6px 12px;background:rgba(0,255,136,0.03);border-radius:6px;font-size:0.72em;'>")
        for r in ai_dec['reasons']:
            md(f"<span style='color:{_white};'>{r}</span><br>")
        md("</div>")

    md("</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ TRADING PLAN — aligned with AI Decision
    # ═══════════════════════════════════════════════════════
    # Use AI Decision action instead of simple 'overall'
    if 'BUY' in ai_action:
        plan_dir = 'BUY'
        plan_col = C['green']
        plan_bg = 'rgba(0,255,136,0.08)'
        plan_emoji = '🟢'
        plan_entry = curr_price
        plan_sl = curr_price - atr_floor
        # TP = nearest resistance levels above price (smart targets)
        up_targets = sorted([
            ('MR1', mr_ms['MR1']), ('R1', d_piv['R1']),
            ('MR2', mr_ms['MR2']), ('R2', d_piv['R2']),
            ('MR3', mr_ms['MR3']), ('R3', d_piv['R3']),
        ], key=lambda x: x[1])
        tp_list = [(name, lvl) for name, lvl in up_targets if lvl > curr_price + 1]
        plan_tp1 = tp_list[0] if len(tp_list) >= 1 else ('R1', curr_price + atr_floor)
        plan_tp2 = tp_list[1] if len(tp_list) >= 2 else ('R2', curr_price + atr_floor * 2)
        plan_tp3 = tp_list[2] if len(tp_list) >= 3 else ('R3', curr_price + atr_floor * 3)
    elif 'SELL' in ai_action:
        plan_dir = 'SELL'
        plan_col = C['red']
        plan_bg = 'rgba(255,68,68,0.08)'
        plan_emoji = '🔴'
        plan_entry = curr_price
        plan_sl = curr_price + atr_floor
        dn_targets = sorted([
            ('MS1', mr_ms['MS1']), ('S1', d_piv['S1']),
            ('MS2', mr_ms['MS2']), ('S2', d_piv['S2']),
            ('MS3', mr_ms['MS3']), ('S3', d_piv['S3']),
        ], key=lambda x: x[1], reverse=True)
        tp_list = [(name, lvl) for name, lvl in dn_targets if lvl < curr_price - 1]
        plan_tp1 = tp_list[0] if len(tp_list) >= 1 else ('S1', curr_price - atr_floor)
        plan_tp2 = tp_list[1] if len(tp_list) >= 2 else ('S2', curr_price - atr_floor * 2)
        plan_tp3 = tp_list[2] if len(tp_list) >= 3 else ('S3', curr_price - atr_floor * 3)
    else:
        plan_dir = 'WAIT'
        plan_col = C['yellow']
        plan_bg = 'rgba(255,255,0,0.04)'
        plan_emoji = '⚪'
        plan_entry = plan_sl = 0
        plan_tp1 = plan_tp2 = plan_tp3 = ('—', 0)

    md(f"<div class='section-title'>📋 TRADING PLAN</div>")

    if plan_dir != 'WAIT':
        base_lot = lot_size_calc(plan_entry, plan_sl) if plan_entry != plan_sl else 0
        # AI size adjustment
        if ai_size == 'FULL':     plan_lot = base_lot
        elif ai_size == 'HALF':   plan_lot = round(base_lot * 0.5, 2)
        elif ai_size == 'QUARTER':plan_lot = round(base_lot * 0.25, 2)
        else:                     plan_lot = 0
        risk_amt = ACCOUNT_BALANCE * RISK_PERCENT / 100
        rr1 = abs(plan_tp1[1] - plan_entry) / abs(plan_sl - plan_entry) if plan_sl != plan_entry else 0
        rr2 = abs(plan_tp2[1] - plan_entry) / abs(plan_sl - plan_entry) if plan_sl != plan_entry else 0
        rr3 = abs(plan_tp3[1] - plan_entry) / abs(plan_sl - plan_entry) if plan_sl != plan_entry else 0

        # Bias alignment check: compare simple signal vs Executive Summary
        if (signal == 'BUY' and 'BUY' in ai_action) or (signal == 'SELL' and 'SELL' in ai_action):
            align_txt = colored('✅ ALIGNED', C['green'])
            align_note = 'Signal + AI Decision สอดคล้องกัน'
        elif signal == 'WAIT':
            align_txt = colored('⚠️ AI ONLY', C['yellow'])
            align_note = 'AI Decision (' + ai_action + ') — Signal = WAIT'
        else:
            align_txt = colored('⚠️ CONFLICT', C['orange'])
            align_note = 'Signal=' + signal + ' vs AI=' + ai_action + ' — ใช้ AI Decision เป็นหลัก'

        md(f"""<div style='background:{plan_bg};border:2px solid {plan_col};border-radius:10px;padding:14px 18px;'>
          <div style='display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;'>
            <div style='color:{plan_col};font-weight:700;font-size:1.2em;'>
              {plan_emoji} {plan_dir} SETUP — {ai_action} (Score: {ai_score:+d})
            </div>
            <div style='font-size:0.78em;'>{align_txt}</div>
          </div>
          <div style='font-size:0.72em;color:{C["gray"]};margin-bottom:8px;'>
            {align_note} | AI Score: {ai_score:+d} | Size: {ai_size} | Timing: {ai_timing}
          </div>
          <table style='width:100%;font-size:0.88em;border-collapse:collapse;'>
            <tr style='color:{C["gray"]};font-size:0.8em;'>
              <td>Entry</td><td>SL</td>
              <td>TP1 ({plan_tp1[0]})</td><td>TP2 ({plan_tp2[0]})</td><td>TP3 ({plan_tp3[0]})</td>
              <td>Lot</td><td>Risk</td></tr>
            <tr style='font-weight:700;'>
              <td>${plan_entry:.2f}</td>
              <td style='color:{C["red"]};'>${plan_sl:.2f}</td>
              <td style='color:{C["green"]};'>${plan_tp1[1]:.2f}<br><small style='color:{C["gray"]};'>R:R {rr1:.1f}</small></td>
              <td style='color:{C["green"]};'>${plan_tp2[1]:.2f}<br><small style='color:{C["gray"]};'>R:R {rr2:.1f}</small></td>
              <td style='color:{C["gold"]};'>${plan_tp3[1]:.2f}<br><small style='color:{C["gray"]};'>R:R {rr3:.1f}</small></td>
              <td style='color:{C["yellow"]};'>{plan_lot:.2f}</td>
              <td style='color:{C["orange"]};'>${risk_amt:.0f}</td>
            </tr>
          </table>
        </div>""")

        # News Warning Banner
        if news_status == 'DANGER':
            md(f"""<div style='background:rgba(255,0,0,0.15);border:2px solid {C['red']};border-radius:8px;padding:10px;margin:8px 0;text-align:center;'>
              <span style='color:{C["red"]};font-weight:700;font-size:1em;'>
                ⛔ NEWS LOCKOUT — {news_msg}
              </span><br>
              <span style='color:{C["gray"]};font-size:0.75em;'>
                ระบบล็อคการเปิด order ใหม่ช่วง ±30 นาทีรอบข่าว High Impact
              </span>
            </div>""")
        elif news_status == 'CAUTION':
            md(f"""<div style='background:rgba(255,200,0,0.08);border:1px solid {C['yellow']};border-radius:6px;padding:6px;margin:6px 0;text-align:center;font-size:0.78em;'>
              {colored(news_msg, C['yellow'])}
            </div>""")

        bc1, bc2, _ = st.columns([1.5, 1, 3])
        with bc1:
            if news_status == 'DANGER':
                st.button(f"⛔ LOCKED — {news_event}", disabled=True, use_container_width=True)
            elif st.button(f"✅ EXECUTE {plan_dir}", type="primary", use_container_width=True):
                res, msg = execute_trade(plan_dir, plan_entry, plan_sl, plan_tp1[1], plan_lot)
                if res: st.success(f"{msg}"); time.sleep(2); st.rerun()
                else: st.error(msg)
        with bc2:
            if st.button("❌ REJECT", use_container_width=True): st.warning("Rejected")
    else:
        md(f"""<div class='hint-wait' style='padding:14px;'>
          ⏸️ {Y(ai_action)} — AI Score: {ai_score:+d} (need ≥30 or ≤-30)
          (Bull: {weighted_bull:.1f}% vs Bear: {weighted_bear:.1f}%)<br>
          <span style='font-size:0.8em;color:{C["gray"]};'>ควรรอสัญญาณ ≥55% จาก tools ก่อนเข้าเทรด</span>
        </div>""")
    st.divider()

    positions=get_positions()
    md(f"<div class='section-title'>📌 POSITIONS ({len(positions)})</div>")
    if positions:
        total_pnl = sum(pos.profit for pos in positions)
        pnl_col = C['green'] if total_pnl >= 0 else C['red']
        md(f"<div style='font-size:0.82em;margin-bottom:6px;'>Total Floating P/L: {colored('$'+format(total_pnl,'.2f'), pnl_col)}</div>")
        for pos in positions:
            pt="BUY" if pos.type==mt5.POSITION_TYPE_BUY else "SELL"; pfl=pos.profit
            pc1,pc2,pc3=st.columns([2,2,1])
            pc1.write(f"#{pos.ticket} **{pt}** {pos.volume}lot @ ${pos.price_open:.2f}")
            pc2.markdown(f"<span style='color:{C['green'] if pfl>=0 else C['red']}'>P/L: ${pfl:.2f}</span>",unsafe_allow_html=True)
            with pc3:
                if st.button("❌",key=f"cls_{pos.ticket}"):
                    r,m=close_pos(pos.ticket); (st.success(m) if r else st.error(m)); time.sleep(1); st.rerun()
    else: md(f"<div style='color:{C['gray']};'>No open positions</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ TRADE HISTORY & STATISTICS
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>📈 TRADE HISTORY & STATISTICS</div>")

    # Reuse trade_stats already calculated above (line ~2697)
    # trade_stats is already available from earlier calc_full_trade_stats call

    if trade_stats['total'] > 0:
        ts_l, ts_r = st.columns([1.2, 1])

        with ts_l:
            # Win/Loss summary bar
            wr = trade_stats['win_rate']
            lr = trade_stats['loss_rate']
            wr_col = C['green'] if wr >= 55 else C['yellow'] if wr >= 45 else C['red']
            net_col = C['green'] if trade_stats['net_pnl'] >= 0 else C['red']

            md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
              {Ice('── Performance Overview ──')}<br>
              {Ice('Total Trades:')} {Go(str(trade_stats['total']))} &nbsp;|&nbsp;
              {G('Win: '+str(trade_stats['wins']))} &nbsp;|&nbsp;
              {R('Loss: '+str(trade_stats['losses']))} &nbsp;|&nbsp;
              {Gy('BE: '+str(trade_stats['be']))}<br>
              <div style='display:flex;height:16px;border-radius:8px;overflow:hidden;margin:6px 0;'>
                <div style='width:{max(2,wr)}%;background:{C["green"]};display:flex;align-items:center;justify-content:center;font-size:0.65em;color:#000;font-weight:700;'>{wr:.0f}%</div>
                <div style='width:{max(2,lr)}%;background:{C["red"]};display:flex;align-items:center;justify-content:center;font-size:0.65em;color:#000;font-weight:700;'>{lr:.0f}%</div>
              </div>
              {Ice('Net P/L:')} {colored('$'+format(trade_stats['net_pnl'],'.2f'), net_col)} &nbsp;|&nbsp;
              {G('Profit: $'+format(trade_stats['total_profit'],'.2f'))} &nbsp;|&nbsp;
              {R('Loss: $'+format(trade_stats['total_loss'],'.2f'))}<br>
              {Ice('Avg Win:')} {G('$'+format(trade_stats['avg_win'],'.2f'))} &nbsp;|&nbsp;
              {Ice('Avg Loss:')} {R('$'+format(trade_stats['avg_loss'],'.2f'))}<br>
              {Ice('Largest Win:')} {G('$'+format(trade_stats['largest_win'],'.2f'))} &nbsp;|&nbsp;
              {Ice('Largest Loss:')} {R('$'+format(trade_stats['largest_loss'],'.2f'))}
            </div>""")

        with ts_r:
            # Risk metrics
            pf_col = C['green'] if trade_stats['profit_factor'] > 1.5 else C['yellow'] if trade_stats['profit_factor'] > 1 else C['red']
            sh_col = C['green'] if trade_stats['sharpe'] > 1 else C['yellow'] if trade_stats['sharpe'] > 0 else C['red']
            exp_col = C['green'] if trade_stats['expectancy'] > 0 else C['red']

            md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
              {Ice('── Risk Metrics ──')}<br>
              {Ice('Win Rate:')} {colored(format(wr,'.1f')+'%', wr_col)}<br>
              {Ice('Profit Factor:')} {colored(format(trade_stats['profit_factor'],'.2f'), pf_col)}<br>
              {Ice('Avg R:R:')} {Go(format(trade_stats['avg_rr'],'.2f'))}<br>
              {Ice('Expectancy:')} {colored('$'+format(trade_stats['expectancy'],'.2f'), exp_col)} per trade<br>
              {Ice('Sharpe:')} {colored(format(trade_stats['sharpe'],'.2f'), sh_col)}<br>
              {Ice('Max Drawdown:')} {R('$'+format(trade_stats['max_drawdown'],'.2f'))}<br>
              {Ice('── Streaks ──')}<br>
              {G('Max Win Streak:')} {G(str(trade_stats['max_consecutive_wins']))}<br>
              {R('Max Loss Streak:')} {R(str(trade_stats['max_consecutive_losses']))}<br>
              {Ice('Avg Duration:')} {Gy(format(trade_stats['avg_duration'],'.0f')+' min')}
            </div>""")

        # Trade Journal (last trades)
        with st.expander(f"📋 Trade Journal (last {min(20, len(trade_stats['trades']))} trades)"):
            recent_trades = list(reversed(trade_stats['trades'][-20:]))  # newest first
            if recent_trades:
                for t in recent_trades:
                    r = t.get('result', 'N/A')
                    r_icon = '🟢' if r == 'WIN' else '🔴' if r == 'LOSS' else '⚪'
                    r_col = C['green'] if r == 'WIN' else C['red'] if r == 'LOSS' else C['gray']
                    profit = t.get('profit', 0)
                    side = t.get('signal', t.get('type', '?'))
                    entry = t.get('entry', t.get('price', 0))
                    close_p = t.get('close', t.get('price', 0))
                    ts = t.get('ts_close', t.get('time', t.get('ts', '')))
                    ticket = t.get('ticket', '-')
                    lot = t.get('lot', t.get('volume', 0))
                    dur = t.get('duration_min', 0)

                    md(f"""<div style='display:flex;justify-content:space-between;padding:4px 8px;
                         margin:2px 0;border-left:3px solid {r_col};font-size:0.73em;
                         background:rgba(255,255,255,0.02);border-radius:0 4px 4px 0;'>
                      <span>{r_icon} #{ticket} {colored(side, r_col)} {lot}lot</span>
                      <span>E:{entry:.2f} → C:{close_p:.2f}</span>
                      <span style='color:{r_col};font-weight:700;'>${profit:.2f}</span>
                      <span style='color:{C["gray"]};'>{ts[-8:] if len(str(ts))>8 else ts}</span>
                    </div>""")
            else:
                md(f"<span style='color:{C['gray']};'>No closed trades</span>")

        # Equity Curve (simple text-based)
        if len(trade_stats['trades']) >= 3:
            with st.expander("📊 Equity Curve"):
                equity = [0]
                for t in trade_stats['trades']:
                    equity.append(equity[-1] + t.get('profit', 0))
                # Simple sparkline
                peak = max(equity) if equity else 0
                low = min(equity) if equity else 0
                rng = peak - low if peak != low else 1
                bars_html = '<div style="display:flex;align-items:flex-end;height:60px;gap:1px;">'
                for e in equity[1:]:
                    h = max(2, int((e - low) / rng * 55))
                    bar_col = C['green'] if e >= 0 else C['red']
                    bars_html += f"<div style='width:6px;height:{h}px;background:{bar_col};border-radius:1px;'></div>"
                bars_html += '</div>'
                md(bars_html)
                md(f"<div style='font-size:0.7em;color:{C['gray']};'>Peak: ${peak:.2f} | Low: ${low:.2f} | Current: ${equity[-1]:.2f}</div>")

    else:
        md(f"<div style='color:{C['gray']};font-size:0.82em;padding:10px;'>ยังไม่มีประวัติเทรด — ระบบจะเริ่มบันทึกเมื่อ EXECUTE + CLOSE ออเดอร์</div>")

    with st.expander("🔍 Scoring"): [st.write(r) for r in reasons]

    if auto_refresh:
        try:
            from streamlit_autorefresh import st_autorefresh
            st_autorefresh(interval=30000, limit=None, key="auto_refresh_timer")
        except ImportError:
            # Fallback: ใช้ st.empty() + rerun (ดีกว่า time.sleep)
            import time as _time
            _time.sleep(30); st.rerun()
