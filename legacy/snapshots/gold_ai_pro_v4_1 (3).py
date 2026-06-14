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

UPDATE_INTERVAL  = 30
M1_BARS          = 100
LOG_FILE         = "volume_monitor_log.json"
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
    rates=mt5.copy_rates_from_pos(symbol,tf,0,bars)
    if rates is None or len(rates)==0: return None
    df=pd.DataFrame(rates); df['time']=pd.to_datetime(df['time'],unit='s')
    df.drop_duplicates('time',inplace=True); return df.reset_index(drop=True)

def get_daily_ohlcv(symbol,days=400):
    rates=mt5.copy_rates_from_pos(symbol,mt5.TIMEFRAME_D1,0,days)
    if rates is None: return None
    df=pd.DataFrame(rates); df['time']=pd.to_datetime(df['time'],unit='s'); return df.reset_index(drop=True)

def get_weekly_ohlcv(symbol,weeks=60):
    rates=mt5.copy_rates_from_pos(symbol,mt5.TIMEFRAME_W1,0,weeks)
    if rates is None: return None
    df=pd.DataFrame(rates); df['time']=pd.to_datetime(df['time'],unit='s'); return df.reset_index(drop=True)

def get_monthly_ohlcv(symbol,months=36):
    rates=mt5.copy_rates_from_pos(symbol,mt5.TIMEFRAME_MN1,0,months)
    if rates is None: return None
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

def calc_vwap(df):
    """
    VWAP + Standard Deviation Bands (Bloomberg/Institutional standard)
    Returns: (vwap_price, delta_from_vwap, band_1u, band_1d, band_2u, band_2d)
    σ = sqrt(Σ(Vol × (TP - VWAP)²) / Σ(Vol))
    """
    df=df.copy(); df['tp']=(df['high']+df['low']+df['close'])/3
    df['date']=df['time'].dt.date; today=df['date'].iloc[-1]; sm=df['date']==today
    if sm.sum()>0:
        s=df[sm].copy(); ctv=(s['tp']*s['tick_volume']).cumsum()
        cv=s['tick_volume'].cumsum().replace(0,np.nan); sv=ctv/cv
        v=round(sv.iloc[-1],2) if pd.notna(sv.iloc[-1]) else round(df['close'].iloc[-1],2)
        # VWAP StdDev Bands
        vwap_series = sv.fillna(method='ffill')
        sq_dev = s['tick_volume'] * (s['tp'] - vwap_series)**2
        var = sq_dev.cumsum() / cv
        std = var.apply(lambda x: x**0.5 if pd.notna(x) and x>=0 else 0)
        sigma = round(std.iloc[-1],2) if len(std)>0 and pd.notna(std.iloc[-1]) else 0
    else:
        ctv=(df['tp']*df['tick_volume']).cumsum()
        cv=df['tick_volume'].cumsum().replace(0,np.nan); v=round((ctv/cv).iloc[-1],2)
        vwap_series = (ctv/cv).fillna(method='ffill')
        sq_dev = df['tick_volume'] * (df['tp'] - vwap_series)**2
        var = sq_dev.cumsum() / cv
        std = var.apply(lambda x: x**0.5 if pd.notna(x) and x>=0 else 0)
        sigma = round(std.iloc[-1],2) if len(std)>0 and pd.notna(std.iloc[-1]) else 0
    b1u=round(v+sigma,2); b1d=round(v-sigma,2)
    b2u=round(v+sigma*2,2); b2d=round(v-sigma*2,2)
    return v,round(df['close'].iloc[-1]-v,2),b1u,b1d,b2u,b2d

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
# ★ FIBONACCI SYSTEM v2 — D1+W1 Stable · Confluence-First
# ═══════════════════════════════════════════════════════
FIB_RATIOS     = [0.236, 0.382, 0.500, 0.618, 0.786]
FIB_EXT_RATIOS = [1.000, 1.272, 1.618, 2.618]

def find_confirmed_swing(df, lookback=60, fractal_n=5):
    """
    หา Swing High/Low ที่ **ยืนยันแล้ว** ด้วย fractal detection
    ไม่ใช่แค่ max/min ธรรมดา → เสถียรกว่ามาก
    fractal_n = จำนวน bars ที่ต้องยืนยันทั้งซ้าย-ขวา
    """
    recent = df.tail(lookback).reset_index(drop=True)
    if len(recent) < fractal_n * 3:
        return None, None, 'N/A'
    # หา confirmed fractal highs/lows
    f_highs = []
    f_lows = []
    for i in range(fractal_n, len(recent) - fractal_n):
        wh = recent['high'].iloc[i - fractal_n:i + fractal_n + 1].values
        wl = recent['low'].iloc[i - fractal_n:i + fractal_n + 1].values
        if recent['high'].iloc[i] == max(wh):
            f_highs.append({'idx': i, 'price': recent['high'].iloc[i]})
        if recent['low'].iloc[i] == min(wl):
            f_lows.append({'idx': i, 'price': recent['low'].iloc[i]})
    if not f_highs or not f_lows:
        # Fallback: ใช้ simple max/min
        hi = recent['high'].idxmax()
        lo = recent['low'].idxmin()
        sh = recent['high'].iloc[hi]
        sl_v = recent['low'].iloc[lo]
        d = 'UP' if lo < hi else 'DOWN'
        return sh, sl_v, d
    # ใช้ fractal ล่าสุดที่ price สูงสุด/ต่ำสุด
    best_high = max(f_highs, key=lambda x: x['price'])
    best_low = min(f_lows, key=lambda x: x['price'])
    d = 'UP' if best_low['idx'] < best_high['idx'] else 'DOWN'
    return best_high['price'], best_low['price'], d

def calc_fib_levels(swing_high, swing_low, direction):
    """คำนวณ Fib Retracement + Extension levels"""
    if swing_high is None or swing_low is None:
        return {}, {}
    rng = swing_high - swing_low
    if rng <= 0:
        return {}, {}
    retrace = {}
    ext = {}
    if direction == 'UP':
        for r in FIB_RATIOS:
            retrace[r] = round(swing_high - rng * r, 2)
        for r in FIB_EXT_RATIOS:
            ext[r] = round(swing_low + rng * r, 2)
    else:
        for r in FIB_RATIOS:
            retrace[r] = round(swing_low + rng * r, 2)
        for r in FIB_EXT_RATIOS:
            ext[r] = round(swing_high - rng * r, 2)
    return retrace, ext

def calc_fib_touch_prob(df_daily, levels_dict, direction, swing_high, swing_low,
                        lookback=250, adr_cv=1.0, adr_base=5):
    """
    Touch Probability สำหรับ Fib levels — methodology เดียวกับ Pivot prob
    """
    if not levels_dict:
        return {}
    recent = df_daily.tail(lookback + adr_base + 1).reset_index(drop=True)
    n = len(recent)
    si = max(adr_base, n - lookback)
    cnt = {k: 0 for k in levels_dict}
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
        H = curr['high']
        L = curr['low']
        for k, lv in levels_dict.items():
            if direction == 'UP':
                if lv <= swing_high:
                    if L <= lv: cnt[k] += 1
                else:
                    if H >= lv: cnt[k] += 1
            else:
                if lv >= swing_low:
                    if H >= lv: cnt[k] += 1
                else:
                    if L <= lv: cnt[k] += 1
    if eligible == 0:
        return {k: 0 for k in levels_dict}
    return {k: int(round(v / eligible * 100)) for k, v in cnt.items()}

def build_stable_fib_table(df_d, df_w, df_d_prob, d_piv, mr_ms,
                           lookback=250, adr_cv=1.0, adr_base=5, cz_thr=6.0):
    """
    ★ MASTER FUNCTION: สร้าง Fib table ที่เสถียรและน่าเชื่อถือ
    1) หา swing จาก D1 (60 bars, fractal=5) + W1 (30 bars, fractal=3)
    2) คำนวณ Fib levels ทั้ง 2 ชุด
    3) Merge → หา cross-TF confluence
    4) คำนวณ touch probability
    5) หา Fib-Pivot confluence
    6) ให้ Confidence rating ★ ★★ ★★★
    """
    # ── D1 Swing ──
    d1_h, d1_l, d1_dir = find_confirmed_swing(df_d, lookback=60, fractal_n=5)
    d1_ret, d1_ext = calc_fib_levels(d1_h, d1_l, d1_dir)

    # ── W1 Swing ──
    w1_h, w1_l, w1_dir = find_confirmed_swing(df_w, lookback=30, fractal_n=3)
    w1_ret, w1_ext = calc_fib_levels(w1_h, w1_l, w1_dir)

    # ── Touch Probability (D1 data เป็นฐาน) ──
    all_d1 = {}
    all_d1.update(d1_ret)
    all_d1.update(d1_ext)
    d1_probs = calc_fib_touch_prob(df_d_prob, all_d1, d1_dir, d1_h, d1_l,
                                    lookback, adr_cv, adr_base) if d1_h else {}
    all_w1 = {}
    all_w1.update(w1_ret)
    all_w1.update(w1_ext)
    w1_probs = calc_fib_touch_prob(df_d_prob, all_w1, w1_dir, w1_h, w1_l,
                                    lookback, adr_cv, adr_base) if w1_h else {}

    # ── Pivot levels สำหรับ confluence ──
    pivot_levels = {}
    pivot_levels.update(d_piv)
    pivot_levels.update(mr_ms)

    # ── Build unified level table ──
    # แต่ละ level มี: price, ratio, type(ret/ext), sources[], conf_stars, touch_prob, pivot_match
    unified = []

    def add_levels(levels, probs, tf_name, ltype):
        for ratio, price in levels.items():
            prob = probs.get(ratio, 0)
            # หา pivot match
            piv_match = None
            piv_dist = 999
            for pk, pv in pivot_levels.items():
                d = abs(price - pv)
                if d < piv_dist:
                    piv_dist = d
                    piv_match = pk if d <= cz_thr else None
            unified.append({
                'ratio': ratio, 'price': price, 'type': ltype,
                'tf': tf_name, 'prob': prob,
                'piv_match': piv_match, 'piv_dist': round(piv_dist, 1),
            })

    if d1_ret: add_levels(d1_ret, d1_probs, 'D1', 'Retrace')
    if d1_ext: add_levels(d1_ext, d1_probs, 'D1', 'Extend')
    if w1_ret: add_levels(w1_ret, w1_probs, 'W1', 'Retrace')
    if w1_ext: add_levels(w1_ext, w1_probs, 'W1', 'Extend')

    # ── Merge cross-TF: D1 level ใกล้ W1 level → ★★★ ──
    merged = []
    used_w1 = set()
    for d_lv in [x for x in unified if x['tf'] == 'D1']:
        # หา W1 level ที่ใกล้ที่สุด
        best_w1 = None
        best_dist = cz_thr + 1
        for j, w_lv in enumerate([x for x in unified if x['tf'] == 'W1']):
            dist = abs(d_lv['price'] - w_lv['price'])
            if dist <= cz_thr and dist < best_dist and j not in used_w1:
                best_w1 = w_lv
                best_dist = dist
                best_j = j
        # Confidence scoring
        sources = ['D1']
        if best_w1:
            sources.append('W1')
            used_w1.add(best_j)
            avg_price = round((d_lv['price'] + best_w1['price']) / 2, 2)
            avg_prob = int(round((d_lv['prob'] * 0.4 + best_w1['prob'] * 0.6)))  # W1 weight สูงกว่า
        else:
            avg_price = d_lv['price']
            avg_prob = d_lv['prob']

        has_pivot = d_lv['piv_match'] is not None
        if has_pivot:
            sources.append('Pivot')

        stars = len(sources)  # 1=D1 only, 2=D1+W1 or D1+Pivot, 3=D1+W1+Pivot

        r_pct = format(d_lv['ratio'] * 100, '.1f') + '%'
        merged.append({
            'label': r_pct, 'ratio': d_lv['ratio'], 'price': avg_price,
            'type': d_lv['type'], 'prob': avg_prob,
            'sources': sources, 'stars': stars,
            'piv_match': d_lv['piv_match'],
            'd1_price': d_lv['price'],
            'w1_price': best_w1['price'] if best_w1 else None,
        })

    # เพิ่ม W1 levels ที่ไม่ได้ merge (standalone W1)
    for j, w_lv in enumerate([x for x in unified if x['tf'] == 'W1']):
        if j not in used_w1:
            sources = ['W1']
            has_pivot = w_lv['piv_match'] is not None
            if has_pivot: sources.append('Pivot')
            r_pct = format(w_lv['ratio'] * 100, '.1f') + '%'
            merged.append({
                'label': r_pct, 'ratio': w_lv['ratio'], 'price': w_lv['price'],
                'type': w_lv['type'], 'prob': w_lv['prob'],
                'sources': sources, 'stars': len(sources),
                'piv_match': w_lv['piv_match'],
                'd1_price': None, 'w1_price': w_lv['price'],
            })

    # เรียงตาม confidence แล้ว price
    merged.sort(key=lambda x: (-x['stars'], -x['prob']))

    # Swing info สำหรับ display
    swing_info = {
        'd1': {'high': d1_h, 'low': d1_l, 'dir': d1_dir},
        'w1': {'high': w1_h, 'low': w1_l, 'dir': w1_dir},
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


def ict_scan_all(df_h4, df_d, ms_h4, d_piv, mr_ms, fib_levels, curr_price, adr):
    """
    Full ICT scan: FVG + IFVG + OB + Demand/Supply on H4 + D1
    Returns categorized zones sorted by relevance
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

    # Filter: only zones within 2× ADR from current price
    max_dist = adr * 2 if adr > 0 else 500
    all_zones = result['fvg'] + result['ifvg'] + result['ob'] + result['demand'] + result['supply']
    near = [z for z in all_zones if z['dist'] <= max_dist]

    # Add confluence scores
    near = ict_find_confluence(near, d_piv, mr_ms, fib_levels)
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

# [13] Hit rate — track signal accuracy (load from log)
def calc_hit_rate(trade_log_file):
    logs = load_log(trade_log_file)
    if not logs: return 0, 0, 0.0
    total = len(logs)
    wins = sum(1 for lg in logs if lg.get('profit', 0) > 0)
    rate = round(wins / total * 100, 1) if total > 0 else 0.0
    return wins, total, rate

# [13b] Risk Metrics — Bloomberg/Institutional standard
def calc_risk_metrics(trade_log_file, df_daily=None):
    """
    คำนวณ risk metrics ระดับสถาบัน:
    - Sharpe Ratio: (avg_return - risk_free) / stdev_return (annualized)
    - Max Drawdown: สูญเสียสูงสุดจาก equity peak
    - Profit Factor: gross_profit / gross_loss
    - Expectancy: (win_rate × avg_win) - (loss_rate × avg_loss)
    - Recovery Factor: net_profit / max_drawdown

    Source 1: Trade Log (ถ้ามี trades ≥ 10)
    Source 2: Daily Returns (ถ้าไม่มี trade log)
    """
    result = {'sharpe': 0.0, 'max_dd': 0.0, 'max_dd_pct': 0.0,
              'profit_factor': 0.0, 'expectancy': 0.0, 'recovery': 0.0,
              'avg_win': 0.0, 'avg_loss': 0.0, 'source': 'N/A', 'total_trades': 0}

    logs = load_log(trade_log_file)

    # ── Source 1: Trade Log ──
    if logs and len(logs) >= 5:
        profits = [lg.get('profit', 0) for lg in logs if 'profit' in lg]
        if len(profits) >= 5:
            wins = [p for p in profits if p > 0]
            losses = [p for p in profits if p < 0]
            result['total_trades'] = len(profits)
            result['source'] = 'Trade Log (' + str(len(profits)) + ' trades)'

            # Avg win/loss
            result['avg_win'] = round(sum(wins)/len(wins), 2) if wins else 0
            result['avg_loss'] = round(sum(losses)/len(losses), 2) if losses else 0

            # Profit Factor = gross profit / |gross loss|
            gp = sum(wins) if wins else 0
            gl = abs(sum(losses)) if losses else 0.01
            result['profit_factor'] = round(gp / gl, 2)

            # Expectancy = (win_rate × avg_win) - (loss_rate × avg_loss)
            wr = len(wins) / len(profits) if profits else 0
            lr = len(losses) / len(profits) if profits else 0
            result['expectancy'] = round(wr * result['avg_win'] + lr * result['avg_loss'], 2)

            # Equity curve → Max Drawdown
            equity = [0]
            for p in profits: equity.append(equity[-1] + p)
            peak = equity[0]; dd = 0
            for e in equity:
                if e > peak: peak = e
                dd_now = peak - e
                if dd_now > dd: dd = dd_now
            result['max_dd'] = round(dd, 2)

            # Sharpe (simple: avg/stdev of trade returns)
            import statistics
            if len(profits) >= 3:
                avg_r = statistics.mean(profits)
                std_r = statistics.stdev(profits) if len(profits) > 1 else 1
                result['sharpe'] = round(avg_r / std_r * (252**0.5), 2) if std_r > 0 else 0

            # Recovery Factor = net profit / max drawdown
            net = sum(profits)
            result['recovery'] = round(net / dd, 2) if dd > 0 else 0

            return result

    # ── Source 2: Daily Returns (proxy) ──
    if df_daily is not None and len(df_daily) >= 30:
        returns = df_daily['close'].pct_change().dropna().tail(250)
        if len(returns) >= 20:
            import statistics
            avg_r = statistics.mean(returns)
            std_r = statistics.stdev(returns) if len(returns) > 1 else 0.001
            result['sharpe'] = round((avg_r / std_r) * (252**0.5), 2) if std_r > 0 else 0

            # Max Drawdown from daily closes
            closes = df_daily['close'].tail(250).values
            peak = closes[0]; dd = 0; dd_pct = 0
            for c in closes:
                if c > peak: peak = c
                dd_now = peak - c
                dd_pct_now = dd_now / peak * 100 if peak > 0 else 0
                if dd_now > dd: dd = dd_now; dd_pct = dd_pct_now
            result['max_dd'] = round(dd, 2)
            result['max_dd_pct'] = round(dd_pct, 1)
            result['source'] = 'Daily Returns (250d)'

    return result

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
        except: return []
    return []

def save_trade_log(record):
    logs=load_log(TRADE_LOG_FILE); logs.append(record)
    with open(TRADE_LOG_FILE,'w') as f: json.dump(logs,f,indent=2)

def execute_trade(signal,entry,sl,tp,lot_size):
    si=mt5.symbol_info(SYMBOL)
    if si is None: return None,f"Symbol {SYMBOL} not found"
    if not si.visible: mt5.symbol_select(SYMBOL,True)
    otype=mt5.ORDER_TYPE_BUY if signal=='BUY' else mt5.ORDER_TYPE_SELL
    tick=mt5.symbol_info_tick(SYMBOL); price=tick.ask if signal=='BUY' else tick.bid
    req={"action":mt5.TRADE_ACTION_DEAL,"symbol":SYMBOL,"volume":lot_size,
         "type":otype,"price":price,"sl":sl,"tp":tp,"deviation":20,
         "magic":234000,"comment":f"WINTERv4_{signal}_{datetime.now().strftime('%H%M%S')}",
         "type_time":mt5.ORDER_TIME_GTC,"type_filling":mt5.ORDER_FILLING_IOC}
    res=mt5.order_send(req)
    if res.retcode!=mt5.TRADE_RETCODE_DONE: return None,f"Error {res.retcode}: {res.comment}"
    save_trade_log({"ts":datetime.now().isoformat(),"ticket":res.order,"signal":signal,"entry":price,"sl":sl,"tp":tp,"lot":lot_size})
    return res,"✅ Order sent!"

def get_positions():
    pos=mt5.positions_get(symbol=SYMBOL); return list(pos) if pos else []

def close_pos(ticket):
    pos=mt5.positions_get(ticket=ticket)
    if not pos: return None,"Not found"
    p=pos[0]; otype=mt5.ORDER_TYPE_SELL if p.type==mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY
    tick=mt5.symbol_info_tick(SYMBOL); price=tick.bid if p.type==mt5.POSITION_TYPE_BUY else tick.ask
    req={"action":mt5.TRADE_ACTION_DEAL,"symbol":SYMBOL,"volume":p.volume,
         "type":otype,"position":ticket,"price":price,"deviation":20,
         "magic":234000,"comment":"WINTERv4_Close",
         "type_time":mt5.ORDER_TIME_GTC,"type_filling":mt5.ORDER_FILLING_IOC}
    res=mt5.order_send(req)
    return (res,"✅ Closed!") if res.retcode==mt5.TRADE_RETCODE_DONE else (None,f"Err {res.retcode}")

def lot_size_calc(entry,sl):
    risk_usd=ACCOUNT_BALANCE*RISK_PERCENT/100; sl_dist=abs(entry-sl)
    if sl_dist==0: return 0.01
    return max(0.01,min(round(risk_usd/(sl_dist*100),2),10.0))


# ═══════════════════════════════════════════════════════
# ══════════════ HARMONIC ENGINE v2 ═════════════════════
# ═══════════════════════════════════════════════════════
# Adaptive swing order ตาม TF
HARM_SWING_ORDER = {
    'M15':3, 'M30':4, 'H1':5, 'H2':5, 'H4':7, 'D1':10, 'W1':10
}
# Minimum XA range (จุด) เพื่อกรอง noise
HARM_MIN_XA = {
    'M15':5.0, 'M30':8.0, 'H1':12.0, 'H2':15.0, 'H4':25.0, 'D1':50.0, 'W1':80.0
}

# Pattern definitions: ค่า ideal + ค่า weight สำหรับ scoring
HARMONIC_PATTERNS = {
    'Gartley':   {'XAB':(0.618,), 'ABC':(0.382,0.886), 'BCD':(1.272,1.618), 'XAD':(0.786,), 'weight':1.0},
    'Bat':       {'XAB':(0.382,0.500), 'ABC':(0.382,0.886), 'BCD':(1.618,2.618), 'XAD':(0.886,), 'weight':1.0},
    'Alt Bat':   {'XAB':(0.382,), 'ABC':(0.382,0.886), 'BCD':(2.000,3.618), 'XAD':(1.130,), 'weight':0.9},
    'Butterfly': {'XAB':(0.786,), 'ABC':(0.382,0.886), 'BCD':(1.618,2.618), 'XAD':(1.272,1.618), 'weight':1.0},
    'Crab':      {'XAB':(0.382,0.618), 'ABC':(0.382,0.886), 'BCD':(2.240,3.618), 'XAD':(1.618,), 'weight':1.0},
    'Deep Crab': {'XAB':(0.886,), 'ABC':(0.382,0.886), 'BCD':(2.000,3.618), 'XAD':(1.618,), 'weight':0.9},
    'Shark':     {'XAB':(0.446,0.618), 'ABC':(1.130,1.618), 'BCD':(0.886,1.130), 'XAD':(0.886,1.130), 'weight':0.8},
    'Cypher':    {'XAB':(0.382,0.618), 'ABC':(1.130,1.414), 'BCD':(0.786,), 'XAD':(0.786,), 'weight':0.9},
    'ABCD':      {'XAB':None, 'ABC':(0.618,0.786), 'BCD':(1.272,1.618), 'XAD':None, 'weight':0.7},
    'Three Drives': {'XAB':None, 'ABC':(0.618,0.786), 'BCD':(1.272,1.618), 'XAD':(1.272,1.618), 'weight':0.8},
}

def find_swing_points_v2(df, order=5):
    """Fractal swing detection with strength score"""
    highs, lows = [], []
    h = df['high'].values; l = df['low'].values
    t = df['time'].values; v = df['tick_volume'].values
    for i in range(order, len(df) - order):
        window_h = h[i-order:i+order+1]
        window_l = l[i-order:i+order+1]
        if h[i] == max(window_h):
            # Strength = ยิ่งสูงกว่า neighbor มาก ยิ่ง strong
            strength = (h[i] - np.mean(window_h)) / max(h[i] - min(window_h), 0.01)
            highs.append({'idx':i, 'price':h[i], 'time':t[i], 'vol':v[i], 'strength':round(strength,3)})
        if l[i] == min(window_l):
            strength = (np.mean(window_l) - l[i]) / max(max(window_l) - l[i], 0.01)
            lows.append({'idx':i, 'price':l[i], 'time':t[i], 'vol':v[i], 'strength':round(strength,3)})
    return highs, lows

def ratio_score(actual, targets, tol):
    """คะแนน 0-100 ตามระยะห่างจาก ideal ratio"""
    if targets is None: return 100.0  # ไม่มี target = pass
    if len(targets) == 1:
        dev = abs(actual - targets[0])
        if dev > tol: return 0.0
        return round(max(0, (1 - dev / tol)) * 100, 1)
    else:
        mid = (targets[0] + targets[1]) / 2
        half_range = (targets[1] - targets[0]) / 2 + tol
        dev = abs(actual - mid)
        if dev > half_range: return 0.0
        return round(max(0, (1 - dev / half_range)) * 100, 1)

def detect_harmonics_v2(df, tf_name='H4', tol=0.07, min_quality=40):
    """
    Harmonic Pattern Scanner v2
    - Adaptive swing order ตาม TF
    - Quality scoring 0-100%
    - Min XA range filter
    - Volume confirmation at D
    """
    order = HARM_SWING_ORDER.get(tf_name, 5)
    min_xa = HARM_MIN_XA.get(tf_name, 10.0)

    highs, lows = find_swing_points_v2(df, order=order)
    if len(highs) < 2 or len(lows) < 2:
        return []

    # Build alternating swing sequence
    all_swings = sorted(
        [{'type':'H', **p} for p in highs] + [{'type':'L', **p} for p in lows],
        key=lambda x: x['idx']
    )
    alt = []
    for s in all_swings:
        if not alt or alt[-1]['type'] != s['type']:
            alt.append(s)
        else:
            if s['type'] == 'H' and s['price'] > alt[-1]['price']: alt[-1] = s
            elif s['type'] == 'L' and s['price'] < alt[-1]['price']: alt[-1] = s

    patterns_found = []
    seen = set()  # dedup key

    for i in range(len(alt) - 4):
        X, A, B, Cp, D = alt[i], alt[i+1], alt[i+2], alt[i+3], alt[i+4]
        xp, ap, bp, cp, dp = X['price'], A['price'], B['price'], Cp['price'], D['price']

        # Min XA range filter
        xa_range = abs(ap - xp)
        if xa_range < min_xa:
            continue

        xab = abs(bp - ap) / xa_range if xa_range > 0 else 0
        abc_range = abs(bp - ap)
        abc = abs(cp - bp) / abc_range if abc_range > 0 else 0
        bc_range = abs(bp - cp)
        bcd = abs(dp - cp) / bc_range if bc_range > 1e-9 else 0
        xad = abs(dp - xp) / xa_range if xa_range > 0 else 0

        bullish = X['type'] == 'L'

        for pname, rules in HARMONIC_PATTERNS.items():
            # Score each ratio
            s_xab = ratio_score(xab, rules['XAB'], tol)
            s_abc = ratio_score(abc, rules['ABC'], tol)
            s_bcd = ratio_score(bcd, rules['BCD'], tol)
            s_xad = ratio_score(xad, rules['XAD'], tol)

            # คำนวณ scores เฉพาะ ratio ที่มี target
            active_scores = []
            if rules['XAB'] is not None: active_scores.append(s_xab)
            if rules['ABC'] is not None: active_scores.append(s_abc)
            if rules['BCD'] is not None: active_scores.append(s_bcd)
            if rules['XAD'] is not None: active_scores.append(s_xad)

            if not active_scores:
                continue

            # ถ้า ratio ไหน = 0 (นอก tolerance) → fail
            if any(s == 0 for s in active_scores):
                continue

            # Weighted quality score
            base_quality = sum(active_scores) / len(active_scores) * rules['weight']

            # Volume confirmation at D point (+10 ถ้า volume สูงกว่า mean)
            vol_bonus = 0
            if D['vol'] > 0:
                # เทียบ vol ที่ D กับ average ของ zone
                zone_vols = [s['vol'] for s in alt[i:i+5] if 'vol' in s]
                if zone_vols:
                    avg_vol = np.mean(zone_vols)
                    if D['vol'] > avg_vol * 1.2:
                        vol_bonus = 10
                    elif D['vol'] > avg_vol:
                        vol_bonus = 5

            # Swing strength bonus
            strength_bonus = min(10, (D.get('strength', 0.5) * 20))

            quality = round(min(100, base_quality + vol_bonus + strength_bonus), 1)

            if quality < min_quality:
                continue

            # Dedup: ป้องกัน pattern ซ้ำ (ใช้ D idx + direction)
            key = f"{pname}_{D['idx']}_{int(bullish)}"
            if key in seen:
                continue
            seen.add(key)

            direction = 'BULLISH' if bullish else 'BEARISH'
            if bullish:
                prz_low = round(min(bp, cp) - xa_range * 0.03, 2)
                prz_high = round(dp + xa_range * 0.03, 2)
            else:
                prz_low = round(dp - xa_range * 0.03, 2)
                prz_high = round(max(bp, cp) + xa_range * 0.03, 2)

            patterns_found.append({
                'name': pname, 'direction': direction, 'quality': quality,
                'X': xp, 'A': ap, 'B': bp, 'C': cp, 'D': dp,
                'x_idx': X['idx'], 'a_idx': A['idx'], 'b_idx': B['idx'], 'c_idx': Cp['idx'], 'd_idx': D['idx'],
                'x_time': X['time'], 'a_time': A['time'], 'b_time': B['time'], 'c_time': Cp['time'], 'd_time': D['time'],
                'XAB': round(xab, 3), 'ABC': round(abc, 3),
                'BCD': round(bcd, 3), 'XAD': round(xad, 3),
                's_xab': s_xab, 's_abc': s_abc, 's_bcd': s_bcd, 's_xad': s_xad,
                'vol_confirm': vol_bonus > 0,
                'prz_low': prz_low, 'prz_high': prz_high, 'prz_est': round(dp, 2),
                'bar_idx': D['idx'], 'bar_time': D['time'],
                'complete': D['idx'] >= len(df) - 3,
                'tf': tf_name,
            })

    # Sort: complete first, then by quality
    patterns_found.sort(key=lambda x: (-int(x['complete']), -x['quality']))
    return patterns_found[:15]


# ═══════════════════════════════════════════════════════
# ══════════════ HARMONIC CHART DRAWING ═════════════════
# ═══════════════════════════════════════════════════════
def draw_harmonic_chart(df, pat, curr_price):
    """
    Draw candlestick chart + XABCD pattern overlay using Plotly
    - Candlesticks zoomed around pattern
    - XABCD lines (purple) + XD dashed
    - Fib ratio labels on each leg
    - PRZ shaded zone
    - Current price dashed line
    """
    x_idx = pat.get('x_idx', 0)
    d_idx = pat.get('d_idx', len(df)-1)
    span = max(1, d_idx - x_idx)
    pad = max(8, int(span * 0.4))
    start = max(0, x_idx - pad)
    end = min(len(df) - 1, d_idx + pad)
    sl = df.iloc[start:end+1].copy().reset_index(drop=True)

    if len(sl) < 5:
        return None

    fig = go.Figure()

    # --- Candlesticks ---
    fig.add_trace(go.Candlestick(
        x=sl['time'], open=sl['open'], high=sl['high'],
        low=sl['low'], close=sl['close'],
        increasing_line_color='#1B9C5A', increasing_fillcolor='#0D6B3E',
        decreasing_line_color='#B02A2A', decreasing_fillcolor='#7A1E1E',
        name='OHLC', whiskerwidth=0.4, opacity=0.85,
    ))

    # --- XABCD points ---
    pts = [
        ('X', pat['X'], pat.get('x_time')),
        ('A', pat['A'], pat.get('a_time')),
        ('B', pat['B'], pat.get('b_time')),
        ('C', pat['C'], pat.get('c_time')),
        ('D', pat['D'], pat.get('d_time')),
    ]
    # ถ้าไม่มี time ก็ข้าม chart
    if any(t is None for _, _, t in pts):
        return None

    is_bull = pat['direction'] == 'BULLISH'
    pat_color = '#00E676' if is_bull else '#FF5252'
    line_color = '#B388FF'

    # --- XA, AB, BC, CD legs ---
    xs = [p[2] for p in pts]
    ys = [p[1] for p in pts]
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode='lines+markers',
        line=dict(color=line_color, width=2.5),
        marker=dict(size=9, color=line_color, symbol='diamond',
                    line=dict(width=1.5, color='#FFD700')),
        showlegend=False, hoverinfo='skip',
    ))

    # --- XD dashed diagonal ---
    fig.add_trace(go.Scatter(
        x=[pts[0][2], pts[4][2]], y=[pts[0][1], pts[4][1]],
        mode='lines', line=dict(color='#7C4DFF', width=1.2, dash='dot'),
        showlegend=False, hoverinfo='skip',
    ))

    # --- AC dashed diagonal ---
    fig.add_trace(go.Scatter(
        x=[pts[0][2], pts[2][2]], y=[pts[0][1], pts[2][1]],
        mode='lines', line=dict(color='rgba(179,136,255,0.3)', width=1, dash='dot'),
        showlegend=False, hoverinfo='skip',
    ))
    fig.add_trace(go.Scatter(
        x=[pts[1][2], pts[3][2]], y=[pts[1][1], pts[3][1]],
        mode='lines', line=dict(color='rgba(179,136,255,0.3)', width=1, dash='dot'),
        showlegend=False, hoverinfo='skip',
    ))

    # --- Point labels (X A B C D) ---
    for label, price, t in pts:
        is_high_pt = (is_bull and label in ['A','C']) or (not is_bull and label in ['X','B','D'])
        ay_offset = -28 if is_high_pt else 28
        fig.add_annotation(
            x=t, y=price, text=f"<b>{label}</b>",
            font=dict(color='#FFD700', size=13),
            showarrow=True, arrowhead=0, arrowwidth=1.5, arrowcolor='#FFD700',
            ax=0, ay=ay_offset,
            bgcolor='rgba(10,14,26,0.85)', bordercolor='#FFD700', borderwidth=1, borderpad=3,
        )

    # --- Fib ratio labels ---
    fib_labels = [
        ('XAB', pat['XAB'], pts[1][2], (pts[1][1]+pts[2][1])/2),
        ('ABC', pat['ABC'], pts[2][2], (pts[2][1]+pts[3][1])/2),
        ('BCD', pat['BCD'], pts[3][2], (pts[3][1]+pts[4][1])/2),
    ]
    for fname, fval, fx, fy in fib_labels:
        fig.add_annotation(
            x=fx, y=fy, text=format(fval, '.3f'),
            font=dict(color='#FFFF00', size=9),
            showarrow=False,
            bgcolor='rgba(0,0,0,0.75)', borderpad=2,
        )
    # XAD label
    xad_x = pts[2][2]
    xad_y = (pts[0][1] + pts[4][1]) / 2
    fig.add_annotation(
        x=xad_x, y=xad_y, text='XAD=' + format(pat['XAD'], '.3f'),
        font=dict(color='#CE93D8', size=9), showarrow=False,
        bgcolor='rgba(0,0,0,0.75)', borderpad=2,
    )

    # --- PRZ zone ---
    fig.add_hrect(
        y0=pat['prz_low'], y1=pat['prz_high'],
        fillcolor='rgba(179,136,255,0.12)',
        line=dict(color='#B388FF', width=1, dash='dot'),
        annotation_text='  PRZ', annotation_position='top left',
        annotation_font=dict(color='#B388FF', size=10),
    )

    # --- Current Price ---
    fig.add_hline(
        y=curr_price,
        line=dict(color='#FFD700', width=1.2, dash='dash'),
        annotation_text='  $' + format(curr_price, ',.2f'),
        annotation_position='right',
        annotation_font=dict(color='#FFD700', size=10),
    )

    # --- Layout ---
    q = pat['quality']
    q_stars = '★' * min(5, int(q / 20)) + '☆' * max(0, 5 - min(5, int(q / 20)))
    title_txt = (
        pat['name'] + ' ' + pat['direction'] + '  [' + pat['tf'] + ']  ·  '
        + 'Quality ' + format(q, '.0f') + '%  ' + q_stars
    )
    fig.update_layout(
        template='plotly_dark',
        paper_bgcolor='#0a0e1a', plot_bgcolor='#080c16',
        height=420,
        margin=dict(l=5, r=60, t=40, b=5),
        xaxis_rangeslider_visible=False,
        yaxis=dict(side='right', gridcolor='rgba(255,255,255,0.04)',
                   tickformat=',.2f', tickfont=dict(size=10)),
        xaxis=dict(gridcolor='rgba(255,255,255,0.04)',
                   tickfont=dict(size=9)),
        showlegend=False,
        title=dict(text=title_txt, font=dict(color=pat_color, size=13),
                   x=0.01, xanchor='left'),
    )

    return fig


# ═══════════════════════════════════════════════════════
# ══════════════ VOLUME MONITOR v2 ══════════════════════
# ═══════════════════════════════════════════════════════
TF_MAP = {'M1':mt5.TIMEFRAME_M1,'M5':mt5.TIMEFRAME_M5,'M15':mt5.TIMEFRAME_M15,
           'M30':mt5.TIMEFRAME_M30,'H1':mt5.TIMEFRAME_H1,'H4':mt5.TIMEFRAME_H4,'D1':mt5.TIMEFRAME_D1}

def get_tf_data(symbol, tf_name='M1', bars=100):
    tf = TF_MAP.get(tf_name, mt5.TIMEFRAME_M1)
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars)
    if rates is None or len(rates) == 0: return None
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

def _to_py(val):
    if isinstance(val,(np.integer,)):return int(val)
    if isinstance(val,(np.floating,)):return float(val)
    if isinstance(val,(np.bool_,)):return bool(val)
    return val

def save_volume_log(data):
    logs=load_log(LOG_FILE)
    logs.append({'timestamp':datetime.now().isoformat(),'signal':str(data['signal']),
                 'buy_pct':_to_py(data['buy_pct']),'sell_pct':_to_py(data['sell_pct']),
                 'volume_ratio':_to_py(data['volume_ratio']),'obv':_to_py(data['obv']),'mfi':_to_py(data['mfi']),
                 'stars':data.get('stars',0)})
    logs=logs[-1000:]
    with open(LOG_FILE,'w') as f: json.dump(logs,f,indent=2)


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
      <div style='color:{C["gold"]};font-size:0.7em;'>v4.1 — Harmonic v2 + Volume v2</div></div>""")
    md(f"<div style='color:{C['cyan']};font-weight:700;margin-bottom:4px;'>📌 DISPLAY MODE</div>")
    mode=st.radio("",["❄️ Winter Edition (H4)","📊 Volume Monitor v2","🔺 Harmonic Scanner v2","🎯 SMC Scalper"],index=0,label_visibility="collapsed")
    st.divider()
    md(f"<div style='color:{C['cyan']};font-weight:700;margin-bottom:4px;'>⚙️ SETTINGS</div>")
    symbol_input=st.text_input("Symbol (Trade/Price)",value=SYMBOL)
    SYMBOL=symbol_input.strip(); PROB_SYMBOL=SYMBOL

    if "Winter" in mode:
        md(f"<div style='color:{C['ice']};font-size:0.8em;font-weight:700;'>Winter Options</div>")
        LOOKBACK=st.slider("Lookback (bars)",1,500,250); K_FLOOR=st.slider("ATR K-Floor",0.5,3.0,1.0,0.1)
        ACCOUNT_BALANCE=st.number_input("Account Balance ($)",value=10000,step=1000)
        RISK_PERCENT=st.slider("Risk %",0.5,5.0,1.0,0.1); GATE_THR=st.slider("Chase Gate (%)",20,100,50)
        ADR_CV=st.slider("ADR Filter cv",0.0,2.0,1.0,0.1); CZ_THRESHOLD=st.slider("CZ Threshold",1.0,20.0,6.0,0.5)
        SWING_ORDER=st.slider("Swing Order (Nova HL)",5,30,20)
        auto_refresh=st.checkbox("🔄 Auto Refresh (30s)",value=False)
    elif "Volume" in mode:
        md(f"<div style='color:{C['ice']};font-size:0.8em;font-weight:700;'>Volume v2 Options</div>")
        UPDATE_INTERVAL=st.slider("Update Interval (s)",10,120,30)
        VOL_TF=st.selectbox("Timeframe",['M1','M5','M15','M30','H1','H4','D1'],index=0)
        M1_BARS=st.slider("Bars",50,500,100)
        VOLUME_SPIKE_MULT=st.slider("Spike Multiplier",1.0,3.0,1.5,0.1)
        MFI_OVERBOUGHT=st.slider("MFI Overbought",60,95,80)
        MFI_OVERSOLD=st.slider("MFI Oversold",5,40,20)
        auto_refresh=st.checkbox(f"🔄 Auto Refresh ({UPDATE_INTERVAL}s)",value=True)
    elif "Harmonic" in mode:
        md(f"<div style='color:{C['purple']};font-size:0.8em;font-weight:700;'>🔺 Harmonic v2 Options</div>")
        h_tf=st.selectbox("Primary TF",['M15','M30','H1','H2','H4','D1','W1'],index=4)
        h_bars=st.slider("Bars to scan",100,2000,500)
        h_tol=st.slider("Fib Tolerance",0.02,0.15,0.05,0.01)
        h_min_q=st.slider("Min Quality Score",10,80,40,5,help="คะแนนขั้นต่ำ 0-100% สำหรับแสดง pattern")
        h_multi_tf=st.checkbox("🔄 Multi-TF Scan",value=True,help="สแกนทุก TF ตั้งแต่ primary ขึ้นไป")
        h_auto=st.checkbox("🔄 Auto Refresh (60s)",value=False)
        auto_refresh=h_auto
    elif "SMC" in mode:
        md(f"<div style='color:{C['gold']};font-size:0.8em;font-weight:700;'>🎯 SMC Scalper Options</div>")
        smc_bars=st.slider("Bars to scan",100,500,200)
        smc_auto=st.checkbox("🔄 Auto Refresh (15s)",value=True)
        auto_refresh=smc_auto
    else: auto_refresh=False

    st.divider()
    md(f"<div style='color:{C['gray']};font-size:0.7em;'>🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>")
    if st.button("🔄 Refresh Now",use_container_width=True): st.rerun()


# ═══════════════════════════════════════════════════════
# WINTER EDITION UI (unchanged from v4)
# ═══════════════════════════════════════════════════════
if "Winter" in mode:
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
    chase_on, adaptive_on = get_chase_adaptive(GATE_THR, ADR_CV)          # [10] Chase/Adaptive
    entry_ref = curr_price                                                # [11] Entry ref
    defs_str = get_defs_string(ADR_CV, LOOKBACK)                          # [12] Defs
    hit_wins, hit_total, hit_rate = calc_hit_rate(TRADE_LOG_FILE)         # [13] Hit rate
    risk_m = calc_risk_metrics(TRADE_LOG_FILE, df_d)                     # [13b] Risk metrics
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

    # ★ ICT Zones (FVG + IFVG + OB + Demand/Supply on H4 + D1)
    ict_zones = ict_scan_all(df_h4, df_d, ms, d_piv, mr_ms, fib_levels, curr_price, adr)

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

    # ★ FIBONACCI D1+W1 PROBABILITY SECTION
    md(f"<div class='section-title'>📐 FIBONACCI D1+W1 · STABLE LEVELS</div>")
    d1s = fib_swings.get('d1', {})
    w1s = fib_swings.get('w1', {})
    d1_ok = d1s.get('high') is not None
    w1_ok = w1s.get('high') is not None
    if d1_ok or w1_ok:
        # Swing info
        swing_parts = []
        if d1_ok:
            d1dc = C['green'] if d1s['dir'] == 'UP' else C['red']
            d1_rng = format(d1s['high'] - d1s['low'], '.0f')
            swing_parts.append(
                Ice('D1:') + ' ' + colored(d1s['dir'], d1dc)
                + ' H=' + Go(format(d1s['high'], '.0f'))
                + ' L=' + Go(format(d1s['low'], '.0f'))
                + ' [' + Y(d1_rng) + ']'
            )
        if w1_ok:
            w1dc = C['green'] if w1s['dir'] == 'UP' else C['red']
            w1_rng = format(w1s['high'] - w1s['low'], '.0f')
            swing_parts.append(
                Ice('W1:') + ' ' + colored(w1s['dir'], w1dc)
                + ' H=' + Go(format(w1s['high'], '.0f'))
                + ' L=' + Go(format(w1s['low'], '.0f'))
                + ' [' + Y(w1_rng) + ']'
            )
        md(f"<div style='font-size:0.74em;color:{C['gray']};margin-bottom:8px;'>"
           + " &nbsp;|&nbsp; ".join(swing_parts)
           + "</div>")

        # ── Reliable Zones (★★★ and ★★ only) ──
        reliable = [lv for lv in fib_levels if lv['stars'] >= 2]
        other = [lv for lv in fib_levels if lv['stars'] == 1]

        if reliable:
            md(f"<div style='color:{C['gold']};font-weight:700;font-size:0.85em;margin-bottom:4px;'>"
               f"🏆 RELIABLE ZONES ({len(reliable)} levels · ★★ ขึ้นไป)</div>")
            for lv in reliable:
                stars_txt = '★' * lv['stars'] + '☆' * max(0, 3 - lv['stars'])
                src_tags = ''
                for s in lv['sources']:
                    sc = C['cyan'] if s == 'D1' else C['purple'] if s == 'W1' else C['gold']
                    src_tags += (f"<span style='display:inline-block;background:rgba(255,255,255,0.05);"
                                 f"border:1px solid {sc};border-radius:3px;padding:0 4px;"
                                 f"font-size:0.85em;color:{sc};margin-right:3px;'>{s}</span>")
                p_col = C['green'] if lv['prob'] >= 55 else C['yellow'] if lv['prob'] >= 30 else C['red']
                type_col = C['purple'] if lv['type'] == 'Retrace' else C['orange']
                near = abs(curr_price - lv['price']) < adr * 0.12
                near_tag = colored(' ◄ NEAR', C['gold']) if near else ''
                piv_tag = ''
                if lv['piv_match']:
                    piv_tag = ' × ' + colored(lv['piv_match'], C['gold'])
                price_str = format(lv['price'], '.2f')
                md(f"""<div style='font-size:0.76em;padding:4px 10px;margin:3px 0;
                     background:rgba(255,215,0,0.04);border-left:3px solid {type_col};
                     border-radius:0 6px 6px 0;display:flex;align-items:center;justify-content:space-between;'>
                  <div>
                    {colored(stars_txt, C['gold'])} &nbsp;
                    {colored(lv['type'], type_col)} {Ice(lv['label'])}
                    &nbsp;= {Go(price_str)}{piv_tag}{near_tag}
                  </div>
                  <div style='text-align:right;'>
                    {src_tags} &nbsp;
                    Touch: {colored(str(lv['prob'])+'%', p_col)}
                  </div>
                </div>""")
        else:
            md(f"<div style='font-size:0.78em;color:{C['gray']};'>ไม่พบ Reliable Zone (★★+) — ลองลด CZ Threshold</div>")

        # ── Other Levels (★ เดียว) แสดงใน expander ──
        if other:
            with st.expander(f"📊 Single-TF Levels (★ · {len(other)} levels)"):
                for lv in other:
                    src = lv['sources'][0] if lv['sources'] else '?'
                    sc = C['cyan'] if src == 'D1' else C['purple']
                    p_col = C['green'] if lv['prob'] >= 55 else C['yellow'] if lv['prob'] >= 30 else C['red']
                    type_col = C['purple'] if lv['type'] == 'Retrace' else C['orange']
                    md(f"""<div style='font-size:0.74em;padding:2px 8px;'>
                      ☆ {colored(lv['type'], type_col)} {Ice(lv['label'])}
                      = {Go(format(lv['price'],'.2f'))}
                      [{colored(src, sc)}]
                      Touch: {colored(str(lv['prob'])+'%', p_col)}
                    </div>""")
    else:
        md(f"<div style='font-size:0.78em;color:{C['gray']};'>Fibonacci: ไม่พบ swing ที่ชัดเจนจาก D1/W1</div>")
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

    # 7. Volatility (weight: 3 — info)
    vr_score = 0
    vr_text = 'VR=' + format(vr_val, '.2f') + ' (' + rw_status + ')'
    if vr_val < 0.5: vr_text += ' → range แคบ ระวัง false break'
    elif vr_val > 1.2: vr_text += ' → volatile สูง โอกาสทะลุ'
    tool_scores.append({
        'name': 'Volatility', 'bias': vr_score, 'detail': vr_text,
        'icon': '⚡', 'weight': 3, 'bull_pct': 50
    })

    # 8. Reach / Chase (weight: 5)
    reach_score = -1 if live_pct > GATE_THR else 0
    reach_text = format(live_pct, '.1f') + '% of ADR'
    if live_pct > GATE_THR: reach_text += ' → CHASE ZONE!'
    elif live_pct > 60: reach_text += ' → เริ่มอิ่มตัว'
    else: reach_text += ' → ยังมี room'
    tool_scores.append({
        'name': 'Reach', 'bias': reach_score, 'detail': reach_text,
        'icon': '🏃', 'weight': 5, 'bull_pct': 50 if live_pct <= GATE_THR else 30
    })

    # 9. Session (weight: 4)
    sess_score = 1 if sess_overlap else 0 if sess_active else -1
    sess_text = sess_name + (' · OVERLAP 🔥' if sess_overlap else '')
    tool_scores.append({
        'name': 'Session', 'bias': sess_score, 'detail': sess_text,
        'icon': '🕐', 'weight': 4, 'bull_pct': 50  # session ไม่ bias ทิศทาง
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
    # ★ TRADING PLAN — aligned with Executive Summary bias
    # ═══════════════════════════════════════════════════════
    # Derive plan direction from Executive Summary verdict (not simple signal)
    if 'BUY' in overall:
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
    elif 'SELL' in overall:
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
        plan_lot = lot_size_calc(plan_entry, plan_sl) if plan_entry != plan_sl else 0
        risk_amt = ACCOUNT_BALANCE * RISK_PERCENT / 100
        rr1 = abs(plan_tp1[1] - plan_entry) / abs(plan_sl - plan_entry) if plan_sl != plan_entry else 0
        rr2 = abs(plan_tp2[1] - plan_entry) / abs(plan_sl - plan_entry) if plan_sl != plan_entry else 0
        rr3 = abs(plan_tp3[1] - plan_entry) / abs(plan_sl - plan_entry) if plan_sl != plan_entry else 0

        # Bias alignment check: compare simple signal vs Executive Summary
        if (signal == 'BUY' and 'BUY' in overall) or (signal == 'SELL' and 'SELL' in overall):
            align_txt = colored('✅ ALIGNED', C['green'])
            align_note = 'Signal + Executive Summary สอดคล้องกัน'
        elif signal == 'WAIT':
            align_txt = colored('⚠️ EXEC ONLY', C['yellow'])
            align_note = 'Executive Summary bias (' + overall + ') — Signal = WAIT'
        else:
            align_txt = colored('⚠️ CONFLICT', C['orange'])
            align_note = 'Signal=' + signal + ' vs Exec=' + overall + ' — ใช้ Executive Summary เป็นหลัก'

        md(f"""<div style='background:{plan_bg};border:2px solid {plan_col};border-radius:10px;padding:14px 18px;'>
          <div style='display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;'>
            <div style='color:{plan_col};font-weight:700;font-size:1.2em;'>
              {plan_emoji} {plan_dir} SETUP — {overall}
            </div>
            <div style='font-size:0.78em;'>{align_txt}</div>
          </div>
          <div style='font-size:0.72em;color:{C["gray"]};margin-bottom:8px;'>
            {align_note} | Weighted Bull: {weighted_bull:.1f}% | Confidence: {conf_grade} ({stat_conf:.0f}%)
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

        bc1, bc2, _ = st.columns([1.5, 1, 3])
        with bc1:
            if st.button(f"✅ EXECUTE {plan_dir}", type="primary", use_container_width=True):
                res, msg = execute_trade(plan_dir, plan_entry, plan_sl, plan_tp1[1], plan_lot)
                if res: st.success(f"{msg} #{res.order}"); time.sleep(2); st.rerun()
                else: st.error(msg)
        with bc2:
            if st.button("❌ REJECT", use_container_width=True): st.warning("Rejected")
    else:
        md(f"""<div class='hint-wait' style='padding:14px;'>
          ⏸️ {Y('NEUTRAL / WAIT')} — Executive Summary ไม่มี bias ชัดเจน
          (Bull: {weighted_bull:.1f}% vs Bear: {weighted_bear:.1f}%)<br>
          <span style='font-size:0.8em;color:{C["gray"]};'>ควรรอสัญญาณ ≥55% จาก tools ก่อนเข้าเทรด</span>
        </div>""")
    st.divider()

    positions=get_positions()
    md(f"<div class='section-title'>📌 POSITIONS ({len(positions)})</div>")
    if positions:
        for pos in positions:
            pt="BUY" if pos.type==mt5.POSITION_TYPE_BUY else "SELL"; pfl=pos.profit
            pc1,pc2,pc3=st.columns([2,2,1])
            pc1.write(f"#{pos.ticket} **{pt}** {pos.volume}lot @ ${pos.price_open:.2f}")
            pc2.markdown(f"<span style='color:{C['green'] if pfl>=0 else C['red']}'>P/L: ${pfl:.2f}</span>",unsafe_allow_html=True)
            with pc3:
                if st.button("❌",key=f"cls_{pos.ticket}"):
                    r,m=close_pos(pos.ticket); (st.success(m) if r else st.error(m)); time.sleep(1); st.rerun()
    else: md(f"<div style='color:{C['gray']};'>No open positions</div>")
    with st.expander("🔍 Scoring"): [st.write(r) for r in reasons]
    if auto_refresh: time.sleep(30); st.rerun()


# ═══════════════════════════════════════════════════════
# VOLUME MONITOR v2 UI
# ═══════════════════════════════════════════════════════
elif "Volume" in mode:
    md(f"""<div style='background:linear-gradient(135deg,#0a0e1a,#0d1b2e);border:2px solid {C["cyan"]};border-radius:10px;
         padding:15px 25px;margin-bottom:15px;display:flex;justify-content:space-between;align-items:center;'>
      <div><span style='color:{C["cyan"]};font-size:1.5em;font-weight:700;'>📊 VOLUME MONITOR v2</span><br>
        <span style='color:{C["gold"]};font-size:0.82em;'>Divergence · Delta Momentum · Exhaustion · {VOL_TF} · {UPDATE_INTERVAL}s</span></div>
      <div style='text-align:right;'><span style='color:{C["white"]};font-size:1.2em;font-weight:700;'>{SYMBOL}</span></div></div>""")
    if 'VOL_TF' not in dir(): VOL_TF='M1'
    df=get_tf_data(SYMBOL,VOL_TF,M1_BARS)
    if df is None: st.error(f"❌ Cannot fetch {VOL_TF} data")
    else:
        df=calc_volume_all(df,mfi_period=14,obv_period=OBV_TREND_PERIOD,spike_mult=VOLUME_SPIKE_MULT)
        analysis=analyze_volume_v2(df); save_volume_log(analysis)
        last=df.iloc[-1]; curr_price=last['close']; signal=analysis['signal']
        sig_class='vol-buy-signal' if signal=='BUY' else 'vol-sell-signal' if signal=='SELL' else 'vol-neutral-signal'
        sig_emoji='🟢' if signal=='BUY' else '🔴' if signal=='SELL' else '⚪'
        sig_color=C['buy'] if signal=='BUY' else C['sell'] if signal=='SELL' else C['neutral']
        stars='⭐'*analysis['stars']+'☆'*(5-analysis['stars'])
        md(f"""<div class='{sig_class}'>
          <div style='font-size:2.5em;'>{sig_emoji}</div>
          <div style='color:{sig_color};font-size:2.2em;font-weight:700;'>{signal}</div>
          <div style='font-size:1.1em;margin:5px 0;'>{stars}</div>
          <div style='color:{C["white"]};font-size:1em;'>แรงซื้อ: {analysis['buy_pct']:.1f}% | แรงขาย: {analysis['sell_pct']:.1f}%</div>
          <div style='color:{C["gray"]};font-size:0.75em;'>Score: {analysis['buy_score']}/{analysis['max_score']} vs {analysis['sell_score']}/{analysis['max_score']}</div>
        </div>""")
        if analysis['exhaustion_note']:
            md(f"<div style='background:rgba(255,215,0,0.15);border:2px solid {C['gold']};border-radius:8px;padding:12px;margin:10px 0;text-align:center;'><span style='color:{C['gold']};font-size:1.1em;font-weight:700;'>{analysis['exhaustion_note']}</span></div>")

        st.write("")
        c1,c2,c3,c4,c5=st.columns(5)
        c1.metric("💰 Price",f"${curr_price:,.2f}",delta=f"{curr_price-df.iloc[-2]['close']:+.2f}")
        c2.metric("📊 Vol Ratio",f"{analysis['volume_ratio']:.2f}x")
        c3.metric("💵 MFI",f"{analysis['mfi']:.1f}")
        c4.metric("🌊 CMF",f"{analysis['cmf']:.3f}")
        c5.metric("⚡ Streak",f"{analysis['streak']}")
        st.divider()

        md(f"<div class='section-title'>🎯 SIGNAL DETAILS (9 indicators)</div>")
        cs1,cs2=st.columns(2)
        with cs1:
            md(f"<div class='indicator-box'><div style='color:{C['buy']};font-weight:700;margin-bottom:8px;'>🟢 Buy Signals ({analysis['buy_score']}/{analysis['max_score']})</div>")
            for sig in analysis['signals']:
                if '✅' in sig: st.write(sig)
            md("</div>")
        with cs2:
            md(f"<div class='indicator-box'><div style='color:{C['sell']};font-weight:700;margin-bottom:8px;'>🔴 Sell Signals ({analysis['sell_score']}/{analysis['max_score']})</div>")
            for sig in analysis['signals']:
                if '⚠️' in sig: st.write(sig)
            md("</div>")
        st.divider()

        md(f"<div class='section-title'>📊 VOLUME BREAKDOWN</div>")
        cv1,cv2=st.columns(2)
        with cv1:
            l10=df.tail(10); tb=l10['bull_vol'].sum(); tbe=l10['bear_vol'].sum()
            tn=l10['neut_vol'].sum(); tv=max(tb+tbe+tn,1)
            md(f"""<div class='indicator-box'>
              <div style='color:{C["cyan"]};font-weight:700;margin-bottom:8px;'>Last 10 Bars ({VOL_TF})</div>
              <div style='color:{C["buy"]};'>🟢 Bullish: {tb:,.0f} ({tb/tv*100:.1f}%)</div>
              <div style='color:{C["sell"]};'>🔴 Bearish: {tbe:,.0f} ({tbe/tv*100:.1f}%)</div>
              <div style='color:{C["white"]};margin-top:5px;'>Delta: {tb-tbe:+,.0f}</div></div>""")
        with cv2:
            dm=analysis['delta_momentum']
            vpd=analysis['vp_divergence']
            vpd_txt='Bullish Divergence' if vpd==1 else 'Bearish Divergence' if vpd==-1 else 'None'
            vpd_col=C['green'] if vpd==1 else C['red'] if vpd==-1 else C['gray']
            md(f"""<div class='indicator-box'>
              <div style='color:{C["cyan"]};font-weight:700;margin-bottom:8px;'>v2 Advanced Signals</div>
              <div>Delta Momentum: <span style='color:{C["green"] if dm>0 else C["red"] if dm<0 else C["gray"]};'>{dm:+.0f}</span></div>
              <div>V-P Divergence: <span style='color:{vpd_col};'>{vpd_txt}</span></div>
              <div>Streak: <span style='color:{C["green"] if analysis["streak"]>0 else C["red"] if analysis["streak"]<0 else C["gray"]};'>{analysis["streak"]}</span> bars</div>
              <div>Exhaustion: <span style='color:{C["gold"] if analysis["exhaustion"]!=0 else C["gray"]};'>{"Yes" if analysis["exhaustion"]!=0 else "No"}</span></div></div>""")
        st.divider()

        md(f"<div class='section-title'>🔭 MTF VOLUME</div>")
        mtf_tfs=['M1','M5','M15','M30','H1','H4','D1']; mtf_cols=st.columns(len(mtf_tfs))
        for ci,tn in enumerate(mtf_tfs):
            dtf=get_tf_data(SYMBOL,tn,50)
            if dtf is not None and len(dtf)>=20:
                dtf=calc_volume_all(dtf,spike_mult=VOLUME_SPIKE_MULT); a=analyze_volume_v2(dtf)
                sc=C['buy'] if a['signal']=='BUY' else C['sell'] if a['signal']=='SELL' else C['neutral']
                se='🟢' if a['signal']=='BUY' else '🔴' if a['signal']=='SELL' else '⚪'
                ab="3px" if tn==VOL_TF else "1px"
                st_txt='⭐'*min(a['stars'],3)
                mtf_cols[ci].markdown(f"""<div style='background:rgba(0,0,0,0.3);border:{ab} solid {sc};border-radius:8px;padding:8px 4px;text-align:center;'>
  <div style='color:{C["ice"]};font-size:0.75em;font-weight:700;'>{tn}</div><div style='font-size:1.2em;'>{se}</div>
  <div style='color:{sc};font-size:0.8em;font-weight:700;'>{a['signal']}</div>
  <div style='font-size:0.6em;'>{st_txt}</div></div>""",unsafe_allow_html=True)
            else:
                mtf_cols[ci].markdown(f"<div style='background:rgba(0,0,0,0.2);border:1px solid {C['gray']};border-radius:8px;padding:8px 4px;text-align:center;'><div style='color:{C['ice']};font-size:0.75em;'>{tn}</div><div style='color:{C['gray']};'>N/A</div></div>",unsafe_allow_html=True)
        st.divider()
        md(f"<div class='section-title'>📈 VOLUME CHART (Last 30 · {VOL_TF})</div>")
        chart_data=df.tail(30)[['time','bull_vol','bear_vol','neut_vol']].copy().set_index('time')
        st.bar_chart(chart_data)

    if auto_refresh: time.sleep(UPDATE_INTERVAL); st.rerun()


# ═══════════════════════════════════════════════════════
# HARMONIC SCANNER v2 UI — with Plotly Charts
# ═══════════════════════════════════════════════════════
elif "Harmonic" in mode:
    md(f"""<div style='background:linear-gradient(135deg,#0a0e1a,#1a0d2e);border:2px solid {C["purple"]};border-radius:10px;padding:15px 25px;margin-bottom:15px;'>
      <span style='color:{C["purple"]};font-size:1.5em;font-weight:700;'>🔺 HARMONIC SCANNER v2</span>
      <span class='fix-tag'>M15+</span>
      <span class='fix-tag'>PLOTLY CHART</span>
      <span class='fix-tag'>10 Patterns</span><br>
      <span style='color:{C["gold"]};font-size:0.82em;'>
        Gartley · Bat · Alt Bat · Butterfly · Crab · Deep Crab · Shark · Cypher · ABCD · Three Drives
      </span></div>""")

    TF_HARM = {'M15':mt5.TIMEFRAME_M15,'M30':mt5.TIMEFRAME_M30,'H1':mt5.TIMEFRAME_H1,
               'H2':mt5.TIMEFRAME_H2,'H4':mt5.TIMEFRAME_H4,'D1':mt5.TIMEFRAME_D1,'W1':mt5.TIMEFRAME_W1}
    TF_ORDER = ['M15','M30','H1','H2','H4','D1','W1']

    scan_tfs = TF_ORDER[TF_ORDER.index(h_tf):] if h_multi_tf else [h_tf]

    all_patterns = []
    scan_status = {}
    tf_dataframes = {}  # เก็บ df ต่อ TF สำหรับวาด chart

    with st.spinner(f"🔍 Scanning {len(scan_tfs)} timeframes..."):
        for tf_name in scan_tfs:
            df_h = get_ohlcv(SYMBOL, TF_HARM[tf_name], h_bars)
            if df_h is None or len(df_h) < 50:
                scan_status[tf_name] = 'N/A'
                continue
            tf_dataframes[tf_name] = df_h
            pats = detect_harmonics_v2(df_h, tf_name=tf_name, tol=h_tol, min_quality=h_min_q)
            scan_status[tf_name] = len(pats)
            all_patterns.extend(pats)

    # Dedup across TFs
    unique_patterns = []
    seen_prices = set()
    for p in sorted(all_patterns, key=lambda x: -x['quality']):
        price_key = p['name'] + '_' + p['direction'] + '_' + str(round(p['D'], 0))
        if price_key not in seen_prices:
            unique_patterns.append(p)
            seen_prices.add(price_key)

    curr_price = round(mt5.symbol_info_tick(SYMBOL).bid, 2) if mt5.symbol_info_tick(SYMBOL) else 0

    # Header metrics
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("💰 Price", format(curr_price, ',.2f'))
    c2.metric("🔍 TFs Scanned", len(scan_tfs))
    c3.metric("📊 Patterns", len(unique_patterns))
    c4.metric("🎯 Min Quality", str(h_min_q) + '%')

    tf_parts = []
    for k, v in scan_status.items():
        clr = C['green'] if v and v != 'N/A' and v > 0 else C['gray']
        tf_parts.append(colored(k, clr) + ':' + str(v))
    md(f"<div style='font-size:0.75em;padding:4px 0;'>{Ice('Scan:')} {' | '.join(tf_parts)}</div>")
    st.divider()

    if not unique_patterns:
        md(f"""<div class='hint-wait' style='text-align:center;padding:30px;'>
          <div style='font-size:2em;'>🔍</div>
          <div style='color:{C["yellow"]};font-size:1.05em;margin-top:10px;'>ไม่พบ Harmonic Pattern (Quality ≥ {h_min_q}%)</div>
          <div style='color:{C["gray"]};font-size:0.82em;margin-top:6px;'>
            ลอง: เพิ่ม Bars / ลด Min Quality / เพิ่ม Tolerance / เปิด Multi-TF
          </div></div>""")
    else:
        # ── PRZ ALERT (ราคาใกล้) ──
        near_prz = [p for p in unique_patterns if abs(curr_price - p['prz_est']) < 80 and p['complete']]
        if near_prz:
            md(f"<div class='section-title'>⚡ PRZ ALERT — ราคาใกล้ Reversal Zone</div>")
            for p in near_prz:
                dist = curr_price - p['prz_est']
                ib = p['direction'] == 'BULLISH'
                action = "รอ BUY ที่ PRZ" if ib else "รอ SELL ที่ PRZ"
                col = C['green'] if ib else C['red']
                prz_txt = format(p['prz_low'], '.1f') + '–' + format(p['prz_high'], '.1f')
                md(f"""<div style='background:rgba(255,215,0,0.1);border:2px solid {C["gold"]};
                     border-radius:8px;padding:12px;margin-bottom:8px;'>
                  <span style='color:{C["gold"]};font-size:1em;font-weight:700;'>
                    ⭐ {p['name']} {p['direction']} ({p['tf']}) — Quality: {p['quality']:.0f}%
                  </span><br>
                  <span style='font-size:0.82em;'>
                    Price: {colored('$'+format(curr_price,'.2f'),C['gold'])}
                    | PRZ: {colored(prz_txt, col)}
                    | ห่าง: {colored(format(dist,'+.1f'), col)}
                    | {colored(action, col)}
                  </span></div>""")
            st.divider()

        md(f"<div style='color:{C['purple']};font-weight:700;font-size:1.05em;margin-bottom:12px;'>"
           f"พบ {len(unique_patterns)} Pattern (Quality ≥ {h_min_q}%)</div>")

        # ── PATTERN CARDS + CHARTS ──
        for idx_p, p in enumerate(unique_patterns):
            ib = p['direction'] == 'BULLISH'
            pc = C['green'] if ib else C['red']
            pe = '🟢' if ib else '🔴'
            pcss = 'hint-buy' if ib else 'hint-sell'

            q = p['quality']
            qcol = C['green'] if q >= 70 else C['yellow'] if q >= 50 else C['orange']
            q_stars = '★' * min(5, int(q / 20)) + '☆' * max(0, 5 - min(5, int(q / 20)))

            status_txt = '⭐ ACTIVE' if p['complete'] else 'Historical'
            status_col = C['gold'] if p['complete'] else C['gray']
            vol_tag = ' · VOL✓' if p['vol_confirm'] else ''

            # Ratio scores as colored tags
            ratio_tags = ''
            for rn, rs in [('XAB', p['s_xab']), ('ABC', p['s_abc']), ('BCD', p['s_bcd']), ('XAD', p['s_xad'])]:
                if rs > 0:
                    rc = C['green'] if rs >= 75 else C['yellow'] if rs >= 50 else C['orange']
                    ratio_tags += (
                        f"<span style='display:inline-block;background:rgba(255,255,255,0.06);"
                        f"border:1px solid {rc};border-radius:3px;padding:1px 5px;margin:1px 2px;"
                        f"font-size:0.7em;color:{rc};'>{rn} {rs:.0f}%</span>"
                    )

            pd_dist = round(curr_price - p['prz_est'], 2)
            prz_note = ''
            if abs(pd_dist) < 50:
                prz_note = (f"<span style='color:{C['gold']};font-weight:700;'>"
                            f"← ราคาใกล้ PRZ ({pd_dist:+.1f})</span>")

            # ── CARD HEADER ──
            md(f"""<div class='{pcss}' style='margin-bottom:4px;border-radius:10px 10px 0 0;padding:14px 18px;'>
              <div style='display:flex;justify-content:space-between;align-items:center;'>
                <div>
                  <span style='color:{pc};font-size:1.15em;font-weight:700;'>
                    {pe} {p['name']} — {p['direction']}
                  </span>
                  <span style='color:{C["cyan"]};font-size:0.82em;margin-left:6px;'>[{p['tf']}]</span>
                  <span style='color:{status_col};font-size:0.8em;margin-left:8px;'>{status_txt}{vol_tag}</span>
                </div>
                <div style='text-align:right;'>
                  <span style='color:{qcol};font-size:1.3em;font-weight:700;'>{q:.0f}%</span>
                  <span style='color:{qcol};font-size:0.85em;margin-left:4px;'>{q_stars}</span>
                </div>
              </div>
              <div style='margin-top:6px;'>{ratio_tags}</div>
              <div style='margin-top:6px;font-size:0.78em;line-height:1.7;'>
                {Ice('XABCD:')}
                X={Go(format(p['X'],'.2f'))}
                A={Go(format(p['A'],'.2f'))}
                B={Go(format(p['B'],'.2f'))}
                C={Go(format(p['C'],'.2f'))}
                D={colored(format(p['D'],'.2f'), pc)}
                &nbsp;|&nbsp;
                {Ice('PRZ:')} {G(format(p['prz_low'],'.2f'))}–{G(format(p['prz_high'],'.2f'))}
                {prz_note}
              </div>
            </div>""")

            # ── PLOTLY CHART ──
            tf_df = tf_dataframes.get(p['tf'])
            if tf_df is not None:
                fig = draw_harmonic_chart(tf_df, p, curr_price)
                if fig:
                    st.plotly_chart(fig, use_container_width=True,
                                   config={'displayModeBar': False},
                                   key=f"harm_chart_{idx_p}")
            else:
                md(f"<div style='background:#080c16;border:1px solid {C['gray']};border-radius:0 0 10px 10px;"
                   f"padding:20px;text-align:center;color:{C['gray']};font-size:0.82em;'>"
                   f"Chart not available for {p['tf']}</div>")

            # Spacing between patterns
            st.write("")

        st.divider()

        # ── SUMMARY TABLE ──
        md(f"<div class='section-title'>📋 PATTERN SUMMARY</div>")
        bull_p = [p for p in unique_patterns if p['direction'] == 'BULLISH']
        bear_p = [p for p in unique_patterns if p['direction'] == 'BEARISH']
        sc1, sc2 = st.columns(2)
        with sc1:
            md(f"<div style='color:{C['green']};font-weight:700;margin-bottom:6px;'>🟢 BULLISH ({len(bull_p)})</div>")
            for p in bull_p:
                tag = '⭐ ' if p['complete'] else ''
                md(f"<div style='font-size:0.78em;padding:2px 0;'>{tag}{G(p['name'])} [{p['tf']}] "
                   f"Q:{p['quality']:.0f}% PRZ:{p['prz_low']:.0f}–{p['prz_high']:.0f}</div>")
        with sc2:
            md(f"<div style='color:{C['red']};font-weight:700;margin-bottom:6px;'>🔴 BEARISH ({len(bear_p)})</div>")
            for p in bear_p:
                tag = '⭐ ' if p['complete'] else ''
                md(f"<div style='font-size:0.78em;padding:2px 0;'>{tag}{R(p['name'])} [{p['tf']}] "
                   f"Q:{p['quality']:.0f}% PRZ:{p['prz_low']:.0f}–{p['prz_high']:.0f}</div>")

        # Confluence check
        if h_multi_tf and len(unique_patterns) > 1:
            tf_counts = {}
            for p in unique_patterns:
                d = p['direction']
                tf_counts[d] = tf_counts.get(d, 0) + 1
            if any(v >= 2 for v in tf_counts.values()):
                dominant = max(tf_counts, key=tf_counts.get)
                dom_col = C['green'] if dominant == 'BULLISH' else C['red']
                md(f"""<div style='background:rgba(204,136,255,0.1);border:2px solid {C["purple"]};
                     border-radius:8px;padding:12px;margin-top:10px;text-align:center;'>
                  <span style='color:{C["purple"]};font-weight:700;font-size:1.05em;'>🔗 MTF CONFLUENCE</span><br>
                  <span style='color:{dom_col};font-size:1.15em;font-weight:700;'>
                    {dominant} patterns ปรากฏใน {tf_counts[dominant]} TFs
                  </span><br>
                  <span style='color:{C["gray"]};font-size:0.82em;'>Multi-TF confirmation เพิ่มความน่าเชื่อถือ</span>
                </div>""")

    st.divider()
    md(f"<span style='color:{C['gray']};font-size:0.72em;'>🔺 Harmonic v2: 10 patterns · Plotly charts · "
       f"Adaptive swing · Quality scoring · Volume confirm · MTF confluence · tol={h_tol}</span>")
    if h_auto: time.sleep(60); st.rerun()


# ═══════════════════════════════════════════════════════
# SMC SCALPER v2 UI — Sequential Chain
# ═══════════════════════════════════════════════════════
elif "SMC" in mode:
    md(f"""<div style='background:linear-gradient(135deg,#1a0a0a,#2d1a00);border:2px solid {C["gold"]};border-radius:10px;padding:15px 25px;margin-bottom:15px;'>
      <span style='color:{C["gold"]};font-size:1.5em;font-weight:700;'>🎯 SMC SCALPER v2</span>
      <span class='fix-tag'>Strategy 1</span>
      <span class='fix-tag'>Sequential Chain</span><br>
      <span style='color:{C["cyan"]};font-size:0.78em;'>
        HTF Sweep → BOS → Order Block → Price at OB → LTF MSS → IFVG → ENTRY
      </span></div>""")

    if 'smc_bars' not in dir(): smc_bars = 300

    TF_PAIRS = [
        ('M15 + M1', mt5.TIMEFRAME_M15, mt5.TIMEFRAME_M1, 'M15', 'M1'),
        ('M30 + M5', mt5.TIMEFRAME_M30, mt5.TIMEFRAME_M5, 'M30', 'M5'),
    ]

    tick = mt5.symbol_info_tick(SYMBOL)
    curr_price = round(tick.bid, 2) if tick else 0
    c1, c2 = st.columns(2)
    c1.metric("💰 Price", format(curr_price, ',.2f'))
    c2.metric("📡 Pairs", "M15+M1 | M30+M5")

    max_alert_level = 0
    max_refresh_sec = 30

    for pair_label, htf_code, ltf_code, htf_name, ltf_name in TF_PAIRS:
        st.divider()
        md(f"<div style='color:{C['gold']};font-weight:700;font-size:1.05em;margin-bottom:8px;'>"
           f"⏱ {htf_name} + {ltf_name}</div>")

        with st.spinner(f"🔍 Scanning {pair_label}..."):
            result = smc_chain_scan(SYMBOL, htf_code, ltf_code, htf_name, ltf_name, smc_bars)

        if result.get('error'):
            md(f"<div style='color:{C['red']};'>❌ Cannot fetch data for {pair_label}</div>")
            continue

        v = result['verdict']
        completed = result['completed']
        chain_dir = result['chain_dir']
        al = result['alert_level']
        if al > max_alert_level:
            max_alert_level = al
            max_refresh_sec = result['refresh_sec']

        # Verdict color
        if al >= 3: v_col = C['green'] if 'BUY' in v else C['red']; v_bg = 'rgba(0,255,136,0.15)' if 'BUY' in v else 'rgba(255,68,68,0.15)'
        elif al >= 2: v_col = C['green'] if chain_dir == 'BULL' else C['red']; v_bg = 'rgba(0,255,136,0.1)' if chain_dir == 'BULL' else 'rgba(255,68,68,0.1)'
        elif al >= 1: v_col = C['gold']; v_bg = 'rgba(255,215,0,0.1)'
        elif completed >= 3: v_col = C['cyan']; v_bg = 'rgba(0,200,255,0.06)'
        else: v_col = C['gray']; v_bg = 'rgba(255,255,255,0.03)'

        # Direction arrow
        dir_txt = ''
        if chain_dir == 'BULL': dir_txt = ' ▲ LONG'
        elif chain_dir == 'BEAR': dir_txt = ' ▼ SHORT'

        md(f"""<div style='background:{v_bg};border:2px solid {v_col};border-radius:12px;
             padding:14px 20px;margin-bottom:10px;text-align:center;'>
          <div style='color:{v_col};font-size:1.5em;font-weight:700;'>{v}{dir_txt}</div>
          <div style='color:{C["gray"]};font-size:0.82em;margin-top:4px;'>
            Chain: {colored(str(completed), v_col)}/7 steps completed
          </div>
          <div style='margin:8px auto;max-width:400px;'>
            <div style='display:flex;justify-content:space-between;font-size:0.62em;color:{C["gray"]};margin-bottom:3px;'>
              <span>1 Sweep</span><span>2 BOS</span><span>3 OB</span><span>4 @OB</span>
              <span>5 MSS</span><span>6 IFVG</span><span>7 Entry</span>
            </div>
            <div style='display:flex;height:14px;border-radius:7px;overflow:hidden;background:rgba(255,255,255,0.06);gap:2px;'>""")

        # 7 step indicator dots
        step_keys = ['1_sweep', '2_bos', '3_ob', '4_at_ob', '5_mss', '6_ifvg', '7_entry']
        step_html = ""
        for sk in step_keys:
            s = result['steps'].get(sk)
            if s is not None:
                if sk == '4_at_ob' and not s.get('in_zone', False):
                    step_html += f"<div style='flex:1;background:{C['yellow']};border-radius:4px;'></div>"
                else:
                    step_html += f"<div style='flex:1;background:{v_col};border-radius:4px;'></div>"
            else:
                step_html += f"<div style='flex:1;background:rgba(255,255,255,0.08);border-radius:4px;'></div>"
        md(step_html + "</div></div></div>")

        # Step details — chain display
        step_config = [
            ('1_sweep', '💧 1. Liquidity Sweep', 'HTF: ราคา sweep swing H/L แล้ว reject'),
            ('2_bos',   '📐 2. Break of Structure', 'HTF: BOS หลังจาก sweep'),
            ('3_ob',    '🧱 3. Order Block', 'HTF: Origin candle ก่อน BOS move'),
            ('4_at_ob', '📍 4. Price at OB Zone', 'ราคากลับมาที่ Order Block'),
            ('5_mss',   '🔀 5. LTF MSS', 'LTF: Market Structure Shift ใน OB'),
            ('6_ifvg',  '🔲 6. IFVG Confirmation', 'LTF: Inverse Fair Value Gap (S/R ใหม่)'),
            ('7_entry', '🎯 7. Entry Signal', 'Entry + SL + TP พร้อม'),
        ]

        for sk, label, desc in step_config:
            s = result['steps'].get(sk)
            if s is not None:
                is_special = (sk == '4_at_ob' and not s.get('in_zone', False))
                if is_special:
                    dot = '🟡'; dot_col = C['yellow']; bg = 'rgba(255,215,0,0.06)'
                    status = 'APPROACHING'
                elif sk == '7_entry':
                    dot = '🎯'; dot_col = C['gold']; bg = 'rgba(255,215,0,0.12)'
                    status = '✅ READY'
                else:
                    dot = '✅'; dot_col = C['green']; bg = 'rgba(0,255,136,0.06)'
                    status = '✅ CONFIRMED'
                detail = s.get('detail', '')
                md(f"""<div style='font-size:0.78em;padding:6px 12px;margin:2px 0;
                     background:{bg};border-left:3px solid {dot_col};border-radius:0 6px 6px 0;'>
                  <div style='display:flex;justify-content:space-between;align-items:center;'>
                    <span>{dot} {label} <span style='color:{C["gray"]};font-size:0.82em;'>— {desc}</span></span>
                    <span style='color:{dot_col};font-weight:700;font-size:0.82em;'>{status}</span>
                  </div>
                  <div style='color:{C["cyan"]};font-size:0.85em;margin-top:2px;'>{detail}</div>
                </div>""")
            else:
                md(f"""<div style='font-size:0.78em;padding:6px 12px;margin:2px 0;
                     background:rgba(255,255,255,0.02);border-left:3px solid {C['gray']};border-radius:0 6px 6px 0;'>
                  <span style='color:{C["gray"]};'>⬜ {label} — {desc}</span>
                  <span style='color:{C["gray"]};float:right;font-size:0.82em;'>WAITING</span>
                </div>""")

        # Entry box if step 7 is ready
        entry_data = result['steps'].get('7_entry')
        if entry_data:
            e_col = C['green'] if entry_data['dir'] == 'BULL' else C['red']
            e_side = 'BUY' if entry_data['dir'] == 'BULL' else 'SELL'
            md(f"""<div style='background:rgba(255,215,0,0.08);border:2px solid {C["gold"]};
                 border-radius:10px;padding:12px 16px;margin-top:8px;text-align:center;'>
              <div style='color:{e_col};font-size:1.3em;font-weight:700;'>
                {'🟢' if e_side == 'BUY' else '🔴'} {e_side} SIGNAL
              </div>
              <div style='font-size:0.88em;margin-top:6px;'>
                Entry: {colored(format(entry_data['entry'],'.2f'), e_col)} &nbsp;|&nbsp;
                SL: {colored(format(entry_data['sl'],'.2f'), C['red'])} &nbsp;|&nbsp;
                TP: {colored(format(entry_data['tp'],'.2f'), C['green'])} &nbsp;|&nbsp;
                R:R = {colored(format(entry_data['rr'],'.1f'), C['gold'])}
              </div>
            </div>""")

    # Auto-refresh based on max alert level
    st.divider()
    if max_alert_level >= 3:
        md(f"<span style='color:{C['green']};font-size:0.82em;font-weight:700;'>"
           f"🎯 ENTRY READY — Refresh ทุก {max_refresh_sec}s</span>")
    elif max_alert_level >= 2:
        md(f"<span style='color:{C['gold']};font-size:0.82em;font-weight:700;'>"
           f"⚡ CONFIRMATION — Refresh ทุก {max_refresh_sec}s</span>")
    elif max_alert_level >= 1:
        md(f"<span style='color:{C['cyan']};font-size:0.78em;'>"
           f"🔥 Price at OB — Monitoring LTF — Refresh ทุก {max_refresh_sec}s</span>")
    else:
        md(f"<span style='color:{C['gray']};font-size:0.72em;'>"
           f"🎯 SMC v2: Sweep→BOS→OB→MSS→IFVG→Entry</span>")
        max_refresh_sec = 15

    if smc_auto and max_refresh_sec > 0:
        time.sleep(max_refresh_sec)
        st.rerun()

    if 'smc_bars' not in dir(): smc_bars = 200

    # Scan both TF pairs
    TF_PAIRS = [
        ('M15 + M1', mt5.TIMEFRAME_M15, mt5.TIMEFRAME_M1, 'M15', 'M1'),
        ('M30 + M5', mt5.TIMEFRAME_M30, mt5.TIMEFRAME_M5, 'M30', 'M5'),
    ]

    tick = mt5.symbol_info_tick(SYMBOL)
    curr_price = round(tick.bid, 2) if tick else 0

    c1, c2, c3 = st.columns(3)
    c1.metric("💰 Price", format(curr_price, ',.2f'))
    c2.metric("📡 Pairs", "2 (M15+M1 | M30+M5)")
    c3.metric("🔍 Signals", "7 per pair")

    for pair_label, htf_code, ltf_code, htf_name, ltf_name in TF_PAIRS:
        st.divider()
        md(f"<div style='color:{C['gold']};font-weight:700;font-size:1.05em;margin-bottom:8px;'>"
           f"⏱ HTF: {htf_name} + LTF: {ltf_name}</div>")

        with st.spinner(f"🔍 Scanning {pair_label}..."):
            result = smc_run_full_scan(SYMBOL, htf_code, ltf_code, htf_name, ltf_name, smc_bars)

        if result.get('error'):
            md(f"<div style='color:{C['red']};'>❌ Cannot fetch data for {pair_label}</div>")
            continue

        # Verdict + Progressive Alert
        v = result['verdict']
        bull_n = result['bull']
        bear_n = result['bear']
        a_level = result.get('alert_level', 0)
        a_interval = result.get('alert_interval', 0)
        missing = result.get('missing', [])
        wrong_side = result.get('wrong_side', [])

        if a_level == 3:  # PERFECT 7/7
            v_col = C['green'] if 'BUY' in v else C['red']
            v_bg = 'rgba(0,255,136,0.18)' if 'BUY' in v else 'rgba(255,68,68,0.18)'
            action_txt = '🔔🔔🔔 เข้าเทรดได้เลย! ครบ 7/7 — Alert ทุก 10 วินาที'
            pulse = 'border:3px solid ' + v_col + ';'
        elif a_level == 2:  # STRONG 6/7
            v_col = C['green'] if 'BUY' in v else C['red']
            v_bg = 'rgba(0,255,136,0.12)' if 'BUY' in v else 'rgba(255,68,68,0.12)'
            action_txt = '🔔🔔 Confidence สูง 6/7 — เตรียมเข้า! Alert ทุก 30 วินาที'
            pulse = 'border:2px solid ' + v_col + ';'
        elif a_level == 1:  # READY 5/7
            v_col = C['yellow']
            v_bg = 'rgba(255,215,0,0.08)'
            action_txt = '🔔 เตรียมตัว! 5/7 ใกล้ครบ — Alert ทุก 2 นาที'
            pulse = 'border:2px dashed ' + C['yellow'] + ';'
        else:  # WAIT
            v_col = C['gray']
            v_bg = 'rgba(255,255,255,0.03)'
            action_txt = '⏸️ ยังไม่ครบ confirmation — รอสัญญาณเพิ่ม'
            pulse = 'border:1px solid ' + C['gray'] + ';'

        max_dir = max(bull_n, bear_n)
        pbar_pct = int(max_dir / 7 * 100)

        md(f"""<div style='background:{v_bg};{pulse}border-radius:12px;
             padding:16px 20px;margin-bottom:10px;text-align:center;'>
          <div style='color:{v_col};font-size:1.7em;font-weight:700;'>{v}</div>
          <div style='color:{C["gray"]};font-size:0.82em;margin-top:4px;'>
            {colored(str(bull_n), C['green'])} Bullish ·
            {colored(str(bear_n), C['red'])} Bearish ·
            {result['active']}/7 Active
          </div>
          <div style='margin:10px auto;max-width:350px;'>
            <div style='display:flex;justify-content:space-between;font-size:0.68em;color:{C["gray"]};margin-bottom:3px;'>
              <span>0</span><span>WAIT</span><span>5 READY</span><span>6 STRONG</span><span>7 PERFECT</span>
            </div>
            <div style='display:flex;height:12px;border-radius:6px;overflow:hidden;
                 background:rgba(255,255,255,0.06);'>
              <div style='width:{pbar_pct}%;background:linear-gradient(90deg,{C["yellow"]},{v_col});
                   border-radius:6px;transition:width 0.3s;'></div>
            </div>
          </div>
          <div style='color:{v_col};font-size:0.82em;font-weight:700;margin-top:6px;'>{action_txt}</div>
        </div>""")

        # ★ Missing Signals Box — บอกว่ารออะไรอยู่
        if missing or wrong_side:
            miss_parts = []
            if missing:
                miss_parts.append(
                    Ice('ยังไม่ปรากฏ:') + ' ' +
                    ', '.join([colored(m, C['yellow']) for m in missing])
                )
            if wrong_side:
                miss_parts.append(
                    Ice('ฝั่งตรงข้าม:') + ' ' +
                    ', '.join([colored(m, C['orange']) for m in wrong_side])
                )
            md(f"""<div style='font-size:0.76em;padding:8px 14px;margin-bottom:8px;
                 background:rgba(255,215,0,0.04);border:1px dashed {C["yellow"]};border-radius:8px;'>
              <span style='color:{C["gold"]};font-weight:700;'>📋 รอ Confirm ({7 - max_dir} ข้อ):</span><br>
              {'<br>'.join(miss_parts)}
            </div>""")

        # Checklist — 7 signals
        signal_config = [
            ('liquidity_sweep', '💧 Liquidity Sweep', 'ราคา sweep swing H/L แล้ว reject กลับ'),
            ('htf_delivery',    '📦 HTF Delivery',    'HTF อยู่ใน delivery phase (trend ชัด)'),
            ('ifvg',            '🔲 IFVG',            'Inverse Fair Value Gap (filled → S/R)'),
            ('mss',             '🔀 MSS',             'Market Structure Shift (break swing)'),
            ('v_recovery',      '✌️ V-Recovery',       'V-shaped reversal pattern'),
            ('cisd',            '⚡ CISD',             'Change in State of Delivery'),
            ('htf_ob',          '🧱 HTF Order Block',  'Last opposing candle before impulse'),
        ]

        for sig_key, sig_label, sig_desc in signal_config:
            sig = result['signals'].get(sig_key)
            if sig:
                direction = sig.get('signal', 'NEUTRAL')
                if direction == 'BULLISH':
                    dot_col = C['green']; dot = '☑️'; bg = 'rgba(0,255,136,0.06)'
                elif direction == 'BEARISH':
                    dot_col = C['red']; dot = '☑️'; bg = 'rgba(255,68,68,0.06)'
                else:
                    dot_col = C['yellow']; dot = '⚪'; bg = 'rgba(255,255,0,0.04)'
                detail = sig.get('detail', '')
                md(f"""<div style='font-size:0.78em;padding:6px 12px;margin:3px 0;
                     background:{bg};border-left:3px solid {dot_col};border-radius:0 6px 6px 0;'>
                  <div style='display:flex;justify-content:space-between;align-items:center;'>
                    <span>{dot} {sig_label} <span style='color:{C["gray"]};font-size:0.85em;'>— {sig_desc}</span></span>
                    <span style='color:{dot_col};font-weight:700;'>{direction}</span>
                  </div>
                  <div style='color:{C["cyan"]};font-size:0.88em;margin-top:2px;'>{detail}</div>
                </div>""")
            else:
                md(f"""<div style='font-size:0.78em;padding:6px 12px;margin:3px 0;
                     background:rgba(255,255,255,0.02);border-left:3px solid {C['gray']};border-radius:0 6px 6px 0;'>
                  <span style='color:{C["gray"]};'>☐ {sig_label} — {sig_desc}</span>
                  <span style='color:{C["gray"]};float:right;'>NOT DETECTED</span>
                </div>""")

    # ★ Progressive Auto-Refresh — ถี่ขึ้นตาม alert level
    st.divider()
    # หา max alert level จากทั้ง 2 pairs
    all_results = []
    for pair_label, htf_code, ltf_code, htf_name, ltf_name in TF_PAIRS:
        r = smc_run_full_scan(SYMBOL, htf_code, ltf_code, htf_name, ltf_name, smc_bars)
        if not r.get('error'):
            all_results.append(r)
    max_alert = max([r.get('alert_level', 0) for r in all_results]) if all_results else 0

    if max_alert == 3:
        refresh_sec = 10
        md(f"<span style='color:{C['green']};font-size:0.78em;font-weight:700;'>"
           f"🔔🔔🔔 PERFECT SETUP DETECTED — Auto-refresh ทุก {refresh_sec} วินาที</span>")
    elif max_alert == 2:
        refresh_sec = 30
        md(f"<span style='color:{C['green']};font-size:0.78em;font-weight:700;'>"
           f"🔔🔔 STRONG SETUP — Auto-refresh ทุก {refresh_sec} วินาที</span>")
    elif max_alert == 1:
        refresh_sec = 60
        md(f"<span style='color:{C['yellow']};font-size:0.78em;'>"
           f"🔔 READY — เตรียมตัว! Auto-refresh ทุก {refresh_sec} วินาที</span>")
    else:
        refresh_sec = 15 if smc_auto else 0
        md(f"<span style='color:{C['gray']};font-size:0.72em;'>🎯 SMC Scalper: 7 signals · 2 TF pairs · Progressive Alert</span>")

    if smc_auto and refresh_sec > 0:
        time.sleep(refresh_sec)
        st.rerun()
