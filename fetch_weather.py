"""
fetch_weather.py —— Open-Meteo 全国 34 城气象数据管线（期末课程项目 · 数据层）

职责：
  1. 读取 city_codes.json 的城市经纬度清单（已硬编码，缺坐标的城市会用
     地理编码端点自动补全，方便后续扩展城市时无需手动查坐标）；
  2. 逐城「串行」请求三个 Open-Meteo 端点，全部无需 API Key、无反爬：
       A. 预报端点     https://api.open-meteo.com/v1/forecast
          current 实况（气温/体感/湿度/气压/能见度/露点/风/UV/WMO 代码）
          + hourly 未来 24 小时 + daily 未来 7 天（含日出日落）；
       B. 空气质量端点 https://air-quality-api.open-meteo.com/v1/air-quality
          US/EU AQI、6 项污染物、6 项花粉、UV（与预报端点交叉校验）；
       C. 历史对比端点 https://archive-api.open-meteo.com/v1/archive
          过去 5 年「同一天」的最高/最低温，供前端画历史均值参考线。
  3. 全部单位换算与清洗在此完成，随后写出两份文件：
       · weather.json —— 标准 JSON 数组，供调试或其它程序使用；
       · data.js      —— `window.WEATHER_DATA = [...]` 脚本赋值，
                         静态页面双击打开即可读取，不涉及跨域与 fetch。
  4. 按规则引擎从每城实况（weather_code / wind_speed / temp）自动生成
     1-2 条气象事件（降雪/降雨/大风/极端气温/晴好提示，保证每城至少 1 条），
     随快照一同写入 data.js 的 `window.WEATHER_EVENTS = [...]`。

运行：python fetch_weather.py
依赖：requests（唯一第三方依赖）
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

# ---------------------------------------------------------------------------
# 全局配置
# ---------------------------------------------------------------------------

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

CITY_FILE = "city_codes.json"
JSON_OUTPUT = "weather.json"
JS_OUTPUT = "data.js"

REQUEST_TIMEOUT = 15    # 单次请求超时秒数
MAX_RETRIES = 2         # 首次失败后最多再重试 2 次（即每个端点最多尝试 3 次）
RETRY_INTERVAL = 3.0    # 同一端点两次尝试之间的等待秒数
CITY_INTERVAL = 1.5     # 相邻城市之间的间隔秒数：串行 + 延时，礼貌抓取
HISTORY_YEARS = 5       # 历史对比端点回看年数

# Open-Meteo 官方无 API Key、无反爬，但请求头仍按规范带上项目标识
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; WeatherCourseProject/1.0)"}

# 北京时间（UTC+8，无夏令时，固定偏移即可）
BEIJING_TZ = timezone(timedelta(hours=8))

# ---------------------------------------------------------------------------
# 端点变量清单
# ---------------------------------------------------------------------------

# 实况变量：与前端 Hero / 指标矩阵一一对应
CURRENT_FIELDS = [
    "temperature_2m",        # 气温 ℃
    "apparent_temperature",  # 体感温度 ℃
    "relative_humidity_2m",  # 相对湿度 %
    "dew_point_2m",          # 露点温度 ℃（本次新增指标）
    "surface_pressure",      # 海平面气压，接口原生单位即 hPa，直接保留
    "visibility",            # 能见度，接口原生单位是「米」，Python 端 /1000 转公里
    "weather_code",          # WMO 4677 天气代码
    "wind_speed_10m",        # 风速，接口原生单位即 km/h，直接保留
    "wind_direction_10m",    # 风向角度（0°=北，顺时针）
    "uv_index",              # 紫外线指数
]

# 逐小时变量：请求 11 项，全部落入 data.js 的 hourly 对象。
# 前端「逐小时预报」卡片有 9 个指标标签页（概览/降水/风速/湿度/云量/气压/
# 紫外线/可见度/体感温度），每个标签页对应的变量都在这里请求。
HOURLY_FIELDS = [
    "temperature_2m",        # 气温 ℃（概览页）
    "precipitation",         # 降水量 mm（降水页）
    "precipitation_probability",  # 降水概率 %（降水页）
    "wind_speed_10m",        # 风速 km/h（风速页）
    "relative_humidity_2m",  # 湿度 %（湿度页）
    "cloud_cover",           # 云量 %（云量页）
    "surface_pressure",      # 海平面气压 hPa（气压页）
    "uv_index",              # 紫外线指数（紫外线页）
    "visibility",            # 能见度 米→公里（可见度页）
    "apparent_temperature",  # 体感温度 ℃（体感温度页）
    "weather_code",          # WMO 代码（概览页图标）
]

# 逐日变量：7 天预报 + 日出日落
DAILY_FIELDS = [
    "temperature_2m_max",
    "temperature_2m_min",
    "weather_code",
    "precipitation_probability_max",
    "uv_index_max",
    "sunrise",
    "sunset",
]

# 空气质量变量：AQI + 污染物（单位 μg/m³）+ 花粉（粒/m³）+ UV 交叉校验
AIR_FIELDS = [
    "us_aqi",
    "european_aqi",
    "pm2_5",
    "pm10",
    "ozone",
    "nitrogen_dioxide",
    "sulphur_dioxide",
    "carbon_monoxide",
    "alder_pollen",     # 桤木
    "birch_pollen",     # 桦木
    "grass_pollen",     # 禾本科
    "mugwort_pollen",   # 艾蒿
    "olive_pollen",     # 橄榄
    "ragweed_pollen",   # 豚草
    "uv_index",
]

# 历史对比变量：过去 5 年同一天的每日最高/最低温
HISTORY_FIELDS = ["temperature_2m_max", "temperature_2m_min"]

# ---------------------------------------------------------------------------
# WMO 天气代码 → 中文（Python 端映射，前端另有一份相同表用于兜底）
# ---------------------------------------------------------------------------

WMO_WEATHER = {
    0: "晴",
    1: "多云",
    2: "阴",
    3: "阴",
    45: "雾",
    48: "雾凇",
    51: "毛毛雨",
    53: "毛毛雨",
    55: "毛毛雨",
    56: "冻毛毛雨",
    57: "冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "阵雨",
    81: "阵雨",
    82: "强阵雨",
    85: "阵雪",
    86: "阵雪",
    95: "雷阵雨",
    96: "雷阵雨伴冰雹",
    99: "雷阵雨伴冰雹",
}

# 风向角度 → 八方位中文（Open-Meteo 角度定义：0°=北、90°=东、180°=南、270°=西）
WIND_DIRS = ["北风", "东北风", "东风", "东南风", "南风", "西南风", "西风", "西北风"]


# ---------------------------------------------------------------------------
# 小工具函数
# ---------------------------------------------------------------------------

def round1(value):
    """数值保留 1 位小数；空值/非法值返回 None（前端统一渲染为 —）。"""
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def round_int(value):
    """数值取整（AQI 等整数指标用）；空值/非法值返回 None。"""
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def wind_direction_text(degrees):
    """风向角度 → 八方位中文。每 45° 一个扇区，边界从 22.5° 起算。"""
    if degrees is None:
        return None
    try:
        index = int((float(degrees) + 22.5) % 360 // 45)
    except (TypeError, ValueError):
        return None
    return WIND_DIRS[index % 8]


def weather_text(code):
    """WMO 代码 → 中文天气；未知代码返回 None，前端兜底显示「未知」。"""
    if code is None:
        return None
    try:
        return WMO_WEATHER.get(int(code))
    except (TypeError, ValueError):
        return None


def visibility_km(meters):
    """
    能见度 米 → 公里（保留 1 位小数）。

    Open-Meteo forecast 端点的 visibility 单位是「米」；若某次返回值异常地小
    （< 100，说明可能已被上游按公里返回），则视为已是公里、原样保留。
    """
    if meters is None:
        return None
    try:
        meters = float(meters)
    except (TypeError, ValueError):
        return None
    if meters < 100:
        return round1(meters)
    return round1(meters / 1000)


def hhmm(iso_time):
    """'2026-11-26T06:45' → '06:45'（timezone=Asia/Shanghai 已保证北京时间）。"""
    if not iso_time or "T" not in iso_time:
        return None
    return iso_time.split("T")[1][:5]


# ---------------------------------------------------------------------------
# 气象事件生成（规则引擎：WMO 代码 / 风速 / 气温 → 每城 1-2 条事件）
# ---------------------------------------------------------------------------

EVENT_LEVEL_ORDER = {"danger": 2, "warning": 1, "info": 0}


def build_city_events(city_name, current, now_dt):
    """
    根据单城实况自动生成 1-2 条气象事件。

    规则（按需扩展）：
      · WMO ≥ 71 雪类（含 85/86 阵雪）→ snow 事件，75 大雪为 danger；
      · WMO ≥ 61 雨类（含冻雨/强阵雨/雷阵雨）→ rain 事件，65+ 为 danger；
      · 风速 > 20 km/h → wind 事件（≥ 40 为 danger）；
      · 气温 > 35℃ 或 < -15℃ → temp 事件（极端值升级 danger）；
      · WMO 0/1 晴朗 → sun info 级日常提示；
      · 以上均不命中时兜底 1 条 info 提示，保证每城至少 1 条。
    最终按 danger > warning > info 排序后截取前 2 条。
    """
    events = []
    code = current.get("weatherCode")
    wind = current.get("windSpeed")
    temp = current.get("temp")
    now = "今日 " + now_dt.strftime("%H:%M")

    def add(ev_type, level, title, desc):
        events.append({
            "city": city_name,
            "type": ev_type,   # snow / rain / wind / temp / sun
            "level": level,    # info / warning / danger
            "title": title,
            "desc": desc,
            "time": now,
        })

    if code is not None:
        if code == 75:
            add("snow", "danger", "暴雪橙色预警",
                f"{city_name}当前出现大雪天气，能见度较低、道路易结冰，请减少外出并注意交通安全。")
        elif code in (71, 73, 77, 85, 86):
            add("snow", "warning", "降雪黄色预警",
                f"{city_name}当前出现降雪天气，路面湿滑，出行请注意防滑保暖。")
        elif code in (66, 67):
            add("rain", "danger", "冻雨橙色预警",
                f"{city_name}当前出现冻雨天气，路面极易结冰，驾车请减速慢行。")
        elif code in (65, 82):
            add("rain", "danger", "强降雨橙色预警",
                f"{city_name}当前出现强降雨天气，低洼路段易积水，请注意出行安全。")
        elif code in (95, 96, 99):
            add("rain", "danger", "雷雨橙色预警",
                f"{city_name}当前出现雷雨天气，请远离空旷高地与大树，注意防雷安全。")
        elif code in (63, 80, 81):
            add("rain", "warning", "降雨黄色预警",
                f"{city_name}当前出现降雨天气，路面湿滑，出行请携带雨具。")
        elif code == 61:
            add("rain", "warning", "降雨蓝色预警",
                f"{city_name}当前出现小雨天气，出行请携带雨具。")

    if wind is not None:
        if wind >= 40:
            add("wind", "danger", "大风橙色预警",
                f"{city_name}当前风速达 {wind}km/h，阵风明显，请远离临时搭建物与广告牌。")
        elif wind >= 28:
            add("wind", "warning", "大风黄色预警",
                f"{city_name}当前风速达 {wind}km/h，外出请注意防风，远离高空悬挂物。")
        elif wind > 20:
            add("wind", "warning", "大风蓝色预警",
                f"{city_name}当前风速 {wind}km/h，体感偏凉，外出注意防风。")

    if temp is not None:
        if temp > 38:
            add("temp", "danger", "高温红色预警",
                f"{city_name}当前气温高达 {temp}℃，请避免高温时段外出，谨防中暑。")
        elif temp > 35:
            add("temp", "warning", "高温橙色预警",
                f"{city_name}当前气温达 {temp}℃，请注意防暑降温、及时补水。")
        elif temp < -25:
            add("temp", "danger", "寒潮红色预警",
                f"{city_name}当前气温低至 {temp}℃，请做好防寒保暖，防范水管冻裂。")
        elif temp < -15:
            add("temp", "danger", "寒潮橙色预警",
                f"{city_name}当前气温低至 {temp}℃，外出请注意防寒保暖。")

    if code is not None and code in (0, 1):
        add("sun", "info", "晴好天气 · 适宜户外活动",
            f"{city_name}当前天气晴朗，适宜开窗通风与户外锻炼。")

    if not events:   # 兜底：保证每城至少 1 条 info 提示
        add("temp", "info", "气温平稳 · 体感舒适",
            f"{city_name}当前无强降水、大风与极端气温，适合日常出行与户外活动。")

    events.sort(key=lambda ev: EVENT_LEVEL_ORDER.get(ev["level"], 0), reverse=True)
    return events[:2]


# ---------------------------------------------------------------------------
# 请求与重试
# ---------------------------------------------------------------------------

class EndpointStats:
    """三个端点的请求计数，脚本末尾打印摘要用。"""

    def __init__(self):
        self.forecast = {"ok": 0, "fail": 0}
        self.air = {"ok": 0, "fail": 0}
        self.archive = {"ok": 0, "fail": 0}
        self.geocoding = {"ok": 0, "fail": 0}

    def summary_lines(self):
        return [
            f"预报端点  : {self.forecast['ok'] + self.forecast['fail']} 次请求 / {self.forecast['fail']} 次失败",
            f"空气质量端点: {self.air['ok'] + self.air['fail']} 次请求 / {self.air['fail']} 次失败",
            f"历史端点  : {self.archive['ok'] + self.archive['fail']} 次请求 / {self.archive['fail']} 次失败",
            f"地理编码端点: {self.geocoding['ok'] + self.geocoding['fail']} 次请求 / {self.geocoding['fail']} 次失败",
        ]


def get_json(session, url, params, endpoint_key, stats):
    """
    发起一次 GET 并解析 JSON，内置「首次 + 最多 2 次重试」（间隔 3 秒）。

    彻底失败返回 None；单个端点失败不会中断整个脚本，由调用方把该城市
    相关字段置为 null。
    """
    attempts = MAX_RETRIES + 1
    for attempt in range(1, attempts + 1):
        try:
            resp = session.get(url, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("error"):
                raise ValueError(f"接口返回错误: {payload.get('reason')}")
            getattr(stats, endpoint_key)["ok"] += 1
            return payload
        except (requests.RequestException, ValueError, KeyError) as exc:
            print(f"[WARN] {endpoint_key} 第 {attempt}/{attempts} 次失败: {exc}")
            if attempt < attempts:
                time.sleep(RETRY_INTERVAL)
    getattr(stats, endpoint_key)["fail"] += 1
    return None


def get_json_no_retry(session, url, params, stats):
    """不带重试的单次 GET（地理编码 fallback 用，失败即跳过）。"""
    try:
        resp = session.get(url, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("error"):
            raise ValueError(f"接口返回错误: {payload.get('reason')}")
        stats.geocoding["ok"] += 1
        return payload
    except (requests.RequestException, ValueError, KeyError) as exc:
        print(f"[WARN] geocoding 失败: {exc}")
        stats.geocoding["fail"] += 1
        return None


# ---------------------------------------------------------------------------
# 各端点请求构造
# ---------------------------------------------------------------------------

def build_forecast_params(city):
    """预报端点参数：current + hourly + daily 一次拿全（timezone 固定北京时间）。"""
    return {
        "latitude": city["lat"],
        "longitude": city["lon"],
        "current": ",".join(CURRENT_FIELDS),
        "hourly": ",".join(HOURLY_FIELDS),
        "daily": ",".join(DAILY_FIELDS),
        "timezone": "Asia/Shanghai",
        # forecast_days 同时作用于 hourly 与 daily：7 天预报取满 7 天，
        # hourly 返回 7×24 条，再按当前小时截取未来 24 条
        "forecast_days": 7,
    }


def build_air_params(city):
    """空气质量端点参数：current 一次拿全 AQI/污染物/花粉/UV。"""
    return {
        "latitude": city["lat"],
        "longitude": city["lon"],
        "current": ",".join(AIR_FIELDS),
        "timezone": "Asia/Shanghai",
        "domains": "auto",   # 中国境内自动落到 CAMS 全球模式（花粉仅欧洲有，可能为 null）
    }


def build_archive_params(city, today):
    """
    历史对比端点参数：过去 5 年同一天。
    起止区间取「5 年前的今天 → 昨天」，拿到后按 月-日 过滤出恰好 5 条。
    """
    start = today.replace(year=today.year - HISTORY_YEARS)
    end = today - timedelta(days=1)
    return {
        "latitude": city["lat"],
        "longitude": city["lon"],
        "start_date": start.strftime("%Y-%m-%d"),
        "end_date": end.strftime("%Y-%m-%d"),
        "daily": ",".join(HISTORY_FIELDS),
        "timezone": "Asia/Shanghai",
    }


# ---------------------------------------------------------------------------
# 数据清洗（单位换算集中在这里）
# ---------------------------------------------------------------------------

def normalize_forecast(city, payload):
    """把预报端点响应整理成 current / hourly / daily 三段结构。"""
    empty_current = {
        "temp": None, "feelsLike": None, "humidity": None, "pressure": None,
        "visibility": None, "uv": None, "windSpeed": None, "windDir": None,
        "weatherText": None, "weatherCode": None, "dewPoint": None,
    }
    empty_hourly = {
        "time": None, "temp": None, "precipProb": None, "weatherCode": None,
        "uv": None, "windSpeed": None, "humidity": None, "visibility": None,
        "cloudCover": None, "pressure": None, "feelsLike": None, "precipitation": None,
    }
    empty_daily = {
        "date": None, "tempMax": None, "tempMin": None, "weatherCode": None,
        "precipProb": None, "sunrise": None, "sunset": None,
    }

    current = payload.get("current") or {}
    if not current:
        return empty_current, empty_hourly, empty_daily

    # ---- current：单位换算（米→公里）与角度→方位都在这里完成 ----
    current_out = {
        "temp": round1(current.get("temperature_2m")),
        "feelsLike": round1(current.get("apparent_temperature")),
        "humidity": round1(current.get("relative_humidity_2m")),
        "pressure": round1(current.get("surface_pressure")),
        "visibility": visibility_km(current.get("visibility")),
        "uv": round1(current.get("uv_index")),
        "windSpeed": round1(current.get("wind_speed_10m")),
        "windDir": wind_direction_text(current.get("wind_direction_10m")),
        "weatherText": weather_text(current.get("weather_code")),
        "weatherCode": round_int(current.get("weather_code")),
        "dewPoint": round1(current.get("dew_point_2m")),
    }

    # ---- hourly：以当前小时为起点截取未来 24 条 ----
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    start_index = 0
    try:
        now_hour = datetime.fromisoformat(current.get("time") or "").replace(
            minute=0, second=0, microsecond=0)
        for idx, iso in enumerate(times):
            if datetime.fromisoformat(iso) == now_hour:
                start_index = idx
                break
    except (TypeError, ValueError):
        start_index = 0

    def slice24(key, convert=None):
        values = hourly.get(key)
        if not isinstance(values, list) or len(values) <= start_index:
            return None
        part = values[start_index:start_index + 24]
        if convert:
            part = [convert(v) for v in part]
        return part

    hourly_out = {
        "time": [hhmm(t) for t in slice24("time") or []],
        "temp": slice24("temperature_2m", round1),
        "precipProb": slice24("precipitation_probability", round1),
        "weatherCode": slice24("weather_code", round_int),
        "uv": slice24("uv_index", round1),
        "windSpeed": slice24("wind_speed_10m", round1),
        "humidity": slice24("relative_humidity_2m", round1),
        "visibility": slice24("visibility", visibility_km),
        "cloudCover": slice24("cloud_cover", round1),
        "pressure": slice24("surface_pressure", round1),
        "feelsLike": slice24("apparent_temperature", round1),
        "precipitation": slice24("precipitation", round1),
    }
    hourly_out["time"] = hourly_out["time"] or None

    # ---- daily：7 天预报 ----
    daily = payload.get("daily") or {}
    daily_out = {
        "date": daily.get("time") or None,
        "tempMax": [round1(v) for v in daily.get("temperature_2m_max") or []] or None,
        "tempMin": [round1(v) for v in daily.get("temperature_2m_min") or []] or None,
        "weatherCode": [round_int(v) for v in daily.get("weather_code") or []] or None,
        "precipProb": [round1(v) for v in daily.get("precipitation_probability_max") or []] or None,
        "sunrise": [hhmm(t) for t in daily.get("sunrise") or []] or None,
        "sunset": [hhmm(t) for t in daily.get("sunset") or []] or None,
    }
    return current_out, hourly_out, daily_out


def normalize_air(payload, forecast_uv):
    """
    把空气质量端点响应整理成 air 对象。

    返回 None 表示该城市空气数据不可用（调用方把 air 各字段写 null）。
    UV 与预报端点交叉校验：两值相差 > 1 时打印提示，最终以预报端点为准。
    """
    current = payload.get("current") or {}
    values = [current.get(k) for k in AIR_FIELDS if k != "uv_index"]
    if not current or all(v is None for v in values):
        return None

    if current.get("uv_index") is not None and forecast_uv is not None:
        if abs(float(current["uv_index"]) - float(forecast_uv)) > 1:
            print(f"[NOTE] 紫外线交叉校验差异较大: 预报 {forecast_uv} vs 空气 {current['uv_index']}")

    return {
        "usAqi": round_int(current.get("us_aqi")),
        "euAqi": round_int(current.get("european_aqi")),
        "pm25": round1(current.get("pm2_5")),
        "pm10": round1(current.get("pm10")),
        "ozone": round1(current.get("ozone")),
        "no2": round1(current.get("nitrogen_dioxide")),
        "so2": round1(current.get("sulphur_dioxide")),
        "co": round1(current.get("carbon_monoxide")),
        "pollen": {
            "alder": round1(current.get("alder_pollen")),
            "birch": round1(current.get("birch_pollen")),
            "grass": round1(current.get("grass_pollen")),
            "mugwort": round1(current.get("mugwort_pollen")),
            "olive": round1(current.get("olive_pollen")),
            "ragweed": round1(current.get("ragweed_pollen")),
        },
    }


def normalize_history(payload, today):
    """
    从历史端点响应里筛出「过去 5 年同一天」的最高/最低温。

    闰年 2/29 的请求按 2/28 兜底匹配；匹配不到足够年份时返回 None，
    前端自然隐藏历史均值参考线。
    """
    daily = payload.get("daily") or {}
    times = daily.get("time") or []
    highs = daily.get("temperature_2m_max") or []
    lows = daily.get("temperature_2m_min") or []
    if not times:
        return None

    target = {(today.month, today.day)}
    if today.month == 2 and today.day == 29:
        target.add((2, 28))

    same_max, same_min = [], []
    for idx, day in enumerate(times):
        try:
            d = datetime.strptime(day, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            continue
        if d.year >= today.year or (d.month, d.day) not in target:
            continue
        same_max.append(round1(highs[idx]) if idx < len(highs) else None)
        same_min.append(round1(lows[idx]) if idx < len(lows) else None)

    if not same_max:
        return None
    return {"sameDayMax": same_max, "sameDayMin": same_min}


# ---------------------------------------------------------------------------
# 城市级抓取（串行 + 延时 + 重试）
# ---------------------------------------------------------------------------

def fetch_city(session, city, stats, today):
    """
    抓取单个城市的三个端点，返回完整城市对象。

    任何端点失败都不丢城市：对应字段全部写 null（键保留），前端统一显示 —。
    observed_at 记录本次观测时间（完整 ISO，含 +08:00 时区偏移）。
    """
    record = {
        "name": city["city"],
        "current": None,
        "hourly": None,
        "daily": None,
        "air": None,
        "history": None,
        "observed_at": today.isoformat(timespec="seconds"),
    }

    # A. 预报端点（主数据源）
    forecast = get_json(session, FORECAST_URL, build_forecast_params(city), "forecast", stats)
    if forecast:
        current, hourly, daily = normalize_forecast(city, forecast)
    else:
        current = {k: None for k in (
            "temp", "feelsLike", "humidity", "pressure", "visibility", "uv",
            "windSpeed", "windDir", "weatherText", "weatherCode", "dewPoint")}
        hourly = {k: None for k in (
            "time", "temp", "precipProb", "weatherCode", "uv", "windSpeed",
            "humidity", "visibility", "cloudCover", "pressure", "feelsLike",
            "precipitation")}
        daily = {k: None for k in (
            "date", "tempMax", "tempMin", "weatherCode", "precipProb",
            "sunrise", "sunset")}

    # B. 空气质量端点（失败 → air 全 null，不丢城市）
    air = get_json(session, AIR_URL, build_air_params(city), "air", stats)
    record["air"] = normalize_air(air, current["uv"]) if air else {
        "usAqi": None, "euAqi": None, "pm25": None, "pm10": None,
        "ozone": None, "no2": None, "so2": None, "co": None,
        "pollen": {"alder": None, "birch": None, "grass": None,
                   "mugwort": None, "olive": None, "ragweed": None},
    }

    # C. 历史对比端点（失败 → history 为 null，前端不画参考线）
    archive = get_json(session, ARCHIVE_URL, build_archive_params(city, today), "archive", stats)
    record["history"] = normalize_history(archive, today) if archive else None

    record["current"], record["hourly"], record["daily"] = current, hourly, daily
    return record


def fetch_all(cities, stats, today):
    """
    顺序抓取所有城市：复用同一个 Session，城市之间 sleep 1.5 秒，
    单城市失败不中断，返回 (成功记录列表, 失败城市列表, 事件列表)。
    事件由规则引擎按每城实况生成（1-2 条/城），收集进同一全局列表。
    """
    session = requests.Session()
    records, failed, events = [], [], []
    for index, city in enumerate(cities):
        if index:
            time.sleep(CITY_INTERVAL)
        try:
            record = fetch_city(session, city, stats, today)
        except Exception as exc:  # 任何未预期异常都不应中断整轮抓取
            print(f"[FAIL] {city['city']} 发生未预期异常: {exc}")
            failed.append(city["city"])
            continue
        cur = record["current"]
        if cur and cur["temp"] is not None:
            records.append(record)
            events.extend(build_city_events(city["city"], cur, today))
            print(
                f"[OK] {city['city']} {cur['temp']}℃ {cur['weatherText'] or '—'} | "
                f"体感 {cur['feelsLike']} 湿度 {cur['humidity']}% 气压 {cur['pressure']}hPa "
                f"能见度 {cur['visibility']}km 露点 {cur['dewPoint']} "
                f"{cur['windDir']} {cur['windSpeed']}km/h UV {cur['uv']} | "
                f"AQI {record['air']['usAqi'] if record['air'] else None}"
            )
        else:
            failed.append(city["city"])
            print(f"[FAIL] {city['city']} 预报端点无有效数据，跳过")
    return records, failed, events


# ---------------------------------------------------------------------------
# 文件输出
# ---------------------------------------------------------------------------

def save_outputs(records, events, output_dir, generated_at):
    """
    写出 weather.json 与 data.js。

    data.js 文件头带生成时间注释（前端只在 Footer 小字展示，不渲染其它
    说明文案）；weather.json 与 data.js 共用同一份紧凑 JSON，保证一致。

    WEATHER_META 字段（前端 Footer 时效提示所用）：
      generated_at       生成时刻 UTC ISO（含 +00:00，前端用它计算时效）
      generated_at_local 生成时刻北京时间「YYYY-MM-DD HH:MM:SS」直接展示
      city_count         城市数量
      source             数据来源

    WEATHER_EVENTS：规则引擎生成的全局事件列表（每城 1-2 条），
    前端「气象事件」页按当前城市置顶排序展示。
    """
    json_path = os.path.join(output_dir, JSON_OUTPUT)
    js_path = os.path.join(output_dir, JS_OUTPUT)
    compact = json.dumps(records, ensure_ascii=False, separators=(",", ":"))
    events_compact = json.dumps(events, ensure_ascii=False, separators=(",", ":"))

    local_dt = datetime.strptime(generated_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BEIJING_TZ)
    generated_at_utc = local_dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    meta = json.dumps({
        "generated_at": generated_at_utc,
        "generated_at_local": generated_at,
        "city_count": len(records),
        "source": "Open-Meteo",
    }, ensure_ascii=False, separators=(",", ":"))

    header = (
        "// 气象数据快照 —— 由 fetch_weather.py 自动生成，请勿手工修改\n"
        f"// 生成时间: {generated_at}（北京时间）· 城市 {len(records)} 座 · "
        f"事件 {len(events)} 条 · 数据源 Open-Meteo\n"
    )
    with open(json_path, "w", encoding="utf-8") as fp:
        fp.write(compact)
    with open(js_path, "w", encoding="utf-8") as fp:
        fp.write(header)
        fp.write(f"window.WEATHER_DATA = {compact};\n")
        fp.write(f"window.WEATHER_EVENTS = {events_compact};\n")
        fp.write(f"window.WEATHER_META = {meta};\n")
    return json_path, js_path


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def main(output_dir="."):
    cities_path = os.path.join(output_dir, CITY_FILE)
    with open(cities_path, "r", encoding="utf-8") as fp:
        raw_cities = json.load(fp)

    # 城市清单：优先用硬编码经纬度；缺坐标的城市走地理编码端点补全（fallback）
    stats = EndpointStats()
    cities = []
    session = requests.Session()
    for item in raw_cities:
        if not isinstance(item, dict):
            continue
        name = (item.get("city") or "").strip()
        lat, lon = item.get("lat"), item.get("lon")
        if name and isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            cities.append({"city": name, "lat": lat, "lon": lon})
            continue
        if name:
            geo = get_json_no_retry(session, GEOCODING_URL,
                                    {"name": name, "count": 1, "language": "zh"}, stats)
            results = (geo or {}).get("results") or []
            if results and "latitude" in results[0] and "longitude" in results[0]:
                cities.append({"city": name,
                               "lat": results[0]["latitude"],
                               "lon": results[0]["longitude"]})
                print(f"[OK] {name} 经纬度由地理编码端点补全")
            else:
                print(f"[FAIL] {name} 缺少经纬度且地理编码失败，跳过")

    if not cities:
        print(f"[ERROR] {CITY_FILE} 中没有可用的城市配置")
        return 1

    started = time.time()
    print(f"开始抓取 {len(cities)} 座城市（串行，城市间隔 {CITY_INTERVAL}s，"
          f"重试 {MAX_RETRIES} 次/端点）...")
    records, failed, events = fetch_all(cities, stats, datetime.now(BEIJING_TZ))

    if not records:
        print("[ERROR] 没有抓取到任何城市数据，跳过文件写入")
        return 1

    generated_at = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
    json_path, js_path = save_outputs(records, events, output_dir, generated_at)
    elapsed = time.time() - started

    # ---- 摘要 ----
    print("\n================ 抓取完成 ================")
    print(f"成功城市: {len(records)}/{len(cities)}   失败城市: {len(failed)}"
          + (f"（{', '.join(failed)}）" if failed else ""))
    print(f"气象事件: {len(events)} 条（规则引擎按每城实况生成 1-2 条）")
    for line in stats.summary_lines():
        print(line)
    print(f"总耗时: {elapsed:.1f} 秒")
    print(f"输出: {json_path} / {js_path}")
    return 0


if __name__ == "__main__":
    # Windows 控制台默认 GBK，重设为 UTF-8 以免中文输出报错
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main(os.path.dirname(os.path.abspath(__file__))))
