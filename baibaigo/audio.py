"""聲音前處理與輸出處理（本專題自己實作的部分）。

輸入：重取樣 → 語音偵測（能量＋過零率）→ 頻譜相減降噪 → 音量正規化＋限幅
輸出：聽力補償 EQ（高頻提升）→ 響度正規化＋限幅
"""
import io
import wave
from math import gcd

import numpy as np
from scipy.signal import istft, lfilter, resample_poly, stft

SR = 16000
FRAME = 400   # 25 ms
HOP = 160     # 10 ms


# ---------- WAV 讀寫 ----------

def read_wav_bytes(data):
    """任意取樣率、單或雙聲道的 16-bit WAV → (float32 單聲道, 取樣率)。"""
    with wave.open(io.BytesIO(data)) as w:
        sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    if sw == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sw == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    elif sw == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128) / 128.0
    else:
        raise ValueError(f"不支援 {sw * 8}-bit WAV")
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def wav_bytes(x, sr):
    data = (np.clip(x, -1, 1) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())
    return buf.getvalue()


# ---------- 輸入前處理 ----------

def resample(x, sr, target=SR):
    if sr == target:
        return x.astype(np.float32)
    g = gcd(sr, target)
    return resample_poly(x, target // g, sr // g).astype(np.float32)


def frames(x):
    if len(x) < FRAME:
        x = np.pad(x, (0, FRAME - len(x)))
    n = 1 + (len(x) - FRAME) // HOP
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    return x[idx]


def vad(x):
    """回傳每個 10 ms 音框是否為語音（布林陣列）。

    能量高於噪音底的 4 倍（約 +6 dB）且高於絕對門檻；過零率太高的低能量音框視為噪音（嘶聲）。
    前後各延長 200 ms，並補起 300 ms 內的短暫停頓。
    """
    f = frames(x)
    energy = (f ** 2).mean(axis=1)
    zcr = (np.abs(np.diff(np.sign(f), axis=1)) > 0).mean(axis=1)
    floor = np.percentile(energy, 10) + 1e-10
    thresh = max(floor * 4, 1e-5)
    speech = energy > thresh
    speech &= ~((zcr > 0.35) & (energy < thresh * 4))
    # 補洞、延長
    gap = 30
    idx = np.flatnonzero(speech)
    for a, b in zip(idx[:-1], idx[1:]):
        if 1 < b - a <= gap:
            speech[a:b] = True
    pad = 20
    out = speech.copy()
    for k in range(1, pad + 1):
        out[k:] |= speech[:-k]
        out[:-k] |= speech[k:]
    return out


def speech_seconds(mask):
    return mask.sum() * HOP / SR


def spectral_subtract(x, alpha=1.5, beta=0.1, noise_pct=20, smooth=3):
    """頻譜相減。

    - 噪音頻譜：取能量最低的 noise_pct% 音框平均（不依賴語音偵測，很吵時也估得到）。
    - 過度相減 alpha 倍，保留 beta 的頻譜底，避免把語音削掉。
    - 增益在時間方向做 smooth 個音框的平滑，減少「音樂噪音」（辨識模型很怕這種人工雜訊）。
    參數由 tests 的 8 句語音在 0/5/10 dB 粉紅噪音下比較字元錯誤率選出。
    """
    from scipy.ndimage import uniform_filter1d
    nper, hop = 512, 128
    _, _, Z = stft(x, fs=SR, nperseg=nper, noverlap=nper - hop)
    mag, phase = np.abs(Z), np.angle(Z)
    e = (mag ** 2).sum(axis=0)
    cols = e <= np.percentile(e, noise_pct)
    noise = mag[:, cols].mean(axis=1, keepdims=True)
    clean = np.maximum(mag - alpha * noise, beta * mag)
    if smooth > 1:
        gain = uniform_filter1d(clean / (mag + 1e-12), smooth, axis=1)
        clean = gain * mag
    _, y = istft(clean * np.exp(1j * phase), fs=SR, nperseg=nper, noverlap=nper - hop)
    return y[: len(x)].astype(np.float32)


def normalize(x, mask=None, target_dbfs=-20.0, peak=0.89):
    """把語音段的 RMS 拉到 target_dbfs，再用軟限幅把峰值壓在 peak 以下。"""
    seg = x
    if mask is not None and mask.any():
        f = frames(x)
        m = np.zeros(len(f), dtype=bool)
        m[: min(len(f), len(mask))] = mask[: len(f)]
        if m.any():
            seg = f[m].ravel()
    rms = np.sqrt(np.mean(seg ** 2)) + 1e-9
    y = x * (10 ** (target_dbfs / 20) / rms)
    return limit(y, peak)


def limit(y, peak=0.89):
    """軟限幅：峰值以下線性，超過的部分用 tanh 壓縮，不會硬削波。"""
    knee = peak * 0.8
    out = y.copy()
    over = np.abs(y) > knee
    out[over] = np.sign(y[over]) * (knee + (peak - knee) * np.tanh((np.abs(y[over]) - knee) / (peak - knee)))
    return out.astype(np.float32)


def preprocess(x, sr):
    """完整輸入前處理。回傳 (處理後 16 kHz 音訊或 None, 資訊 dict)。None 代表沒有語音。"""
    raw = resample(x, sr)
    x = raw - np.mean(raw)
    if np.max(np.abs(x)) < 1e-4:
        return None, {"speech_s": 0.0}
    mask = vad(x)
    sec = speech_seconds(mask)
    if sec < 0.25:
        return None, {"speech_s": sec}
    snr = estimate_snr(x)
    # 依估計的訊噪比決定要不要做頻譜相減：太吵時（語音和噪音差不多大聲）相減會把字一起削掉，反而更難辨識
    denoise = snr >= MIN_SNR_FOR_SUBTRACT
    if denoise:
        # 不裁切：很吵時語音偵測的邊界不準，裁掉字比留著噪音更傷辨識
        y = normalize(spectral_subtract(x))
    else:
        # 太吵就保持原音（音量放大會讓噪音一起變大、碰到限幅，辨識模型反而容易亂猜）
        peak = float(np.max(np.abs(raw)))
        y = (raw / peak * 0.99 if peak > 0.99 else raw).astype(np.float32)
    return y, {"speech_s": sec, "snr_est_db": round(snr, 1), "denoise": denoise}


# 估計訊噪比低於這個值就不做頻譜相減。
# 校正：tests 的 8 句合成語音加粉紅噪音，0 dB 估出 7.4～8.5、5 dB 估出 10.7～11.8，取中間。
MIN_SNR_FOR_SUBTRACT = 9.5


def estimate_snr(x, nper=512, hop=128):
    """粗估訊噪比（dB）：能量最高 30% 音框的平均 ÷ 最低 20% 音框的平均。"""
    _, _, Z = stft(x, fs=SR, nperseg=nper, noverlap=nper - hop)
    e = (np.abs(Z) ** 2).sum(axis=0)
    lo = e[e <= np.percentile(e, 20)].mean()
    hi = e[e >= np.percentile(e, 70)].mean()
    return float(10 * np.log10((hi + 1e-12) / (lo + 1e-12)))


# ---------- 噪音混合（比較頁與評估） ----------

def pink_noise(n, seed=0):
    rng = np.random.default_rng(seed)
    white = rng.standard_normal(n)
    # Paul Kellet 的粉紅噪音濾波器近似
    b = [0.049922035, -0.095993537, 0.050612699, -0.004408786]
    a = [1, -2.494956002, 2.017265875, -0.522189400]
    p = lfilter(b, a, white)
    return (p / (np.std(p) + 1e-12)).astype(np.float32)


def mix_snr(speech, noise, snr_db):
    """依語音段的功率把噪音調到指定訊噪比後相加。"""
    if len(noise) < len(speech):
        noise = np.tile(noise, int(np.ceil(len(speech) / len(noise))))
    noise = noise[: len(speech)]
    mask = vad(speech)
    f = frames(speech)
    f = f[mask[: len(f)]] if len(mask) >= len(f) else f
    ps = np.mean(f ** 2) if len(f) else np.mean(speech ** 2)
    pn = np.mean(noise ** 2) + 1e-12
    y = speech + noise * np.sqrt(ps / (pn * 10 ** (snr_db / 10)))
    peak = np.max(np.abs(y))
    return (y / peak * 0.95 if peak > 0.95 else y).astype(np.float32)


# ---------- 輸出處理 ----------

def _biquad(kind, f0, sr, gain_db=0.0, q=0.707):
    """RBJ Audio EQ Cookbook 的雙二階濾波器係數。"""
    A = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * f0 / sr
    cw, sw = np.cos(w0), np.sin(w0)
    alpha = sw / (2 * q)
    if kind == "highshelf":
        s = 2 * np.sqrt(A) * alpha
        b = [A * ((A + 1) + (A - 1) * cw + s), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - s)]
        a = [(A + 1) - (A - 1) * cw + s, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - s]
    elif kind == "peak":
        b = [1 + alpha * A, -2 * cw, 1 - alpha * A]
        a = [1 + alpha / A, -2 * cw, 1 - alpha / A]
    elif kind == "highpass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    else:
        raise ValueError(kind)
    return np.array(b) / a[0], np.array(a) / a[0]


def hearing_eq(x, sr):
    """長輩聽力補償：濾掉 120 Hz 以下低頻、2 kHz 以上提升 8 dB、3 kHz 附近再加 3 dB 增加清晰度。"""
    y = x.astype(np.float64)
    for kind, f0, g, q in [("highpass", 120, 0, 0.707), ("highshelf", 2000, 8.0, 0.707), ("peak", 3000, 3.0, 1.0)]:
        if f0 < sr / 2:
            b, a = _biquad(kind, f0, sr, g, q)
            y = lfilter(b, a, y)
    return y.astype(np.float32)


def postprocess(x, sr, eq=True):
    y = hearing_eq(x, sr) if eq else x.astype(np.float32)
    return normalize(y, None, target_dbfs=-18.0, peak=0.89)


# ---------- 視覺化資料 ----------

def waveform_points(x, n=800):
    """把波形縮成 n 個點的峰值包絡（給前端畫圖）。"""
    if len(x) == 0:
        return []
    chunks = np.array_split(np.abs(x), min(n, len(x)))
    return [round(float(c.max()), 4) for c in chunks]


def spectrogram_png(x, sr, title=""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 2.6), dpi=100)
    ax.specgram(x + 1e-9, NFFT=512, Fs=sr, noverlap=384, cmap="magma", vmin=-120)
    ax.set_xlabel("s")
    ax.set_ylabel("Hz")
    ax.set_title(title)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()
