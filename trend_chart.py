# -*- coding: utf-8 -*-
"""
纯 Kivy Canvas 原生绘制的多指标复查趋势折线图组件
（零第三方绘图库依赖，保证 Android Buildozer 打包体积小且编译稳定）

支持：
- 双序列对比折线（如：质谱 17-OHP vs 常规 17-OHP、骨龄 vs 实际年龄）
- 目标参考区间浅绿色背景带（如清晨 17-OHP 6～36 nmol/L、儿童药量 10～15 mg/m²）
- 自动坐标轴刻度、数据圆点数值标注与日期横轴抽样防重叠
"""

from typing import Dict, List, Optional, Tuple
from kivy.core.text import Label as CoreLabel
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.widget import Widget

from clinical_core import parse_optional_float


# 预设可切换的趋势图指标配置
TREND_METRICS: Dict[str, dict] = {
    "ohp17": {
        "title": "17-OHP 趋势 (nmol/L)",
        "target_band": (6.0, 36.0),
        "target_label": "清晨目标带 6~36",
        "series": [
            {"key": "ohp17_ms_nmol", "name": "质谱 17-OHP", "color": (0.145, 0.388, 0.922, 1)},   # 医疗蓝 #2563EB
            {"key": "ohp17_conv_nmol", "name": "常规 17-OHP", "color": (0.918, 0.345, 0.047, 1)}, # 橙色 #EA580C
        ],
    },
    "ad": {
        "title": "雄烯二酮 趋势 (ng/mL)",
        "target_band": None,
        "series": [
            {"key": "ad_ng_ml", "name": "雄烯二酮 (AD)", "color": (0.059, 0.463, 0.431, 1)},       # 青绿 #0F766E
        ],
    },
    "bone_age": {
        "title": "骨龄 vs 实际年龄 (岁)",
        "target_band": None,
        "series": [
            {"key": "bone_age_yr", "name": "骨龄", "color": (0.863, 0.149, 0.149, 1)},            # 红色 #DC2626
            {"key": "age_years_num", "name": "实际年龄", "color": (0.145, 0.388, 0.922, 1)},      # 蓝色 #2563EB
        ],
    },
    "hc_dose": {
        "title": "实际氢化可的松剂量 (mg/m²/天)",
        "target_band": (10.0, 15.0),
        "target_label": "儿童参考带 10~15",
        "series": [
            {"key": "hc_per_m2_num", "name": "折算剂量 mg/m²", "color": (0.486, 0.227, 0.929, 1)}, # 紫色 #7C3AED
        ],
    },
    "height_bmi": {
        "title": "身高 (cm) 增长趋势",
        "target_band": None,
        "series": [
            {"key": "height_cm", "name": "身高 (cm)", "color": (0.086, 0.639, 0.290, 1)},         # 绿色 #16A34A
        ],
    },
    "bmi": {
        "title": "BMI (kg/m²) 趋势",
        "target_band": None,
        "series": [
            {"key": "bmi_num", "name": "BMI", "color": (0.024, 0.580, 0.635, 1)},                 # 蓝绿 #0694A2
        ],
    },
    "renin": {
        "title": "肾素浓度 趋势",
        "target_band": None,
        "series": [
            {"key": "renin_val", "name": "肾素浓度", "color": (0.851, 0.467, 0.024, 1)},          # 琥珀 #D97706
        ],
    },
    "electrolyte": {
        "title": "血钾 K+ (mmol/L) 趋势",
        "target_band": (3.5, 5.5),
        "target_label": "正常带 3.5~5.5",
        "series": [
            {"key": "k_mmol", "name": "血钾 K+", "color": (0.725, 0.110, 0.110, 1)},
        ],
    },
}


class TrendChartWidget(Widget):
    """原生 Kivy Canvas 趋势折线图"""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.records: List[dict] = []
        self.metric_key: str = "ohp17"
        self.bind(pos=self._redraw, size=self._redraw)

    def set_data(self, records: List[dict], metric_key: Optional[str] = None):
        self.records = records or []
        if metric_key and metric_key in TREND_METRICS:
            self.metric_key = metric_key
        self._redraw()

    def set_metric(self, metric_key: str):
        if metric_key in TREND_METRICS:
            self.metric_key = metric_key
            self._redraw()

    @staticmethod
    def _make_text_texture(text: str, font_size_px: float, color=(0.2, 0.25, 0.33, 1)):
        lbl = CoreLabel(text=text, font_size=font_size_px, color=color)
        lbl.refresh()
        return lbl.texture

    @staticmethod
    def _short_date(date_str: str) -> str:
        s = (date_str or "").strip()
        if len(s) >= 10 and s[4] == "-":
            # YYYY-MM-DD -> YY/MM/DD
            return f"{s[2:4]}/{s[5:7]}/{s[8:10]}"
        return s[:8] if s else "-"

    def _redraw(self, *_):
        self.canvas.clear()
        if self.width < dp(80) or self.height < dp(80):
            return

        cfg = TREND_METRICS.get(self.metric_key, TREND_METRICS["ohp17"])
        series_defs = cfg["series"]

        with self.canvas:
            # 卡片浅底背景
            Color(0.980, 0.988, 0.996, 1)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(10)] * 4)

            # 标题与图例栏
            title_tex = self._make_text_texture(cfg["title"], sp(12.5), (0.08, 0.15, 0.30, 1))
            Rectangle(
                texture=title_tex,
                pos=(self.x + dp(10), self.top - dp(24)),
                size=title_tex.size,
            )

            # 右上角图例
            legend_right = self.right - dp(10)
            for s_def in reversed(series_defs):
                leg_tex = self._make_text_texture(s_def["name"], sp(10.5), s_def["color"])
                lx = legend_right - leg_tex.width
                ly = self.top - dp(22)
                Rectangle(texture=leg_tex, pos=(lx, ly), size=leg_tex.size)
                Color(*s_def["color"])
                Ellipse(pos=(lx - dp(11), ly + dp(3)), size=(dp(7), dp(7)))
                legend_right = lx - dp(18)

            # 提取具有至少一个序列数值的日期点
            active_dates: List[str] = []
            series_points: List[List[Tuple[int, float]]] = [[] for _ in series_defs]

            for rec in self.records:
                vals = [parse_optional_float(rec.get(sd["key"])) for sd in series_defs]
                if any(v is not None for v in vals):
                    idx = len(active_dates)
                    active_dates.append(rec.get("check_date") or "")
                    for s_i, v in enumerate(vals):
                        if v is not None:
                            series_points[s_i].append((idx, v))

            all_vals = [v for pts in series_points for _, v in pts]
            if not all_vals:
                empty_tex = self._make_text_texture(
                    "暂无该项历史记录，请在「化验评估」页保存数据后查看趋势",
                    sp(12),
                    (0.45, 0.52, 0.62, 1),
                )
                Rectangle(
                    texture=empty_tex,
                    pos=(
                        self.center_x - empty_tex.width / 2.0,
                        self.center_y - empty_tex.height / 2.0,
                    ),
                    size=empty_tex.size,
                )
                return

            # 计算绘图区域坐标
            pad_left = dp(44)
            pad_right = dp(16)
            pad_top = dp(34)
            pad_bottom = dp(28)

            plot_x = self.x + pad_left
            plot_y = self.y + pad_bottom
            plot_w = max(dp(40), self.width - pad_left - pad_right)
            plot_h = max(dp(40), self.height - pad_top - pad_bottom)

            # 计算 Y 轴范围（兼顾目标区间带）
            y_min = min(all_vals)
            y_max = max(all_vals)
            band = cfg.get("target_band")
            if band:
                y_min = min(y_min, band[0])
                y_max = max(y_max, band[1])

            if abs(y_max - y_min) < 1e-6:
                span = max(1.0, abs(y_max) * 0.2)
                y_min -= span
                y_max += span
            else:
                margin = (y_max - y_min) * 0.15
                y_min = max(0.0, y_min - margin) if min(all_vals) >= 0 else (y_min - margin)
                y_max += margin

            def map_y(val: float) -> float:
                return plot_y + ((val - y_min) / (y_max - y_min)) * plot_h

            n_x = len(active_dates)

            def map_x(i: int) -> float:
                if n_x <= 1:
                    return plot_x + plot_w * 0.5
                return plot_x + (i / float(n_x - 1)) * plot_w

            # 绘制目标绿色参考带（如有）
            if band:
                by1 = max(plot_y, min(plot_y + plot_h, map_y(band[0])))
                by2 = max(plot_y, min(plot_y + plot_h, map_y(band[1])))
                if by2 > by1:
                    Color(0.086, 0.639, 0.290, 0.11)
                    Rectangle(pos=(plot_x, by1), size=(plot_w, by2 - by1))
                    if cfg.get("target_label"):
                        b_tex = self._make_text_texture(
                            cfg["target_label"], sp(9.5), (0.06, 0.46, 0.22, 0.85)
                        )
                        Rectangle(
                            texture=b_tex,
                            pos=(plot_x + dp(4), by2 - b_tex.height - dp(2)),
                            size=b_tex.size,
                        )

            # 绘制水平网格线与 Y 轴刻度（4 等分）
            n_ticks = 4
            for t_i in range(n_ticks + 1):
                ratio = t_i / float(n_ticks)
                gy = plot_y + ratio * plot_h
                g_val = y_min + ratio * (y_max - y_min)
                Color(0.85, 0.89, 0.94, 1)
                Line(points=[plot_x, gy, plot_x + plot_w, gy], width=1.0)

                val_str = f"{g_val:.0f}" if (y_max - y_min) >= 12 else f"{g_val:.1f}"
                y_tex = self._make_text_texture(val_str, sp(9.5), (0.40, 0.46, 0.55, 1))
                Rectangle(
                    texture=y_tex,
                    pos=(plot_x - y_tex.width - dp(5), gy - y_tex.height * 0.5),
                    size=y_tex.size,
                )

            # 绘制 X 轴日期标签（最多抽样显示 6 个避免手机横轴重叠）
            step = max(1, (n_x + 5) // 6)
            shown_indices = list(range(0, n_x, step))
            if (n_x - 1) not in shown_indices:
                if len(shown_indices) >= 2 and (n_x - 1 - shown_indices[-1]) < max(1, step // 2):
                    shown_indices[-1] = n_x - 1
                else:
                    shown_indices.append(n_x - 1)

            for idx in shown_indices:
                gx = map_x(idx)
                d_tex = self._make_text_texture(
                    self._short_date(active_dates[idx]), sp(9.5), (0.40, 0.46, 0.55, 1)
                )
                tx = max(self.x + dp(4), min(self.right - d_tex.width - dp(4), gx - d_tex.width * 0.5))
                Rectangle(texture=d_tex, pos=(tx, self.y + dp(6)), size=d_tex.size)

            # 绘制每条折线、圆点与数值标注
            for s_i, pts in enumerate(series_points):
                if not pts:
                    continue
                s_color = series_defs[s_i]["color"]
                coords = []
                for idx, val in pts:
                    coords.extend([map_x(idx), map_y(val)])

                Color(*s_color)
                if len(pts) >= 2:
                    Line(points=coords, width=dp(1.8))

                # 标注抽样策略：点数 <= 8 全部标注数值，点数多时抽样标注防挤占
                label_step = max(1, (len(pts) + 7) // 8)
                for p_pos, (idx, val) in enumerate(pts):
                    px, py = map_x(idx), map_y(val)
                    Color(1, 1, 1, 1)
                    Ellipse(pos=(px - dp(4.5), py - dp(4.5)), size=(dp(9), dp(9)))
                    Color(*s_color)
                    Ellipse(pos=(px - dp(3.2), py - dp(3.2)), size=(dp(6.4), dp(6.4)))

                    if p_pos % label_step == 0 or p_pos == len(pts) - 1:
                        v_txt = f"{val:.1f}" if abs(val) < 100 else f"{val:.0f}"
                        v_tex = self._make_text_texture(v_txt, sp(9.5), s_color)
                        offset_y = dp(5) if (s_i % 2 == 0) else -v_tex.height - dp(4)
                        vy = max(plot_y, min(self.top - dp(32), py + offset_y))
                        vx = max(plot_x, min(self.right - v_tex.width - dp(4), px - v_tex.width * 0.5))
                        Rectangle(texture=v_tex, pos=(vx, vy), size=v_tex.size)
