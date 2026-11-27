# 气象数据分析与可视化系统（WeatherMSN）

仿 MSN Weather 的多页 Tab 气象应用 + Open-Meteo 多源数据管线的期末课程项目。

**最终形态**：双击 `index.html` 即可运行；无需服务器、数据库、Docker，断网可演示。

---

## 一、快速开始

| 场景 | 操作 |
| --- | --- |
| 看演示（已带数据快照） | 双击 `index.html`，浏览器打开即可，断网也能完整渲染 |
| 页面内实时刷新（联网） | 点右上角刷新按钮：前端直连 Open-Meteo 并发抓取 34 城实况/预报/空气质量并重绘（约 3 秒，保留当前城市） |
| 刷新数据快照（联网） | `python fetch_weather.py`，重新生成 `weather.json` 与 `data.js`（约 1 分钟） |

依赖：仅 Python 3.9+ 与 `requests`（`pip install requests`）。

---

## 二、三层架构

```
┌─────────────────────────────────────────────────────────────┐
│ 表现层  index.html / style.css / app.js                     │
│         默认只读 window.WEATHER_DATA，唯一例外：手动点刷新    │
│         按钮时直连 Open-Meteo 抓取并组装成相同结构后重绘      │
├─────────────────────────────────────────────────────────────┤
│ 中转层  data.js（window.WEATHER_DATA = [...] 脚本赋值）      │
│         weather.json（同一份数据的标准 JSON，供调试）         │
├─────────────────────────────────────────────────────────────┤
│ 数据层  fetch_weather.py（仅依赖 requests）                  │
│         串行请求 3 个 Open-Meteo 端点 + 清洗 + 单位换算        │
└─────────────────────────────────────────────────────────────┘
```

前端之所以「双击即用」，是因为数据通过 `<script src="data.js">` 注入全局变量，
而不是 `fetch()` 读文件——绕开了 `file://` 协议下的跨域限制。

---

## 三、数据源（全部无需 API Key、无反爬）

| 端点 | 用途 | 请求内容 |
| --- | --- | --- |
| `api.open-meteo.com/v1/forecast` | 主数据源 | current 实况（气温/体感/湿度/气压/能见度/露点/风/UV/WMO 代码）+ hourly 未来 24 小时 + daily 未来 7 天（含日出日落） |
| `air-quality-api.open-meteo.com/v1/air-quality` | 空气质量 | US/EU AQI、PM2.5、PM10、O₃、NO₂、SO₂、CO、6 项花粉、UV（与预报端点交叉校验） |
| `archive-api.open-meteo.com/v1/archive` | 历史对比 | 过去 5 年「同一天」的最高/最低温，前端绘制历史均值参考线 |
| `geocoding-api.open-meteo.com/v1/search` | 兜底 | 仅当 `city_codes.json` 中某城市缺经纬度时按名称补全坐标 |

### 请求纪律

- 每城**串行**请求三个端点，相邻城市间 `time.sleep(1.5)`；
- 统一 `timeout=15`，请求头 `User-Agent: Mozilla/5.0 (compatible; WeatherCourseProject/1.0)`；
- 每个端点首次失败后最多重试 2 次（间隔 3 秒），仍失败则该城市对应字段写 `null`，
  **绝不中断整个脚本**；
- 空气质量端点失败时整座城市的 `air` 对象全部字段置 `null`（键保留），前端显示 `—`；
- 花粉数据仅欧洲有覆盖，国内城市普遍为 `null`，前端显示「本地区暂无花粉数据」。

### 单位换算（全部在 Python 端完成，前端不做任何数值转换）

| 字段 | API 原生单位 | 输出单位 |
| --- | --- | --- |
| 温度 / 体感 / 露点 / 高低温 | °C | °C（原样保留） |
| 气压 | hPa | hPa（原样保留） |
| 风速 | km/h | km/h（原样保留） |
| 能见度 | 米 | 公里（÷1000，保留 1 位小数；若数值 < 100 视为已按公里返回，直接保留） |
| 风向 | 角度 0–360° | 八方位中文（北风/东北风/…） |
| AQI / 污染物 | 无量纲 / μg/m³ | 原样（AQI 取整，污染物保留 1 位小数） |

---

## 四、数据契约（data.js）

`fetch_weather.py` 生成 `data.js`，文件头注释含生成时间，并注入三个全局变量：

```js
window.WEATHER_DATA = [ /* 34 座城市，每城结构如下 */ ];
window.WEATHER_EVENTS = [ /* 规则引擎生成的气象事件（每城 1-2 条），结构见下 */ ];
window.WEATHER_META  = {
  generated_at: "2026-11-25T16:34:29+00:00",  // UTC ISO，前端据此计算数据时效
  generated_at_local: "2026-11-26 00:34:29",  // 北京时间「YYYY-MM-DD HH:MM:SS」直接展示
  city_count: 34,
  source: "Open-Meteo"
};
```

气象事件对象（`WEATHER_EVENTS` 数组元素）：

```js
{
  city: "阿勒泰",
  type: "snow",          // snow / rain / wind / temp / sun
  level: "warning",      // info / warning / danger
  title: "降雪黄色预警",
  desc: "阿勒泰当前出现降雪天气，路面湿滑，出行请注意防滑保暖。",
  time: "今日 19:47"
}
```

每座城市对象（**任何字段缺失写 `null`，键永远不省略**）：

```
{
  "name": "北京",
  "current": { temp, feelsLike, humidity, pressure, visibility(km), uv,
               windSpeed, windDir, weatherText, weatherCode, dewPoint },
  "hourly":  { time[24], temp[24], precipProb[24], precipitation[24], weatherCode[24],
               uv[24], windSpeed[24], humidity[24], visibility[24],
               cloudCover[24], pressure[24], feelsLike[24] },
  "daily":   { date[7], tempMax[7], tempMin[7], weatherCode[7],
               precipProb[7], sunrise[7], sunset[7] },
  "air":     { usAqi, euAqi, pm25, pm10, ozone, no2, so2, co,
               pollen: { alder, birch, grass, mugwort, olive, ragweed } },
  "history": { sameDayMax[5], sameDayMin[5] },  // 过去 5 年同一天
  "observed_at": "2026-11-26T00:34:29+08:00"    // 本城观测时刻（完整 ISO，含时区偏移）
}
```

---

## 五、前端（仿 MSN Weather 多页 Tab 应用）

页面采用**多页 Tab 架构**：顶部导航（项目名/日期 + 中部 5 个视图 Tab + 右侧自定义城市下拉/刷新/主题切换）
固定吸顶（自带主题化毛玻璃底，任何天空/主题组合下均可读），下方 5 个 `.app-page` 面板同一时刻只显示一个，
切换时播放 0.6s `slideUpFade`（`translateY(20px) scale(0.98)` → 归位，`cubic-bezier(0.22,1,0.36,1)`，类 Apple 文件夹展开手感）：

| Tab | 面板 | 内容 |
| --- | --- | --- |
| 实况 | `#page-live` | 左右分栏：左 1/3 毛玻璃 Hero 大卡片（城市名 + 「当前」标签 / 超大温度 / 天气与高低温 / 体感·日出·日落 / hero-main 右上留白处悬浮动态大天气图标），右 2/3 纯留白「天空视窗」，底部横跨弧形昼夜时间轴 |
| 图表 | `#page-chart` | 逐小时预报 + 7 天预报 + 24 小时温度趋势折线 |
| 指数 | `#page-index` | 顶部 3 个并排「对比城市」下拉 + AQI 圆环 + 紫外线圆环 + 关键指标矩阵 + 生活指数；最多同时对比 3 城，与左侧当前城市同屏最多 4 城（Flex 弹性布局动态均分全宽：2 城各 50%、3 城各 33%、4 城各 25%，绝不换行也不留右侧空白），每列顶部各有城市名大标题 |
| 对比 | `#page-compare` | 34 城今日温度区间，全宽（max 1200px 居中）一次性全部展示，行 hover 高亮、点击/回车选中该城并跳转「图表」页 |
| 气象事件 | `#page-events` | `window.WEATHER_EVENTS`（fetch_weather.py 规则引擎按各城实况生成）的事件新闻流：当前城市置顶 + danger 红/warning 琥珀/info 蓝着色，6 个分类筛选芯片 + 点击卡片切换城市；页面底部为全站唯一 Footer（数据来源 + 时效），其它页面底部保持干净 |

各面板内为毛玻璃卡片（滚动渐显 + hover 流光描边）；Footer 仅挂在事件页底部
（`#page-events` 内、事件列表下方），显示数据来源声明 + 数据更新时间/时效提示。

| Widget | 内容要点 |
| --- | --- |
| 逐小时预报 | 24 列横向滚动（每列 80px），当前选中小时高亮；顶部 9 个胶囊标签（概览/降水/风速/湿度/云量/气压/紫外线/可见度/体感温度）**手动切换**每列展示的指标与图标，左右箭头平移滚动；**点击任意列**：`.now` 高亮转移到该列并按「列中心对准轨道中心」公式平滑居中（首列钳到 0、末列贴最右），每次重渲染轨道归零、第 0 列恢复高亮 |
| 7 天预报 | 星期、图标、降水概率、温度区间条（按本城 7 天极值归一化，条两端标注最高/最低） |
| 指标矩阵 | 体感、湿度、气压、能见度、露点、风速风向，2 列 × 3 行 |
| AQI 圆环 | US AQI 数值 + 六级颜色 SVG 圆环，下方 6 项污染物（μg/m³） |
| UV 圆环 | 紫外线指数圆环 + 按等级给出的防护建议 |
| 生活指数 | 6 条建议（穿衣/出行/洗车/运动/防晒/晾晒），由 `app.js` 规则引擎依据实况数据实时生成 |
| 趋势折线 | 24 小时温度 SVG 折线，描边生长动画 + 悬浮 Tooltip（时: 温度°C），叠加「5 年同日均值」虚线参考线 |
| 城市对比 | 34 城今日温度区间进度条（按全域极值归一化），全部城市直接展示（无折叠/展开按钮），城市名与温度 ≥20px，行 hover 高亮 + pointer，点击/回车跳转该城实况 |
| 气象事件流 | `window.WEATHER_EVENTS` 规则引擎事件（WMO ≥ 71 降雪 / ≥ 61 降雨 / 风速 > 20km/h 大风 / > 35℃ 或 < -15℃ 气温 / 晴朗 info 提示，每城 1-2 条），当前城市事件稳定排序置顶，6 个筛选 chip（全部/降雪/降雨/大风/气温/晴好）实时计数，卡片按 level 着色（danger 红/warning 琥珀/info 蓝）、错峰入场，点击非当前城市卡片即切换该城并置顶，「查看该城实况」直达实况页 |

### 实况页：分栏 Hero + 天空视窗 + 弧形时间轴

- `#page-live.active` 本身是 grid：宽桌面（>1600px）`grid-template-columns: 1fr 2fr`、`min-height: 85vh; gap: 40px; align-items: center; padding: 40px`；**窄桌面（1081–1600px）改为 `1fr 1fr`**（hero 占一半），让固定 140px 大图标与可读温度大字都有充足空间，天空视窗仍保留；
- 左 1/3 `.hero-panel`（id 仍为 `hero`，兼容 app.js 的 fadeIn 目标）：`rgba(255,255,255,0.1)` 底 + `backdrop-filter: blur(24px)` + 圆角 32px + padding 40px + 1px 半透明描边；hover 时底色提亮到 0.15 并叠加内发光，0.45s 柔和过渡；深色主题换暗调黑玻璃、浅色主题换亮调白玻璃（CSS 变量驱动）；
- 温度大字基准 `clamp(120px, 15vw, 200px)`，° 为上标小字；**实际字号由 `fitHeroTemp()` 按 hero-main 实测宽度自适应**——用面板内容宽减去固定图标占位（140px + 12px 呼吸间距）再除以最宽温度墨水系数 2.4，得到任何城市都放得下的统一字号（同视口下一致，不随城市忽大忽小），上限 200px、窄屏上限 120px；体感/日出/日落三行 32px / 700，颜色随主题为纯白或纯黑；**全站不使用任何 text-shadow**，可读性一律由玻璃底色保障；
- **「当前」标识**：城市名后跟 `.current-tag` 小胶囊（14px、`rgba(255,255,255,0.2)` 底、12px 圆角、`vertical-align: middle`；浅色主题换暗调胶囊），明确标注该面板展示的是当前选中城市；
- **动态大天气图标（尺寸统一锁死）**：`.hero-weather-icon`（`#heroBigIcon`）位于 `.hero-main` 内部、紧贴温度行之后，`position: absolute; top: 0; right: 0` 悬浮在右上角（面板自身 40px 内边距已提供呼吸留白，不再独占面板底部一行）；`.hero-main` 设 `position: relative; width: 100%` 作定位锚点；**尺寸由 `#heroBigIcon { width: 140px !important; height: 140px !important; display: flex; align-items: center; justify-content: center }` 强制锁死、`#heroBigIcon svg { width: 100% !important; height: 100% !important; display: block }` 填满居中**——无视任何 SVG 内部样式，彻底消除「三亚 56px / 北京 108px」这类随城市忽大忽小的尺寸不一致 Bug；`app.js` 按当前城市 WMO 代码复用 `ICONS` 注入 SVG（**只带 `viewBox="0 0 24 24"` 与标准 fill/stroke，绝不携带内联 `width` 样式**，缺失回退云朵）；`z-index: 1`、opacity 0.85、`pointer-events: none`，3.5s `floatIcon` 上下 ±12px 浮动（reduced-motion 停止浮动、图标保留）；**防遮字改由 `fitHeroTemp()` 收温度字号实现**（图标尺寸恒定不动），城市切换/resize/切回实况页时重算，任何温度位数、任何屏宽都**绝不遮挡文字**；≤560px 由 `#heroBigIcon { width: 80px !important; height: 80px !important }` 覆盖为 80px；
- 右 2/3 `.sky-viewport` 为空元素，纯留白透出动态天空；
- **天体弧线位于右侧天空视窗内**：`skyArcX(p)` 的 X 轴起点**实测 hero 面板右缘占视口宽的百分比 + 3vw 呼吸间距**（不再写死 40vw），收尾 96vw——无论宽桌面 1fr:2fr 还是窄桌面 1fr:1fr，太阳/月亮整条抛物线弧都完整落在右侧天空视窗中、绝不落入左侧 hero 面板后被遮挡（面板不可测时回退 40vw，起点钳制在 36~62vw）；Y 轴保持 18~52vh 正弦弧不变，1.2s transform 过渡平滑；resize / 切回实况页时 `applySkyBackground` 按当前 hero 宽度重定位；
- 底部 `.arc-timeline` 横跨两列：SVG 微凸贝塞尔弧（`M 30 150 Q 500 16 970 150`，2px 半透明线，`vector-effect: non-scaling-stroke` 保证拉伸后线宽不变）+ 渐变进度描边 + 两端「凌晨 00:00 / 午夜 24:00」时间胶囊；`#arcIcon` 为纯 CSS 绘制的太阳/月亮/云图标，由 app.js `updateArc` 按本地时刻 **00:00→24:00 全天循环**（进度 `(时×60+分)/1440`，24:00 天然回到起点）`getPointAtLength()` 沿弧定位（transform-only，0.5s 缓动，每分钟心跳 + resize + 城市切换时重算），中部显示「距日出/日落 X 小时 Y 分」，降水天显示「降水进行中」并切换云图标；
- 弧线配色随天空状态切换：夜间半透明白 + 蓝紫渐变、日间深色线 + 金色渐变、阴天白线 + 灰渐变，保证四种天空×主题组合下均清晰；
- ≤1080px 退化为单列（天空视窗隐藏），移动端弧线/卡片尺寸逐级收紧，负温度（如 −3.2°）不溢出。

### 指数页四城同屏对比

- 顶部 3 个并排「对比城市」下拉（`#compareCity1/2/3`）：首项「无（不展示）」，
  与左侧当前城市同屏最多 4 城；选项由 `populateCompareOptions` 动态生成——
  「无」+ 全部城市（**排除当前主城市**，避免自比）；
- 列容器为 **Flex 弹性布局 + 按同屏城市数动态分配宽度**：`.index-cols { display: flex; justify-content: center; align-items: flex-start; gap: 20px; width: 100%; max-width: 1400px; margin: 0 auto }`；
  `app.js` 的 `updateIndexCols()` 按「当前城市 + 已选对比槽」总数给容器加 `cols-1/2/3/4`，各档决定每列宽度：
  **`.cols-1 .index-col { flex: 0 0 auto; width: 60%; max-width: 800px; margin: 0 auto }`（单城居中适中不撑满）、`.cols-2` 各 `calc(50% - 10px)`、`.cols-3` 各 `calc(33.33% - 14px)`、`.cols-4` 各 `calc(25% - 15px)`**（2/3/4 城 `flex: 1` 均分）；
  每列 `.index-col { min-width: 0; overflow: hidden; transition: width 0.4s ease, flex 0.4s ease }`——增减对比城市时列宽**丝滑伸缩**，隐藏列 `display:none` 不占位，既不换行也不留右侧空白；
  **指数页外层 `#page-index .layout { max-width: 1400px }`**（默认 920px 会卡死容器上限），让四城对比真正吃满两侧空间，宽屏下每列更舒展；
  `min-width: 0; overflow: hidden` 兜底截断内容级溢出——文字绝不撑破窄列；
  四列渲染容器互不干扰：当前城市为无后缀 ID，三个对比城分别带
  `-compare1/2/3` 后缀（`#indexCompare1/2/3` + `#aqiBody-compareN` 等）；
- **三槽全选（四城满列）**时 `#page-index` 加 `.is-comparing-full` → 卡片内边距才收紧为 16px 紧凑档
  （污染物 / 生活指数双列小网格间距同步收紧），保证 ≈200px 窄列内圆环完整留边、文字不溢出；
  2/3 城宽列时保持常规内边距（26px 28px 28px）不显拥挤；任一槽有城市加 `.is-comparing` 标记对比态；
  选「无」隐藏对应列（`display:none` + `aria-hidden`），其余列自动重新均分变宽；
- 渲染复用：`renderAqi / renderUv / renderMetrics / renderTips` 均接受第二参数 `targetContainer`
  （对比列容器），内部用容器作用域选择器 `#aqiBody, [id^="aqiBody-compare"]` 等定位
  （前缀匹配兼容 3 个对比槽）；不传时默认渲染左侧主容器，
  四条渲染路径共用同一套逻辑、无重复代码，**对比数据绝不渲染进当前城市面板**；
- 列顶标题 `.compare-city-title`：左列始终显示当前城市名，三个对比槽标题由
  `applyCompareSlot` 动态写入所选城市名（「无」复位为「对比城市 N」占位）；
- 重复防护：`updateCompareSlot` 处理 change——与当前城市重复或已在其它槽
  自动清空该槽（下拉回落「无」、列隐藏），并在 `#compareHint` 显示 2.2s 琥珀色提示；
- 联动：主城市（右上角下拉/对比行/事件卡片）切换 → `renderAll` 检测 `switched` →
  3 个下拉全部复位「无」并收起全部对比列；点刷新按钮（同一城市）→ 已选对比槽保留
  并重渲染；事件委托用 `change` 事件挂在 `#app` 上（键盘上下键改选同样生效，
  且空态恢复后委托天然存活）；
- ≤560px 窄屏 Flex 改为单列（`flex-direction: column`）上下堆叠，并以 `#page-index .index-cols .index-col { width: 100%; max-width: none; flex: 0 0 auto }` 覆盖 cols-N 的百分比宽度（每列恒占满整行），下拉可换行。

### 气象事件页与页面内联动（全部在 app.js 中）

`app.js` 在本次补全中直接承接事件页、弧形时间轴与对比页联动（不再有 index.html 内联脚本）：

- 多页切换统一收敛为 `switchTab(tabId)`（`PAGE_NAMES` 五页：live/chart/index/compare/events），
  负责 Tab 高亮 + aria 同步 + `.app-page.active` 显隐 + 滚动条归位；切到「图表」时按实测宽度
  重绘趋势折线，切回「实况」时重算弧形时间轴坐标（隐藏期间容器宽度为 0）。刷新按钮与城市下拉
  位于 `#app` 之外的顶栏，不受页面切换影响；
- 对比页：`renderCompare` 为每行输出 `data-index` + `tabindex`/`role`/`aria-label`，
  点击 / Enter / 空格 → `renderAll(index)` 切换全站城市数据 → `switchTab("chart")` 跳转图表页；
  旧的「展开全部」按钮与折叠逻辑（`#compareToggle`、`.hidden` 折叠类）已彻底移除；
- 事件页：`renderEvents(currentCityName)` 读取 `window.WEATHER_EVENTS`（由 `fetch_weather.py`
  规则引擎按各城实况生成，每城 1-2 条：WMO ≥ 71 降雪 / ≥ 61 降雨 / 风速 > 20km/h 大风 /
  > 35℃ 或 < -15℃ 气温 / 晴朗 info 提示，兜底保证每城至少 1 条），先用稳定 `sort` 把
  `city === 当前城市` 的事件强制置顶，再按 6 个分类芯片（全部/降雪/降雨/大风/气温/晴好）
  过滤渲染并同步计数；卡片按 `level` 着色（danger → 红边 sev-2 / warning → 琥珀边 sev-1 /
  info → 蓝边 sev-0），当前城市卡片带「当前城市」角标；
- 城市切换联动：`renderAll(index)` 末尾统一调用 `renderEvents(DATA[index].name)`——
  无论从城市下拉、对比行还是事件卡片切换城市，事件流都会立刻以该城置顶；
  点击非当前城市的事件卡片 → `selectCityByName` 切换该城数据（留在事件页），
  卡内「查看该城实况」按钮 → 切换城市并 `switchTab("live")` 跳转实况页；
- 联动事件委托（`bindPageDelegation`）挂在 `#app` 上且只绑定一次——`renderEmpty`/恢复骨架
  只会替换 `#app` 的子节点，委托因此天然存活；事件卡 `tabindex=0`，Enter / 空格等价点击
  （卡内按钮交给原生键盘激活，不重复处理）。

### 主题切换（右上角按钮）

- **深色主题**：默认，近黑背景 `#0b0e13` + 蓝色强调色 `#4da3ff`，贴近 MSN 夜间配色；
- **浅色主题**：暖调米白背景 `#f2ebdd` + 白色卡片 + 深蓝强调色，贴近 MSN 日间配色；
- 两套配色全部通过 `html[data-theme="dark"|"light"]` 上的 CSS 自定义属性驱动
  （`:root` 即深色默认值，`[data-theme="light"]` 覆盖背景色 `--bg`、文字色 `--text`
  等全套变量），切换只改一个 attribute；选择写入 `localStorage`（key：`weathermsn-theme`），
  下次打开自动恢复，读取失败时回退深色主题；
- **全局平滑过渡（无遮罩）**：style.css 最上方对 `html, body, .app-page, .card,
  .hero-panel, .topbar` 统一声明 `transition: background-color 0.8s ease, color 0.8s ease,
  border-color 0.8s ease !important`（另保留 transform/box-shadow 维持卡片 hover 手感）。
  点击 `#themeToggle` 仅翻转 `data-theme`，颜色由浏览器原生插值渐变——不过渡
  opacity/filter（避免整层重绘掉帧闪屏），无全屏黑场遮罩、无计时器，连点安全；
  `prefers-reduced-motion` 下全局过渡关闭、瞬时切换。

### 自定义城市下拉（替代原生 select）

顶栏右侧用毛玻璃自定义下拉取代原生 `<select>`：触发器 `#selectTrigger`（`role="combobox"`）+
菜单 `#selectOptions`（`role="listbox"`，选项由 JS 按拼音排序动态生成）。触发器与菜单均
`backdrop-filter: blur(20px)` + 半透明底色；菜单 `transform-origin: top`，展开时从顶部滑出 + 缩放
（`translateY(-8px) scale(0.96)` → 归位），选项 hover/选中高亮，自带主题化滚动条。
支持键盘（Enter/Space 展开、方向键移动、Esc/Tab 关闭）、点击外部关闭、`aria-expanded`/`aria-selected`
同步；选中后触发器文本与渲染城市保持一致。数据为空时整体置灰禁用（`body.is-empty`）。

### 昼夜/城市切换的天空过渡

全屏黑场遮罩 `.theme-transition-mask` 已彻底移除（HTML 节点、CSS 规则、JS 计时器全部删除）。
城市切换导致昼夜翻转时，仅由 `.sky-grad` 的 `transition: background 1s ease` 与
太阳/月亮 opacity 交叉淡入淡出自然衔接；主题（深色/浅色）切换则走上述全局 0.8s
颜色过渡——两条路径都不再做任何全屏遮罩动画，从根源上消除掉帧与闪屏。

### 动态气象背景（#sky-bg）

首页大背景是一层固定在所有内容下方的纯 CSS 天空，随**当前城市的天气与昼夜**变化，
不引入任何图片、动画库或外部依赖：

- **七种天气分类**：`current.weatherCode`（WMO 4677）在 `app.js` 的 `SKY_MAP` 中归为
  `clear / partly / cloudy / fog / rain / snow / thunder` 七类，映射不到时回退 `partly`；
- **昼夜判定**：用 `daily.sunrise[0]` / `daily.sunset[0]` 与本地时间比较；
  日出日落缺失时回退本地 6:00–18:00 判昼；
- **图层结构**（全部 `position: fixed` + `pointer-events: none`，位于卡片之下）：
  渐变底色 → 星星（JS 生成 ≤60 颗，错峰闪烁，仅夜间）→ 太阳/月亮 → 2~5 层云
  → 雾（3 层低透明度渐层，**无任何模糊滤镜**）→ 降水（雨丝/雪粒子，2 层）
  → 雷电闪光（scrim/暗角层保留类名但已停用，文字对比度改由毛玻璃卡片承担）；
- **实现方式**：JS 只给 `<body>` 加/删 `is-day / is-night` 与 `sky-*` 天气类，
  所有视觉由 CSS 变量与类选择器承接；太阳/月亮沿天球弧线定位（`--sun-x/--sun-y` 等内联变量），
  昼夜切换时通过 1.2s transition 平滑移动；
  - **昼夜互斥**：`is-day` 时月亮隐藏、`is-night` 时太阳隐藏，交叉淡入淡出，永远只有一个可见；
  - **降水灰天**：WMO 代码 ≥ 51（雨/雪/雷）时给 `<body>` 加 `is-precip` + `sky-overcast`，
    并**强制移除** `is-day` / `is-night`——降水天气没有昼夜之分，天空变为灰蒙蒙阴天，
    日月星星全部熄灭（`--sun/--moon/--stars-opacity: 0`），雨丝/雪粒子/雷电动画层
    仍由 `sky-rain / sky-snow / sky-thunder` 显隐；非降水时才按日出日落挂昼夜类；
    降水层 `.sky-precip` 带 `filter: blur(1px)` 景深，雨丝用 repeating-linear-gradient 微倾斜；
  - **月亮柔光**：多层 radial-gradient 月面 + 三层递进 box-shadow 光晕（36px/96px/200px，
    透明度 .42→.18→.08）+ 内亮外暗 inset 球体感 + `::after` 三个极淡环形山暗斑，全部 CSS 绘制；
  - **云随风速**：`applyWind(city)` 把 `current.windSpeed` 映射为
    `--cloud-duration = clamp(40s, 180s − 风速×2.2, 180s)`，风速越大云漂移越快，每朵云 `--delay` 错开；
  - **雾天清晰**：雾效只用多层低透明度 radial-gradient（每层 opacity ≤ 0.18，共 3 层）缓慢横移；
    页面级容器（body / #sky-bg / main）不使用 `filter: blur()` 与 `backdrop-filter: blur()`，
    模糊只发生在卡片自身的 backdrop-filter（含 .hero-panel），雾天全页清晰可交互；
  - **雪粒子特效**：雪天由 `createSnow(count)` 在两层 `.sky-precip`（p1 近 / p2 远）中动态生成
    `<i class="snow-particle">`，每片带随机内联变量 `--x`(0-100vw) / `--delay`(0-5s) /
    `--duration` / `--drift`(横向风偏) / `--size`，`@keyframes snowFall` 只动 transform+opacity
    （translate3d 从 -10vh 一路落到 110vh，backward 填充避免开场在角落堆积）；
    雪量分级 WMO 71 小雪 30 颗 / 73 中雪 60 颗 / ≥75 大雪暴雪 150 颗，随等级加快下落、
    加大风偏与粒径；40% 粒子进远层（更小更慢更模糊），60% 进近层（更大更快），拉开前后景深；
    雪天容器复位为与视口对齐、不整体倾斜、不整层模糊（雨丝伪元素不受影响），雨雪互不干扰；
    非雪天清空全部粒子；reduced-motion 下粒子隐藏；
- **性能约束**：循环动画只使用 `transform` 与 `opacity`；雾/云图层合计 ≤ 10 个；
  雨丝用 repeating-linear-gradient 条纹（零 DOM），雪粒子数量按雪量分档封顶（30/60/150 个 `<i>`）；
  `prefers-reduced-motion` 时全部动画与过渡停止；
- **联动范围**：背景只随**城市切换**重算（`applySkyBackground(city)`），
  与 Hero/看板 fadeIn 同步过渡；卡片轮播、标签切换不影响背景。

### 交互约定

- **多页切换**：顶栏 5 个 Tab（实况/图表/指数/对比/气象事件）切换 `.app-page.active`，同一时刻仅一个面板可见，
  切换播放 `slideUpFade` 上浮淡入并回到页首；切到「图表」时按当前实测宽度重绘趋势折线（隐藏面板宽度为 0，
  不能预先渲染），窗口 resize 也仅在图表面板激活时重绘；
- **城市切换**：只更换「当前渲染的数据源对象」，Hero/看板/图表全量重绘并 fadeIn 联动，不刷新页面；
  动态天空同步切换到该城市的天气与昼夜；**指数页 3 个对比下拉随之复位「无」并收起全部对比列**；
- **城市排序**：下拉框与城市对比按中文拼音排序（`Intl.Collator("zh-Hans-CN", { sensitivity: "base" })`），
  34 城中阿勒泰排第一、郑州最后；默认选中「北京」，找不到时回退第一项；
- **标签/滚动解耦**：逐小时指标标签是「视图偏好」，城市切换后保留用户所选标签；
  横向滚动位置属于卡片内部状态，城市切换时重置回起点；页面**无任何自动轮播**，
  标签与滚动全部由用户手动控制；
- **逐小时点击居中**：事件委托在 `#hourlyTrack` 上监听 `.hourly-col` 点击——`.now` 高亮全部移除后
  加到被点列上（选中列玻璃底 + 底部强调线，未选中列降透明度）；`.hourly-track` 设
  `position: relative`（成为 offsetParent）后，滚动目标 =
  `col.offsetLeft − track.clientWidth/2 + col.clientWidth/2`（列中心对准轨道中心），
  钳制到 `[0, scrollWidth − clientWidth]`：首列回 0、末列贴最右，其余
  `scrollTo({ behavior: smooth })` 丝滑居中；
  `renderHourly` 每次重渲染后第 0 列带 `.now` 且轨道瞬时归零（`behavior:"auto"` 避免城市切换时
  出现复位动画）；reduced-motion 下居中改为瞬时跳转；
- **缺失值纪律**：所有数值统一 `value ?? "—"` 渲染，页面保证不出现 `undefined`/`NaN`/`null` 字样；
- **滚动渐显**：看板卡片带 `data-reveal`，IntersectionObserver（threshold 0.15）进入视口时
  按同组 `--i` 错峰（90ms/张）播放 0.9s 上浮淡入动画，reduced-motion 时直接显示；
- **卡片流光**：卡片默认三段极浅玻璃渐变 + 1px 半透明边框 + `backdrop-filter: blur(14px) saturate(1.15)`；
  hover 时抬升 3px + 柔和投影 + conic-gradient 描边 8s 旋转（默认透明），reduced-motion 时旋转停止；
- **Footer 时效**：显示「N 座城市 · 数据更新于 YYYY-MM-DD HH:MM:SS」（取自 `WEATHER_META.generated_at_local`）；
  距 `generated_at` 超过 6 小时追加黄色「数据较旧，建议更新」，
  超过 24 小时追加红色「数据已过期，请重新运行 fetch_weather.py」；
  Footer 只存在于事件页底部（`margin-top: 40px` + 1px 主题化顶部分隔线，无 fixed 定位/背景），
  切到其它页面底部保持干净；
- **实时刷新（手动）**：点右上角刷新按钮 → 图标旋转 1.6s + 按钮禁用 → 对全部 100 城并发发起
  2×100 个 Open-Meteo 请求（forecast + air-quality）→ 组装成与 `data.js` 完全相同的结构
  （能见度 ÷1000 转 km、风向角度转中文八方位、WMO 代码转中文天气）→
  更新 `window.WEATHER_DATA / WEATHER_META`（`source: "Open-Meteo（前端实时）"`）并 `bootstrapData()`
  保留当前城市重绘；任一请求失败则整体放弃、保留旧数据并弹窗提示
  「浏览器安全策略限制了直接双击打开的跨域请求，请使用 VS Code Live Server 运行，或运行 Python 爬虫更新本地数据」；
- **自动静默刷新（打开页面 1 秒后）**：`init()` 在首屏本地数据渲染完毕后 `setTimeout(autoSilentRefresh, 1000)`，
  复用同一套 `fetchLiveAll()` 抓取逻辑；与手动刷新不同——**全程静默**：`try...catch` 包裹同步异常、
  `Promise.catch` 吞掉异步失败（双击 `file://` 打开时的跨域报错、断网、接口限流等），**绝不弹窗、绝不在 UI 报错**，
  继续用本地 `data.js` 快照；只有全部城市抓取成功才覆盖全局变量并 `bootstrapData()` 重绘，
  同时 `console.log('自动刷新成功')` 便于答辩时在控制台观察；
- WMO 天气代码 → 中文映射表为 JS 常量，覆盖全部主要代码，映射不到回退「未知」；
- 页面无任何「点击切换」「数据说明」类操作提示文案，唯一来源声明在 Footer。

---

## 六、文件清单

| 文件 | 说明 |
| --- | --- |
| `index.html` | 页面骨架（吸顶导航 + 5 视图 Tab / 5 个 .app-page 面板 / 分栏 Hero（含「当前」标签 + hero-main 内部右上留白处悬浮大图标 #heroBigIcon，紧贴温度行之后）+ 天空视窗 + 弧形时间轴 / 自定义城市下拉 / 指数页 3 个对比下拉与四列骨架（当前城市 + 3 对比槽，每列顶部 compare-city-title 标题，城市名由 JS 写入）/ Footer 挂于事件页底部） |
| `style.css` | MSN 双主题视觉规范：顶部全局主题过渡（background-color/color/border-color 0.8s，无遮罩）、毛玻璃卡片与下拉、低眩光边框、暗/浅两套 CSS 变量（:root 深色默认 + [data-theme="light"] 覆盖）、动态天空图层、实况分栏 Hero（.hero-main relative 锚点 + .hero-weather-icon absolute top:0/right:0 悬浮 + #heroBigIcon width/height 140px !important 强制锁死、svg 100% !important 填满居中 + @keyframes floatIcon 3.5s ±12px 浮动，窄桌面 1081–1600px 双栏改 1fr:1fr 容纳固定大图标，reduced-motion 停止）+ 弧形时间轴（图标 0.5s 缓动）+ .current-tag 胶囊、指数页 Flex 弹性列容器（.index-cols display:flex justify-content:center align-items:flex-start gap:20px max-width:1400px margin:0 auto + #page-index .layout max-width:1400px + .index-col min-width:0/overflow:hidden/transition width·flex 0.4s，cols-1/2/3/4 按同屏城市数分配 60%/50%/33%/25% 宽度不换行）+ .is-comparing-full 四城满列紧凑卡片（16px 内边距）与列标题、逐小时选中态与轨道定位（offsetParent）、雪粒子 .snow-particle + @keyframes snowFall（景深分层 / 随风漂移 / reduced-motion 隐藏）、事件卡片流、多页切换动画、响应式（≤560px 指数单列堆叠每列 100% + #heroBigIcon 80px !important）；全文件无任何 text-shadow |
| `app.js` | 全部渲染逻辑：WMO 映射、SVG 图标、图表、9 标签切换、多页 Tab（switchTab 五页）、自定义下拉、主题切换（仅翻转 data-theme，全局 0.8s 颜色过渡）、动态天空状态（is-precip/sky-overcast/昼夜，天体弧线 skyArcX 实测 hero 右缘自适应起算）、createSnow 雪粒子分级生成（WMO 71/73/≥75 → 30/60/150 颗 + p1/p2 双层景深 + 随机内联变量）、弧形时间轴（updateArc 24 小时循环）、事件页渲染（renderEvents 读取 WEATHER_EVENTS + 当前城市置顶 + 卡片点击切换城市）、指数页四城同屏对比（renderAqi/renderUv/renderMetrics/renderTips 带 targetContainer 参数 + applyCompareSlot/updateCompareSlot/updateIndexCols（重复自动清空 + 2.2s 提示 + is-comparing-full 满列标记 + cols-1/2/3/4 宽度类）/populateCompareOptions + titleCurrent/titleCompareN 标题联动）、Hero「当前」标签与大图标注入（wmoIcon 复用 ICONS，SVG 仅 viewBox+fill/stroke 无内联 width，尺寸由 CSS 锁死 140px）+ fitHeroTemp 按面板宽度自适应温度字号（固定大图标绝不遮字，城市切换/resize/切回实况页重算）、逐小时点击居中（offsetLeft 公式 + [0,maxScroll] 钳制）、对比行联动跳转图表、刷新按钮实时抓取 + 打开 1 秒后 autoSilentRefresh 自动静默刷新（成功 console.log('自动刷新成功')、跨域失败静默吞掉，中文注释） |
| `data.js` | 数据快照（脚本生成，前端只读）：`window.WEATHER_DATA` + `window.WEATHER_EVENTS`（规则引擎事件）+ `window.WEATHER_META` |
| `weather.json` | 同一份城市数据的标准 JSON（调试用；事件仅写入 data.js） |
| `fetch_weather.py` | 数据管线：3 端点 + 重试 + 单位换算 + 气象事件规则引擎（每城 1-2 条：降雪/降雨/大风/极端气温/晴好提示）+ 摘要统计（中文注释） |
| `city_codes.json` | 100 座中国主要城市硬编码经纬度（直辖市 / 省会 / 地级市 / 热门旅游城市，覆盖华北·东北·华东·华中·华南·西南·西北；格式 `[{"city","lat","lon"}]`，缺坐标时可走地理编码兜底）。覆盖此文件后运行 `python fetch_weather.py` 即自动抓取并生成新的 `data.js` / `weather.json` |

---

## 七、验收自查清单

- [x] 双击 `index.html`，断网状态下完整渲染，无控制台报错
- [x] 页面所有数值与 `data.js` 字段一一对应
- [x] 缺失字段显示 `—`，全页无 `undefined`/`NaN`/`null` 字样
- [x] 城市切换时 Hero/看板/趋势折线同步 fadeIn，当前指标标签保留、滚动位置归零
- [x] 5 个视图 Tab（实况/图表/指数/对比/气象事件）切换丝滑（slideUpFade 0.6s），同一时刻仅一个 .app-page 可见，切到图表按实测宽度重绘趋势折线
- [x] 实况页 1fr:2fr 分栏（min-height 85vh，gap/padding 40px）：左 1/3 .hero-panel 毛玻璃（blur 24px / 圆角 32px / hover 提亮 + 内发光），温度 clamp(120px,15vw,200px)，体感/日出/日落 32px/700 纯白（浅色纯黑），右 2/3 纯留白天空视窗
- [x] 弧形时间轴：SVG 微凸弧 2px 半透明线 + CSS 绘制日/月/云图标按本地时刻 00:00→24:00 全天循环沿弧定位（app.js updateArc，0.5s 缓动），渐变进度描边 + 凌晨/午夜端点胶囊 + 「距日出/日落 X 小时 Y 分」（降水天「降水进行中」），首屏完整可见，弧线配色随昼夜/阴天切换
- [x] 对比页全宽 max 1200px 居中，34 城全部展示（展开按钮与折叠逻辑已彻底移除），行 hover rgba(255,255,255,0.1) + pointer，点击/Enter/空格选中该城并跳转「图表」页
- [x] 气象事件页：`window.WEATHER_EVENTS`（fetch_weather.py 规则引擎按各城实况生成，每城 1-2 条）+ 当前城市事件稳定排序置顶 + danger 红/warning 琥珀/info 蓝着色 + 6 个筛选 chip（实时计数），卡片错峰入场，点击非当前城市卡片切换该城并置顶，「查看该城实况」直达实况页；全部由 app.js 承接（renderEvents / bindPageDelegation）
- [x] 自定义毛玻璃城市下拉（blur 20px + transform-origin:top 滑出缩放）替代原生 select，支持键盘/点击外部关闭/aria 同步
- [x] 昼夜/主题切换无全屏遮罩：.theme-transition-mask 已彻底删除（HTML/CSS/JS），城市昼夜翻转走天空渐变 1s + 日月 opacity 过渡，主题切换走全局 0.8s 颜色过渡
- [x] 降水天气（WMO ≥ 51）强制移除 is-day/is-night，改挂 is-precip + sky-overcast 灰蒙蒙阴天，日月星星熄灭，降水层 blur(1px) 景深、雨丝微倾斜、雪粒子分级飘落
- [x] 看板含全部 8 个 Widget（逐小时 / 7 天 / 指标矩阵 / AQI 圆环 / UV 圆环 / 生活指数 / 趋势折线 / 城市对比全量展示）
- [x] 逐小时 9 个指标标签（概览/降水/风速/湿度/云量/气压/紫外线/可见度/体感温度）手动切换，数值与 `data.js` 逐项一致
- [x] 逐小时点击居中：点击任意列 `.now` 高亮转移 + 目标 = `offsetLeft − clientWidth/2 + col.clientWidth/2` 钳制 [0, maxScroll]（smooth 平滑居中）；首列回 0、末列贴 maxScroll；每次重渲染第 0 列恢复高亮、轨道归零；选中列玻璃底 + 底部强调线，未选中列降透明度；reduced-motion 瞬时跳转
- [x] 天空弧线 X 轴 40vw 起算（40~92vw）：太阳/月亮抛物线完全落在右 2/3 天空视窗内，不被左侧 hero 面板遮挡；Y 轴 18~52vh 不变，1.2s 过渡平滑
- [x] Footer 已迁入事件页（`#page-events` 内、事件列表下方）：margin-top 40px + 1px 主题化顶部分隔线，无 fixed/背景，仅在事件页显示，其它页面底部干净
- [x] 指数页四城同屏对比：3 个并列下拉（compareCity1/2/3，首项「无（不展示）」、选项排除当前主城市）；外层 `.index-cols` 为 **Flex 弹性布局** `display:flex; gap:20px; align-items:stretch`，每列 `.index-col { flex:1 1 0; min-width:0; overflow:hidden }`——可见列动态均分全宽（2 城各 50%、3 城各 33%、4 城各 25%），隐藏列不占位、绝不换行也不留右侧空白（旧版强制四列 Grid 在 2 城时右侧空半屏已修复）；三槽全选加 `.is-comparing-full` 卡片内边距才收紧 16px（污染物/生活指数双列网格间距同步收紧），2/3 城宽列保持常规内边距；每列独立容器 `#indexCompare1/2/3` 默认 `display:none`，与左列当前城市节点完全隔离
- [x] Flex 动态宽度实测（1280×720 桌面视口，872px 容器）：1 对比→2 列各 426px、2 对比→3 列各 277px、3 对比→4 列各 203px（列宽差 ≤2px）、四列 rect.top 齐平（差 ≤1px）单排不换行、水平位置严格递增、gap 恰 20px、align-items:stretch、填满全宽（总宽=容器宽）、零水平溢出；满列 padding 恰 16px、取消一槽回宽列且紧凑档解除；隔离子项依旧成立（左列 174、三列 44/151/152 与各城 usAqi 逐一相等），槽间重复/当前城市重复仍自动清空 + 2.2s 提示
- [x] 四城对比渲染隔离实测：三槽三城时各列 AQI 圆环与各自城市 usAqi 逐一相等（44/151/152），左列保持当前城市 174 零串扰，无一处对比数据渲染进当前城市面板；渲染函数经容器作用域前缀匹配选择器（`#aqiBody, [id^='aqiBody-compare']` 等 4 组）定向写各自列
- [x] 四城对比联动：列标题 `#titleCompareN` 动态 = 所选城市名（24px 粗体居中 + 2px 分隔线保留）；与当前城市重复或槽间重复 → 自动清空该下拉 + `#compareHint` 2.2s 提示（「当前城市已在左侧展示…」/「该城市已在对比槽 N 中…」）；主城市切换三槽全复位「无」、刷新同一城市对比槽保留；≤560px 强制单列堆叠
- [x] Hero「当前」标识：`#heroCity` 渲染为「城市名 + `<span class="current-tag">当前</span>`」（城市名经 `esc()` 转义），胶囊 14px / rgba(255,255,255,0.2) / 圆角 12px / 左边距 10px，浅色主题换深色半透明底
- [x] Hero 动态大图标（hero-main 内 absolute 悬浮 + fitHeroIcon 自适应，绝不遮挡文字）：`#heroBigIcon` 移入 `.hero-main`（relative 锚点）紧贴温度行后，`position:absolute; top:10%; right:10%; z-index:1; opacity:0.85; pointer-events:none`，基准 140×140、svg 100% 填满；`fitHeroIcon()` 实测温度数字/°/「当前」标签 inline 墨水右缘 + 摘要行顶缘，按 `min(基准, 横向留白, 纵向留白)` 收缩尺寸位置（留白 <56px 退到温度行上方右上角），城市切换/resize/切回实况页重算；**32/32 探针全过、零控制台错误**：1280 全 24 城 + 1440 全 24 城图标矩形与温度/城市名/摘要矩形零相交（1280 图标 70–140px 随温度位数自适应、1920 恒 140px、1081 窄桌面 67px、移动 390 80px、320 极窄 58px）；窄桌面 1081–1600px 温度收为 clamp(92px,8.5vw,150px) 腾留白；按 WMO 注入 ICONS（切换阿勒泰中雪 → 雪图标 #dbe7ff 联动、映射不到回退 ICONS.cloud）；`floatIcon` 3.5s ease-in-out ±12px 浮动；reduced-motion 停浮动但图标保留
- [x] 逐小时居中滑动实测：`.hourly-track` 为 offsetParent（position:relative），点中间列 scrollLeft 与公式逐像素一致（494=494），点首列回 0、点末列贴 maxScroll（1248），被点列中心与轨道中心对齐（误差 ≤2px）
- [x] 雪粒子特效实测：WMO 73 中雪恰 60 颗（近层 36 + 远层 24），--x/--delay/--duration/--drift/--size 全部随机且在分档范围内；粒子动画真实运行（0.7s 下落 85px、横向漂移 −7.6px）；雪天雨丝伪元素层为空、容器不倾斜不整层模糊；切换非降水城粒子清零；雨城雨丝渐变保留；reduced-motion 隐藏
- [x] 右上角深色/浅色主题手动切换：点击仅翻转 html[data-theme]，html/body/.app-page/.card/.hero-panel/.topbar 全局 background-color/color/border-color 0.8s 原生渐变（不过渡 opacity/filter），选择写入 localStorage，刷新后保持
- [x] 动态天空：weatherCode 七分类（clear/partly/cloudy/fog/rain/snow/thunder），映射不到回退 partly
- [x] 动态天空：日出日落（缺失回退 6:00–18:00）判定昼夜，`is-day`/`is-night` 互斥——太阳/月亮永远只有一个可见
- [x] 动态天空：星空/云/雨/雪/雾/雷电各层随天气类显隐；无框天空（scrim/暗角已停用），
      全站已彻底移除 text-shadow，文字对比度由毛玻璃卡片底色（暗/浅主题各自的黑/白玻璃）与主题化顶栏保证
- [x] 动态天空：太阳带内发光（`inset 0 0 20px #fff`）叠加四层外光晕，z-index 位于云层与内容之间
- [x] 刷新按钮真实抓取：并发 2×34 请求约 3 秒完成，重绘后保留当前城市、Footer 更新为当前时间、来源标注「前端实时」；失败时保留旧数据并弹窗说明
- [x] 动态天空：仅城市切换触发，与轮播/标签解耦；循环动画仅 transform/opacity，雾云层 ≤ 10，reduced-motion 全停
- [x] 月亮：多层径向渐变月面 + 三层递进光晕（36/96/200px）+ 环形山暗斑，纯 CSS 无图片
- [x] 云层漂移速度随风速变化（--cloud-duration 40–180s，青岛 127s vs 广州 167s 可辨）
- [x] 星空：夜间 JS 生成 50 颗 .star，--i 递增 + 随机 --s，2.6s 闪烁按 0.35s 错峰，白天整体隐藏
- [x] 雾天（阿勒泰 能见度 0.3km）：全页无 blur 滤镜，文字清晰、卡片可交互，雾层仅低透明度渐层
- [x] 城市下拉按拼音排序（阿勒泰第一、郑州最后），默认选中北京，自定义触发器文本与渲染城市一致
- [x] 34 城覆盖：新增苏州/无锡/宁波/佛山/东莞/沈阳/大连/福州/泉州/南昌/贵阳/太原/石家庄，city_codes.json 与 app.js CITY_COORDS 坐标一致，实时刷新按 CITY_COORDS 全集抓取
- [x] Footer 时效：>6h 黄色「数据较旧，建议更新」，>24h 红色「数据已过期，请重新运行 fetch_weather.py」
- [x] 各面板毛玻璃卡片居中布局；[data-reveal] 进入视口错峰渐显（跨隐藏面板生效），reduced-motion 直接显示
- [x] 卡片 hover 抬升 3px + conic 流光描边（默认透明，hover 0.9，8s 旋转）
- [x] WEATHER_META 含 generated_at/generated_at_local/city_count/source，每城带 observed_at
- [x] 页面无自动轮播，逐小时卡片仅由箭头/手势/点击居中控制
- [x] 趋势折线有描边生长动画，Tooltip 数值带单位
- [x] 能见度 km、气压 hPa、风速 km/h、温度 °C
- [x] Footer 数据来源声明 + 小字数据更新时间
- [x] 管线串行 + 城市间延时 + 失败重试 + 单城失败不中断
- [x] 全部端点无 API Key，请求头含合理 User-Agent
