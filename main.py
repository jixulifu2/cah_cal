# -*- coding: utf-8 -*-
"""
CAH（先天性肾上腺皮质增生症 21-羟化酶缺乏）用药与复查管理助手 - Kivy 移动版

三大核心模块：
1. 【剂量速算】：按身高、体重（Mosteller 体表面积）与年龄发育阶段计算推荐药量与早中晚分次
2. 【化验评估】：录入医院化验单（支持质谱 17-OHP + 常规 17-OHP 双通道、ACTH、雄烯二酮、睾酮、
   身高体重 BMI、骨龄、肾素浓度、血钠血钾、血压及当前服药量），自动判读氢化可的松与氟氢可的松偏高/合适/偏低，并持久化存储
3. 【历史与趋势】：查看双 17-OHP、骨龄 vs 年龄等 8 项核心指标折线趋势图、历次复查对比总表，支持回看编辑与导出 CSV
"""

from datetime import date
import os
from typing import Dict, List, Optional, Tuple

from clinical_core import (
    OHP17_NG_ML_TO_NMOL_L,
    STAGE_CONFIGS,
    calculate_age_years,
    calculate_cah_plan,
    compute_bsa_and_bmi,
    evaluate_lab_sheet,
    format_evaluation_markup,
    format_plan_markup,
    parse_iso_date,
    parse_optional_float,
    validate_inputs,
)
from storage import CAHStorage


VERDICT_SHORT_TEXT = {
    "high": "偏高↑",
    "ok": "合适✓",
    "low": "偏低↓",
    "mixed": "分歧?",
    "insufficient": "-",
}


def build_stored_record(form_data: dict, profile: dict, eval_res: dict, existing_id: Optional[str] = None) -> dict:
    """将表单原始输入与衍生评估指标组装为可存储的标准记录字典（便于趋势图绘制与 CSV 导出）。"""
    m = eval_res["metrics"]
    stage_key = form_data.get("stage_key") or "child"
    stage_label = STAGE_CONFIGS.get(stage_key, STAGE_CONFIGS["child"])["short_label"]
    draw_timing = form_data.get("draw_timing") or "pre_dose"

    sbp = m["sbp"]
    dbp = m["dbp"]
    bp_disp = f"{sbp:.0f}/{dbp:.0f}" if (sbp is not None and dbp is not None) else (f"{sbp or ''}/{dbp or ''}".strip("/"))

    t_val = form_data.get("testo_val", "").strip()
    t_unit = form_data.get("testo_unit") or "nmol/L"
    r_val = form_data.get("renin_val", "").strip()
    r_unit = form_data.get("renin_unit") or "μIU/mL"

    rec = dict(form_data)
    if existing_id:
        rec["id"] = existing_id

    rec.update(
        {
            "stage_label": stage_label,
            "draw_timing_disp": "服早药前" if draw_timing == "pre_dose" else "服药后",
            "age_years_num": round(m["age_years"], 2) if m["age_years"] is not None else None,
            "age_years_disp": f"{m['age_years']:.2f}" if m["age_years"] is not None else "",
            "bsa_num": round(m["bsa"], 3) if m["bsa"] is not None else None,
            "bsa_disp": f"{m['bsa']:.2f}" if m["bsa"] is not None else "",
            "bmi_num": round(m["bmi"], 2) if m["bmi"] is not None else None,
            "bmi_disp": f"{m['bmi']:.1f}" if m["bmi"] is not None else "",
            "hc_total_num": round(m["hc_total_mg"], 2) if m["hc_total_mg"] is not None else None,
            "hc_total_disp": f"{m['hc_total_mg']:g}" if m["hc_total_mg"] is not None else "",
            "hc_per_m2_num": round(m["hc_per_m2"], 2) if m["hc_per_m2"] is not None else None,
            "hc_per_m2_disp": f"{m['hc_per_m2']:.1f}" if m["hc_per_m2"] is not None else "",
            "ohp17_ms_nmol": round(m["ohp_ms_nmol"], 2) if m["ohp_ms_nmol"] is not None else None,
            "ohp17_ms_nmol_disp": f"{m['ohp_ms_nmol']:.1f}" if m["ohp_ms_nmol"] is not None else "",
            "ohp17_conv_nmol": round(m["ohp_conv_nmol"], 2) if m["ohp_conv_nmol"] is not None else None,
            "ohp17_conv_nmol_disp": f"{m['ohp_conv_nmol']:.1f}" if m["ohp_conv_nmol"] is not None else "",
            "testo_disp": f"{t_val} {t_unit}" if t_val else "",
            "renin_disp": f"{r_val} {r_unit}" if r_val else "",
            "bp_disp": bp_disp,
            "hc_verdict": eval_res["hc_verdict"],
            "fc_verdict": eval_res["fc_verdict"],
            "hc_verdict_disp": VERDICT_SHORT_TEXT.get(eval_res["hc_verdict"], "-"),
            "fc_verdict_disp": VERDICT_SHORT_TEXT.get(eval_res["fc_verdict"], "-"),
            "sex": form_data.get("sex") or profile.get("sex") or "female",
            "birth_date": form_data.get("birth_date") or profile.get("birth_date") or "",
        }
    )
    return rec


# ==========================
# Kivy 移动端三页签主程序
# ==========================
def run_app():
    from kivy.app import App
    from kivy.core.text import DEFAULT_FONT, LabelBase
    from kivy.core.window import Window
    from kivy.graphics import Color, Line, RoundedRectangle
    from kivy.metrics import dp, sp
    from kivy.uix.boxlayout import BoxLayout
    from kivy.uix.button import Button
    from kivy.uix.gridlayout import GridLayout
    from kivy.uix.label import Label
    from kivy.uix.screenmanager import NoTransition, Screen, ScreenManager
    from kivy.uix.scrollview import ScrollView
    from kivy.uix.textinput import TextInput
    from kivy.uix.togglebutton import ToggleButton
    from kivy.utils import platform

    from trend_chart import TREND_METRICS, TrendChartWidget

    def configure_chinese_font():
        """注册中文字体（兼容 Android APK 内置 font.ttf 与 Windows/Linux 本地预览）。"""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        candidates = [
            os.path.join(base_dir, "font.ttf"),
            os.path.join(base_dir, "font.ttc"),
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/simsun.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/system/fonts/NotoSansCJK-Regular.ttc",
            "/system/fonts/DroidSansFallback.ttf",
        ]
        for font_path in candidates:
            if os.path.exists(font_path):
                LabelBase.register(
                    DEFAULT_FONT,
                    fn_regular=font_path,
                    fn_bold=font_path,
                    fn_italic=font_path,
                    fn_bolditalic=font_path,
                )
                return font_path
        return None

    configure_chinese_font()

    Window.clearcolor = (0.945, 0.961, 0.976, 1)  # #F1F5F9
    Window.softinput_mode = "below_target"
    if platform not in ("android", "ios"):
        Window.size = (440, 820)

    # ---------- 通用 UI 基础组件 ----------
    class CardBox(BoxLayout):
        def __init__(self, bg_color=(1, 1, 1, 1), border_color=(0.886, 0.910, 0.941, 1), radius=11, **kwargs):
            super().__init__(**kwargs)
            self._radius = [dp(radius)] * 4
            with self.canvas.before:
                Color(*bg_color)
                self._bg_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=self._radius)
                Color(*border_color)
                self._border_line = Line(
                    rounded_rectangle=(self.x, self.y, self.width, self.height, dp(radius)),
                    width=1.0,
                )
            self.bind(pos=self._update_canvas, size=self._update_canvas)

        def _update_canvas(self, *_):
            self._bg_rect.pos = self.pos
            self._bg_rect.size = self.size
            self._border_line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._radius[0])

    class PillToggle(ToggleButton):
        def __init__(
            self,
            value_key: str,
            active_rgba=(0.145, 0.388, 0.922, 1),
            inactive_rgba=(0.945, 0.961, 0.976, 1),
            font_sp=12.5,
            radius=8,
            **kwargs,
        ):
            super().__init__(**kwargs)
            self.value_key = value_key
            self._active_rgba = active_rgba
            self._inactive_rgba = inactive_rgba
            self.background_normal = ""
            self.background_down = ""
            self.background_color = (0, 0, 0, 0)
            self.font_size = sp(font_sp)
            with self.canvas.before:
                self._bg_color = Color(*inactive_rgba)
                self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(radius)] * 4)
            self.bind(pos=self._sync_rect, size=self._sync_rect, state=self._sync_style)
            self._sync_style()

        def _sync_rect(self, *_):
            self._rect.pos = self.pos
            self._rect.size = self.size

        def _sync_style(self, *_):
            if self.state == "down":
                self._bg_color.rgba = self._active_rgba
                self.color = (1, 1, 1, 1)
            else:
                self._bg_color.rgba = self._inactive_rgba
                self.color = (0.200, 0.255, 0.333, 1)

    class ActionBtn(Button):
        def __init__(self, normal_rgba, pressed_rgba, text_rgba=(1, 1, 1, 1), radius=9, **kwargs):
            super().__init__(**kwargs)
            self._normal_rgba = normal_rgba
            self._pressed_rgba = pressed_rgba
            self.background_normal = ""
            self.background_down = ""
            self.background_color = (0, 0, 0, 0)
            self.color = text_rgba
            with self.canvas.before:
                self._bg_color = Color(*normal_rgba)
                self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(radius)] * 4)
            self.bind(pos=self._sync_rect, size=self._sync_rect, state=self._sync_state)

        def _sync_rect(self, *_):
            self._rect.pos = self.pos
            self._rect.size = self.size

        def _sync_state(self, *_):
            self._bg_color.rgba = self._pressed_rgba if self.state == "down" else self._normal_rgba

    def make_input(hint: str, is_float: bool = True, height_dp: float = 38) -> TextInput:
        return TextInput(
            hint_text=hint,
            multiline=False,
            input_filter="float" if is_float else None,
            write_tab=False,
            size_hint_y=None,
            height=dp(height_dp),
            font_size=sp(13.5),
            padding=[dp(8), dp(8), dp(8), dp(6)],
            background_normal="",
            background_active="",
            background_color=(0.957, 0.969, 0.984, 1),
            foreground_color=(0.059, 0.090, 0.165, 1),
            hint_text_color=(0.560, 0.620, 0.700, 1),
            cursor_color=(0.145, 0.388, 0.922, 1),
        )

    def make_left_label(text: str, height_dp: float = 20, font_sp: float = 12.5, markup: bool = True, color=(0.118, 0.161, 0.231, 1)) -> Label:
        lbl = Label(
            text=text,
            markup=markup,
            font_size=sp(font_sp),
            color=color,
            size_hint_y=None,
            height=dp(height_dp),
            halign="left",
            valign="middle",
        )
        lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        return lbl

    # ---------- 主应用 ----------
    class CAHCalculatorApp(App):
        def build(self):
            self.title = "CAH用药与复查助手"
            os.makedirs(self.user_data_dir, exist_ok=True)
            self.storage = CAHStorage(self.user_data_dir)
            self.profile = self.storage.load_profile()
            self.editing_record_id: Optional[str] = None
            self._pending_delete_id: Optional[str] = None

            root = BoxLayout(orientation="vertical", spacing=0)

            # 顶部标题栏
            top_bar = BoxLayout(
                orientation="vertical",
                size_hint_y=None,
                height=dp(48),
                padding=[dp(12), dp(6), dp(12), dp(4)],
            )
            t_lbl = Label(
                text="[b]CAH 用药计算与复查评估助手[/b]",
                markup=True,
                font_size=sp(18),
                color=(0.059, 0.090, 0.165, 1),
                halign="center",
                valign="middle",
            )
            t_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
            top_bar.add_widget(t_lbl)
            root.add_widget(top_bar)

            # 中间页面切换器
            self.sm = ScreenManager(transition=NoTransition())
            self.sm.add_widget(self._build_calc_screen())
            self.sm.add_widget(self._build_lab_screen())
            self.sm.add_widget(self._build_history_screen())
            root.add_widget(self.sm)

            # 底部三页签导航栏
            nav_bar = CardBox(
                orientation="horizontal",
                size_hint_y=None,
                height=dp(54),
                padding=[dp(10), dp(7), dp(10), dp(7)],
                spacing=dp(8),
                radius=0,
            )
            self.nav_btns: Dict[str, PillToggle] = {}
            tabs = [
                ("calc", "1. 剂量速算"),
                ("lab", "2. 化验评估"),
                ("history", "3. 历史与趋势"),
            ]
            for idx, (scr_name, title_txt) in enumerate(tabs):
                nb = PillToggle(
                    value_key=scr_name,
                    text=f"[b]{title_txt}[/b]",
                    markup=True,
                    group="main_nav",
                    allow_no_selection=False,
                    state="down" if idx == 0 else "normal",
                    font_sp=13.5,
                    radius=10,
                )
                nb.bind(on_press=self._on_switch_tab)
                self.nav_btns[scr_name] = nb
                nav_bar.add_widget(nb)

            root.add_widget(nav_bar)
            return root

        def _on_switch_tab(self, btn):
            target = btn.value_key
            self.sm.current = target
            if target == "history":
                self._refresh_history_view()

        def _switch_to_tab_programmatically(self, target: str):
            for key, nb in self.nav_btns.items():
                nb.state = "down" if key == target else "normal"
            self.sm.current = target
            if target == "history":
                self._refresh_history_view()

        # =========================================================
        # 页签 1：剂量速算
        # =========================================================
        def _build_calc_screen(self) -> Screen:
            scr = Screen(name="calc")
            page = BoxLayout(
                orientation="vertical",
                padding=[dp(12), dp(4), dp(12), dp(10)],
                spacing=dp(10),
            )
            self.calc_stage = "child"

            input_card = CardBox(
                orientation="vertical",
                size_hint_y=None,
                height=dp(242),
                padding=[dp(12), dp(10), dp(12), dp(10)],
                spacing=dp(7),
            )
            input_card.add_widget(make_left_label("[b]1. 选择年龄 / 发育阶段[/b]", height_dp=20, font_sp=13))

            stage_grid = GridLayout(cols=2, spacing=dp(6), size_hint_y=None, height=dp(74))
            for key in ("infant", "child", "puberty", "adult"):
                btn = PillToggle(
                    value_key=key,
                    text=STAGE_CONFIGS[key]["label"],
                    group="calc_stage_grp",
                    allow_no_selection=False,
                    state="down" if key == "child" else "normal",
                    font_sp=12.5,
                )
                btn.bind(on_press=self._on_calc_stage_change)
                stage_grid.add_widget(btn)
            input_card.add_widget(stage_grid)

            input_card.add_widget(make_left_label("[b]2. 输入身高与体重[/b]", height_dp=20, font_sp=13))
            hw_row = GridLayout(cols=2, spacing=dp(10), size_hint_y=None, height=dp(40))
            self.calc_height_in = make_input("身高 (cm)，如 110", height_dp=40)
            self.calc_weight_in = make_input("体重 (kg)，如 18.5", height_dp=40)
            hw_row.add_widget(self.calc_height_in)
            hw_row.add_widget(self.calc_weight_in)
            input_card.add_widget(hw_row)

            btn_row = BoxLayout(orientation="horizontal", spacing=dp(10), size_hint_y=None, height=dp(40))
            c_btn = ActionBtn(
                text="[b]计算推荐剂量[/b]",
                markup=True,
                font_size=sp(14.5),
                size_hint_x=0.72,
                normal_rgba=(0.145, 0.388, 0.922, 1),
                pressed_rgba=(0.114, 0.306, 0.847, 1),
            )
            c_btn.bind(on_release=self._do_quick_calc)

            clr_btn = ActionBtn(
                text="清空",
                font_size=sp(13.5),
                size_hint_x=0.28,
                normal_rgba=(0.886, 0.910, 0.941, 1),
                pressed_rgba=(0.796, 0.835, 0.882, 1),
                text_rgba=(0.200, 0.255, 0.333, 1),
            )
            clr_btn.bind(on_release=self._clear_quick_calc)
            btn_row.add_widget(c_btn)
            btn_row.add_widget(clr_btn)
            input_card.add_widget(btn_row)
            page.add_widget(input_card)

            res_card = CardBox(orientation="vertical", size_hint_y=1, padding=[dp(12), dp(10), dp(12), dp(10)])
            self.calc_scroll = ScrollView(do_scroll_x=False, do_scroll_y=True, bar_width=dp(4))
            self.calc_res_lbl = Label(
                text=(
                    "[b][color=1E3A8A]快速计算说明[/color][/b]\n"
                    "1. 选择上方发育阶段，输入身高(cm)和体重(kg)计算推荐药量。\n"
                    "2. 如需根据医院复查化验单判断当前药量偏高还是偏低、或保存历次数据绘出趋势图，请点击底部「[b]2. 化验评估[/b]」与「[b]3. 历史与趋势[/b]」。"
                ),
                markup=True,
                font_size=sp(13.5),
                line_height=1.35,
                color=(0.118, 0.161, 0.231, 1),
                size_hint_y=None,
                halign="left",
                valign="top",
            )
            self.calc_res_lbl.bind(
                width=lambda inst, val: setattr(inst, "text_size", (val, None)),
                texture_size=lambda inst, val: setattr(inst, "height", val[1] + dp(8)),
            )
            self.calc_scroll.add_widget(self.calc_res_lbl)
            res_card.add_widget(self.calc_scroll)
            page.add_widget(res_card)

            scr.add_widget(page)
            return scr

        def _on_calc_stage_change(self, btn):
            self.calc_stage = btn.value_key
            if self.calc_height_in.text.strip() and self.calc_weight_in.text.strip():
                self._do_quick_calc()

        def _do_quick_calc(self, *_):
            self.calc_height_in.focus = False
            self.calc_weight_in.focus = False
            h, w, err = validate_inputs(self.calc_height_in.text, self.calc_weight_in.text)
            if err:
                self.calc_res_lbl.text = f"[b][color=DC2626]【输入有误】[/color][/b]\n{err}"
                self.calc_scroll.scroll_y = 1.0
                return
            plan = calculate_cah_plan(h, w, self.calc_stage)
            self.calc_res_lbl.text = format_plan_markup(plan)
            self.calc_scroll.scroll_y = 1.0

        def _clear_quick_calc(self, *_):
            self.calc_height_in.text = ""
            self.calc_weight_in.text = ""
            self.calc_res_lbl.text = "已清空，请重新输入身高与体重。"

        # =========================================================
        # 页签 2：医院化验单录入、药量高低评估与保存
        # =========================================================
        def _build_lab_screen(self) -> Screen:
            scr = Screen(name="lab")
            outer = BoxLayout(orientation="vertical", padding=[dp(12), dp(4), dp(12), dp(8)])

            self.lab_scroll = ScrollView(do_scroll_x=False, do_scroll_y=True, bar_width=dp(5))
            form = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(10), padding=[0, 0, 0, dp(14)])
            form.bind(minimum_height=form.setter("height"))

            # 初始化状态（从本地记忆档案加载）
            self.lab_sex = self.profile.get("sex", "female")
            self.lab_stage = self.profile.get("stage_key", "child")
            self.lab_draw_timing = "pre_dose"
            self.lab_ohp_unit = self.profile.get("ohp_unit", "nmol/L")
            self.lab_testo_unit = self.profile.get("testo_unit", "nmol/L")
            self.lab_renin_unit = self.profile.get("renin_unit", "μIU/mL")

            # --- 顶部编辑状态栏 ---
            status_bar = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(32), spacing=dp(8))
            self.lab_mode_lbl = make_left_label(
                "[b][color=1E3A8A]当前：新建化验单（仅填本次查过的项目即可）[/color][/b]",
                height_dp=32,
                font_sp=12,
            )
            self.lab_mode_lbl.size_hint_x = 0.72
            new_btn = ActionBtn(
                text="重置为空白单",
                font_size=sp(12),
                size_hint_x=0.28,
                normal_rgba=(0.886, 0.910, 0.941, 1),
                pressed_rgba=(0.796, 0.835, 0.882, 1),
                text_rgba=(0.200, 0.255, 0.333, 1),
            )
            new_btn.bind(on_release=lambda *_: self._reset_lab_form())
            status_bar.add_widget(self.lab_mode_lbl)
            status_bar.add_widget(new_btn)
            form.add_widget(status_bar)

            # --- 卡片 1：基础信息与采血状态 ---
            card1 = CardBox(
                orientation="vertical",
                size_hint_y=None,
                height=dp(236),
                padding=[dp(11), dp(9), dp(11), dp(9)],
                spacing=dp(6),
            )
            card1.add_widget(make_left_label("[b][color=1E3A8A]一、档案与采血时间（性别/生日自动记忆）[/color][/b]", height_dp=20, font_sp=13))

            # 性别 + 采血状态
            row_sex_timing = GridLayout(cols=4, spacing=dp(6), size_hint_y=None, height=dp(34))
            self.sex_btns: Dict[str, PillToggle] = {}
            for s_key, s_txt in (("female", "性别: 女"), ("male", "性别: 男")):
                b = PillToggle(
                    value_key=s_key,
                    text=s_txt,
                    group="lab_sex_grp",
                    allow_no_selection=False,
                    state="down" if s_key == self.lab_sex else "normal",
                    font_sp=12,
                )
                b.bind(on_press=lambda inst: setattr(self, "lab_sex", inst.value_key))
                self.sex_btns[s_key] = b
                row_sex_timing.add_widget(b)

            self.timing_btns: Dict[str, PillToggle] = {}
            for t_key, t_txt in (("pre_dose", "服早药前抽血"), ("post_dose", "服药后抽血")):
                b = PillToggle(
                    value_key=t_key,
                    text=t_txt,
                    group="lab_timing_grp",
                    allow_no_selection=False,
                    state="down" if t_key == "pre_dose" else "normal",
                    active_rgba=(0.059, 0.463, 0.431, 1),
                    font_sp=11.5,
                )
                b.bind(on_press=lambda inst: setattr(self, "lab_draw_timing", inst.value_key))
                self.timing_btns[t_key] = b
                row_sex_timing.add_widget(b)
            card1.add_widget(row_sex_timing)

            # 出生日期 + 检查日期
            row_dates_lbl = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(18))
            row_dates_lbl.add_widget(make_left_label("出生日期 (YYYY-MM-DD)", height_dp=18, font_sp=11.5, color=(0.35, 0.41, 0.50, 1)))
            row_dates_lbl.add_widget(make_left_label("本次检查日期 (YYYY-MM-DD)", height_dp=18, font_sp=11.5, color=(0.35, 0.41, 0.50, 1)))
            card1.add_widget(row_dates_lbl)

            row_dates = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(36))
            self.in_birth_date = make_input("如 2021-05-18", is_float=False, height_dp=36)
            self.in_birth_date.text = str(self.profile.get("birth_date") or "")
            self.in_check_date = make_input("如 2026-12-31", is_float=False, height_dp=36)
            self.in_check_date.text = date.today().strftime("%Y-%m-%d")
            row_dates.add_widget(self.in_birth_date)
            row_dates.add_widget(self.in_check_date)
            card1.add_widget(row_dates)

            # 发育阶段 2x2
            stage_grid2 = GridLayout(cols=2, spacing=dp(6), size_hint_y=None, height=dp(68))
            self.lab_stage_btns: Dict[str, PillToggle] = {}
            for key in ("infant", "child", "puberty", "adult"):
                b = PillToggle(
                    value_key=key,
                    text=STAGE_CONFIGS[key]["label"],
                    group="lab_stage_grp",
                    allow_no_selection=False,
                    state="down" if key == self.lab_stage else "normal",
                    font_sp=12,
                )
                b.bind(on_press=lambda inst: setattr(self, "lab_stage", inst.value_key))
                self.lab_stage_btns[key] = b
                stage_grid2.add_widget(b)
            card1.add_widget(stage_grid2)
            form.add_widget(card1)

            # --- 卡片 2：当前实际服药量 & 体格骨龄血压 ---
            card2 = CardBox(
                orientation="vertical",
                size_hint_y=None,
                height=dp(248),
                padding=[dp(11), dp(9), dp(11), dp(9)],
                spacing=dp(6),
            )
            card2.add_widget(make_left_label("[b][color=1E3A8A]二、当次正在吃的药量 & 体格/骨龄/血压[/color][/b]", height_dp=20, font_sp=13))

            card2.add_widget(make_left_label("氢化可的松 早 / 中 / 晚 (mg) 与 氟氢可的松 (mg/天)", height_dp=18, font_sp=11.5, color=(0.35, 0.41, 0.50, 1)))
            dose_row = GridLayout(cols=4, spacing=dp(6), size_hint_y=None, height=dp(36))
            self.in_hc_morn = make_input("早 mg", height_dp=36)
            self.in_hc_noon = make_input("中 mg", height_dp=36)
            self.in_hc_even = make_input("晚 mg", height_dp=36)
            self.in_fc_daily = make_input("氟氢 mg", height_dp=36)
            dose_row.add_widget(self.in_hc_morn)
            dose_row.add_widget(self.in_hc_noon)
            dose_row.add_widget(self.in_hc_even)
            dose_row.add_widget(self.in_fc_daily)
            card2.add_widget(dose_row)

            card2.add_widget(make_left_label("身高 (cm) / 体重 (kg) / 骨龄 (岁，自动算 BMI 与骨龄差)", height_dp=18, font_sp=11.5, color=(0.35, 0.41, 0.50, 1)))
            body_row = GridLayout(cols=3, spacing=dp(6), size_hint_y=None, height=dp(36))
            self.in_height = make_input("身高 cm", height_dp=36)
            self.in_weight = make_input("体重 kg", height_dp=36)
            self.in_bone_age = make_input("骨龄(岁)", height_dp=36)
            body_row.add_widget(self.in_height)
            body_row.add_widget(self.in_weight)
            body_row.add_widget(self.in_bone_age)
            card2.add_widget(body_row)

            card2.add_widget(make_left_label("血压 (mmHg)：收缩压(高压) / 舒张压(低压)", height_dp=18, font_sp=11.5, color=(0.35, 0.41, 0.50, 1)))
            bp_row = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(36))
            self.in_sbp = make_input("收缩压 如 100", height_dp=36)
            self.in_dbp = make_input("舒张压 如 65", height_dp=36)
            bp_row.add_widget(self.in_sbp)
            bp_row.add_widget(self.in_dbp)
            card2.add_widget(bp_row)
            form.add_widget(card2)

            # --- 卡片 3：糖皮质激素化验单（双 17-OHP / ACTH / AD / 睾酮） ---
            card3 = CardBox(
                orientation="vertical",
                size_hint_y=None,
                height=dp(306),
                padding=[dp(11), dp(9), dp(11), dp(9)],
                spacing=dp(6),
            )
            card3.add_widget(make_left_label("[b][color=1E3A8A]三、糖皮质评估指标（有质谱优先按质谱判读）[/color][/b]", height_dp=20, font_sp=13))

            # 17-OHP 单位切换 + 两组 17-OHP 输入
            ohp_hdr = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(26), spacing=dp(6))
            ohp_lbl = make_left_label("两组 17-OHP 单位：", height_dp=26, font_sp=11.5, color=(0.35, 0.41, 0.50, 1))
            ohp_lbl.size_hint_x = 0.46
            ohp_hdr.add_widget(ohp_lbl)
            self.ohp_unit_btns: Dict[str, PillToggle] = {}
            for u in ("nmol/L", "ng/mL"):
                ub = PillToggle(
                    value_key=u,
                    text=u,
                    group="ohp_unit_grp",
                    allow_no_selection=False,
                    state="down" if u == self.lab_ohp_unit else "normal",
                    font_sp=11.5,
                    size_hint_x=0.27,
                )
                ub.bind(on_press=lambda inst: setattr(self, "lab_ohp_unit", inst.value_key))
                self.ohp_unit_btns[u] = ub
                ohp_hdr.add_widget(ub)
            card3.add_widget(ohp_hdr)

            ohp_row = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(36))
            self.in_ohp_ms = make_input("质谱 17-OHP (更准)", height_dp=36)
            self.in_ohp_conv = make_input("常规 17-OHP (发光法)", height_dp=36)
            ohp_row.add_widget(self.in_ohp_ms)
            ohp_row.add_widget(self.in_ohp_conv)
            card3.add_widget(ohp_row)

            # ACTH + 雄烯二酮 + 医院 AD 参考上限
            card3.add_widget(make_left_label("ACTH (pg/mL) ｜ 雄烯二酮 AD (ng/mL) 及医院参考上限", height_dp=18, font_sp=11.5, color=(0.35, 0.41, 0.50, 1)))
            ad_row = GridLayout(cols=3, spacing=dp(6), size_hint_y=None, height=dp(36))
            self.in_acth = make_input("ACTH pg/mL", height_dp=36)
            self.in_ad = make_input("雄烯二酮 ng/mL", height_dp=36)
            self.in_ad_uln = make_input("AD上限(选填)", height_dp=36)
            self.in_ad_uln.text = str(self.profile.get("ad_uln") or "")
            ad_row.add_widget(self.in_acth)
            ad_row.add_widget(self.in_ad)
            ad_row.add_widget(self.in_ad_uln)
            card3.add_widget(ad_row)

            # 睾酮 + 单位 + 参考上限
            t_hdr = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(26), spacing=dp(6))
            t_lbl = make_left_label("睾酮 (Testosterone) 单位：", height_dp=26, font_sp=11.5, color=(0.35, 0.41, 0.50, 1))
            t_lbl.size_hint_x = 0.50
            t_hdr.add_widget(t_lbl)
            self.testo_unit_btns: Dict[str, PillToggle] = {}
            for u in ("nmol/L", "ng/mL"):
                ub = PillToggle(
                    value_key=u,
                    text=u,
                    group="testo_unit_grp",
                    allow_no_selection=False,
                    state="down" if u == self.lab_testo_unit else "normal",
                    font_sp=11.5,
                    size_hint_x=0.25,
                )
                ub.bind(on_press=lambda inst: setattr(self, "lab_testo_unit", inst.value_key))
                self.testo_unit_btns[u] = ub
                t_hdr.add_widget(ub)
            card3.add_widget(t_hdr)

            t_row = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(36))
            self.in_testo = make_input("睾酮数值", height_dp=36)
            self.in_testo_uln = make_input("睾酮参考上限(选填，自动记)", height_dp=36)
            self.in_testo_uln.text = str(self.profile.get("testo_uln") or "")
            t_row.add_widget(self.in_testo)
            t_row.add_widget(self.in_testo_uln)
            card3.add_widget(t_row)
            form.add_widget(card3)

            # --- 卡片 4：盐皮质激素化验单（肾素浓度 / 电解质） ---
            card4 = CardBox(
                orientation="vertical",
                size_hint_y=None,
                height=dp(202),
                padding=[dp(11), dp(9), dp(11), dp(9)],
                spacing=dp(6),
            )
            card4.add_widget(make_left_label("[b][color=1E3A8A]四、盐皮质评估指标（肾素参考范围自动记忆）[/color][/b]", height_dp=20, font_sp=13))

            r_hdr = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(26), spacing=dp(5))
            r_lbl = make_left_label("肾素单位：", height_dp=26, font_sp=11.5, color=(0.35, 0.41, 0.50, 1))
            r_lbl.size_hint_x = 0.28
            r_hdr.add_widget(r_lbl)
            self.renin_unit_btns: Dict[str, PillToggle] = {}
            for u in ("μIU/mL", "pg/mL", "ng/mL/h"):
                ub = PillToggle(
                    value_key=u,
                    text=u,
                    group="renin_unit_grp",
                    allow_no_selection=False,
                    state="down" if u == self.lab_renin_unit else "normal",
                    font_sp=11,
                    size_hint_x=0.24,
                )
                ub.bind(on_press=lambda inst: setattr(self, "lab_renin_unit", inst.value_key))
                self.renin_unit_btns[u] = ub
                r_hdr.add_widget(ub)
            card4.add_widget(r_hdr)

            r_row = GridLayout(cols=3, spacing=dp(6), size_hint_y=None, height=dp(36))
            self.in_renin = make_input("肾素实测值", height_dp=36)
            self.in_renin_lln = make_input("参考下限", height_dp=36)
            self.in_renin_lln.text = str(self.profile.get("renin_lln") or "4.0")
            self.in_renin_uln = make_input("参考上限", height_dp=36)
            self.in_renin_uln.text = str(self.profile.get("renin_uln") or "40.0")
            r_row.add_widget(self.in_renin)
            r_row.add_widget(self.in_renin_lln)
            r_row.add_widget(self.in_renin_uln)
            card4.add_widget(r_row)

            card4.add_widget(make_left_label("血电解质：血钠 Na+ (135~145) ｜ 血钾 K+ (3.5~5.5 mmol/L)", height_dp=18, font_sp=11.5, color=(0.35, 0.41, 0.50, 1)))
            elec_row = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(36))
            self.in_na = make_input("血钠 Na+ mmol/L", height_dp=36)
            self.in_k = make_input("血钾 K+ mmol/L", height_dp=36)
            elec_row.add_widget(self.in_na)
            elec_row.add_widget(self.in_k)
            card4.add_widget(elec_row)
            form.add_widget(card4)

            # --- 操作按钮栏：仅评估 vs 评估并保存 ---
            act_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44), spacing=dp(10))
            eval_only_btn = ActionBtn(
                text="[b]仅评估药量高低[/b]",
                markup=True,
                font_size=sp(13.5),
                size_hint_x=0.45,
                normal_rgba=(0.059, 0.463, 0.431, 1),   # #0F766E
                pressed_rgba=(0.047, 0.376, 0.349, 1),
            )
            eval_only_btn.bind(on_release=lambda *_: self._handle_lab_evaluate(save_record=False))

            save_eval_btn = ActionBtn(
                text="[b]评估并保存到历史[/b]",
                markup=True,
                font_size=sp(14),
                size_hint_x=0.55,
                normal_rgba=(0.145, 0.388, 0.922, 1),   # #2563EB
                pressed_rgba=(0.114, 0.306, 0.847, 1),
            )
            save_eval_btn.bind(on_release=lambda *_: self._handle_lab_evaluate(save_record=True))
            act_row.add_widget(eval_only_btn)
            act_row.add_widget(save_eval_btn)
            form.add_widget(act_row)

            # --- 评估结果报告卡片 ---
            eval_card = CardBox(
                orientation="vertical",
                size_hint_y=None,
                padding=[dp(12), dp(10), dp(12), dp(12)],
            )
            self.lab_eval_lbl = Label(
                text=(
                    "[b][color=1E3A8A]【药量高低评估报告区】[/color][/b]\n"
                    "填写上方化验单（无需全部填满，填了哪几项就评估哪几项），点击「仅评估」或「评估并保存」，"
                    "此处将自动提示[b]氢化可的松[/b]与[b]氟氢可的松[/b]当前药量偏高、合适还是偏低。"
                ),
                markup=True,
                font_size=sp(13.2),
                line_height=1.36,
                color=(0.118, 0.161, 0.231, 1),
                size_hint_y=None,
                halign="left",
                valign="top",
            )
            self.lab_eval_lbl.bind(
                width=lambda inst, val: setattr(inst, "text_size", (val, None)),
                texture_size=lambda inst, val: (
                    setattr(inst, "height", val[1] + dp(6)),
                    setattr(eval_card, "height", val[1] + dp(30)),
                ),
            )
            eval_card.add_widget(self.lab_eval_lbl)
            form.add_widget(eval_card)

            self.lab_scroll.add_widget(form)
            outer.add_widget(self.lab_scroll)
            scr.add_widget(outer)
            return scr

        def _collect_lab_form(self) -> Tuple[Optional[dict], Optional[str]]:
            """收集并校验化验单表单输入。"""
            chk_date = self.in_check_date.text.strip()
            if not chk_date:
                return None, "请填写本次检查日期（格式 YYYY-MM-DD，例如 2026-12-31）。"
            try:
                chk_dt = parse_iso_date(chk_date)
                chk_date_norm = chk_dt.strftime("%Y-%m-%d")
            except ValueError:
                return None, "检查日期格式不正确，请按 YYYY-MM-DD 填写（如 2026-12-31）。"

            b_date_raw = self.in_birth_date.text.strip()
            b_date_norm = ""
            if b_date_raw:
                try:
                    b_dt = parse_iso_date(b_date_raw)
                    if b_dt > chk_dt:
                        return None, "出生日期不能晚于检查日期。"
                    b_date_norm = b_dt.strftime("%Y-%m-%d")
                except ValueError:
                    return None, "出生日期格式不正确，请按 YYYY-MM-DD 填写（如 2021-05-18）。"

            h_val = parse_optional_float(self.in_height.text)
            if h_val is not None and 0 < h_val <= 3.0:
                return None, f"身高单位为厘米(cm)，检测到 {h_val}，请确认是否误填了米(m)？"
            if h_val is not None and not (30.0 <= h_val <= 250.0):
                return None, "身高超出合理范围（30 ～ 250 cm）。"

            w_val = parse_optional_float(self.in_weight.text)
            if w_val is not None and not (1.5 <= w_val <= 250.0):
                return None, "体重超出合理范围（1.5 ～ 250 kg）。"

            data = {
                "check_date": chk_date_norm,
                "birth_date": b_date_norm,
                "sex": self.lab_sex,
                "stage_key": self.lab_stage,
                "draw_timing": self.lab_draw_timing,
                "hc_morning_mg": self.in_hc_morn.text.strip(),
                "hc_noon_mg": self.in_hc_noon.text.strip(),
                "hc_evening_mg": self.in_hc_even.text.strip(),
                "fc_daily_mg": self.in_fc_daily.text.strip(),
                "height_cm": self.in_height.text.strip(),
                "weight_kg": self.in_weight.text.strip(),
                "bone_age_yr": self.in_bone_age.text.strip(),
                "sbp": self.in_sbp.text.strip(),
                "dbp": self.in_dbp.text.strip(),
                "ohp_unit": self.lab_ohp_unit,
                "ohp17_ms": self.in_ohp_ms.text.strip(),
                "ohp17_conv": self.in_ohp_conv.text.strip(),
                "acth_pg_ml": self.in_acth.text.strip(),
                "ad_ng_ml": self.in_ad.text.strip(),
                "ad_uln": self.in_ad_uln.text.strip(),
                "testo_unit": self.lab_testo_unit,
                "testo_val": self.in_testo.text.strip(),
                "testo_uln": self.in_testo_uln.text.strip(),
                "renin_unit": self.lab_renin_unit,
                "renin_val": self.in_renin.text.strip(),
                "renin_lln": self.in_renin_lln.text.strip(),
                "renin_uln": self.in_renin_uln.text.strip(),
                "na_mmol": self.in_na.text.strip(),
                "k_mmol": self.in_k.text.strip(),
            }
            return data, None

        def _handle_lab_evaluate(self, save_record: bool = False):
            Window.release_all_keyboards()
            form_data, err = self._collect_lab_form()
            if err:
                self.lab_eval_lbl.text = f"[b][color=DC2626]【输入校验未通过】[/color][/b]\n{err}"
                self.lab_scroll.scroll_y = 0.0
                return

            # 自动记忆档案与常去医院的参考上限、单位偏好
            self.profile = self.storage.save_profile(
                {
                    "sex": form_data["sex"],
                    "birth_date": form_data["birth_date"] or self.profile.get("birth_date", ""),
                    "stage_key": form_data["stage_key"],
                    "ohp_unit": form_data["ohp_unit"],
                    "testo_unit": form_data["testo_unit"],
                    "renin_unit": form_data["renin_unit"],
                    "ad_uln": form_data["ad_uln"],
                    "testo_uln": form_data["testo_uln"],
                    "renin_lln": form_data["renin_lln"] or "4.0",
                    "renin_uln": form_data["renin_uln"] or "40.0",
                }
            )

            all_history = [r for r in self.storage.load_records() if r.get("id") != self.editing_record_id]
            eval_res = evaluate_lab_sheet(form_data, profile=self.profile, history_records=all_history)
            report_markup = format_evaluation_markup(eval_res)

            if save_record:
                stored_rec = build_stored_record(
                    form_data, self.profile, eval_res, existing_id=self.editing_record_id
                )
                saved = self.storage.add_or_update_record(stored_rec)
                self.editing_record_id = saved["id"]
                self.lab_mode_lbl.text = f"[b][color=0F766E]已保存记录：{saved['check_date']}（再次点击保存可更新本条）[/color][/b]"
                save_banner = f"[b][color=0F766E]✓ 已成功保存 {saved['check_date']} 的复查记录！可前往「3. 历史与趋势」查看折线图与总表。[/color][/b]\n\n"
                self.lab_eval_lbl.text = save_banner + report_markup
            else:
                self.lab_eval_lbl.text = report_markup

            # 自动滚动到底部以展示评估结果卡片
            self.lab_scroll.scroll_y = 0.0

        def _reset_lab_form(self):
            self.editing_record_id = None
            self.lab_mode_lbl.text = "[b][color=1E3A8A]当前：新建化验单（仅填本次查过的项目即可）[/color][/b]"
            self.in_check_date.text = date.today().strftime("%Y-%m-%d")
            for widget in (
                self.in_hc_morn,
                self.in_hc_noon,
                self.in_hc_even,
                self.in_fc_daily,
                self.in_height,
                self.in_weight,
                self.in_bone_age,
                self.in_sbp,
                self.in_dbp,
                self.in_ohp_ms,
                self.in_ohp_conv,
                self.in_acth,
                self.in_ad,
                self.in_testo,
                self.in_renin,
                self.in_na,
                self.in_k,
            ):
                widget.text = ""
            self.lab_eval_lbl.text = "已重置为空白化验单，请填写新的复查数据。"
            self.lab_scroll.scroll_y = 1.0

        def _load_record_into_lab_form(self, rec: dict):
            """从历史列表载入一条记录到化验评估页以便回看完整报告或修改。"""
            self.editing_record_id = rec.get("id")
            self.lab_mode_lbl.text = f"[b][color=B45309]正在编辑历史记录：{rec.get('check_date', '')}[/color][/b]"

            self.in_check_date.text = str(rec.get("check_date") or "")
            if rec.get("birth_date"):
                self.in_birth_date.text = str(rec.get("birth_date"))

            sex = rec.get("sex") or self.lab_sex
            self.lab_sex = sex
            for k, b in self.sex_btns.items():
                b.state = "down" if k == sex else "normal"

            timing = rec.get("draw_timing") or "pre_dose"
            self.lab_draw_timing = timing
            for k, b in self.timing_btns.items():
                b.state = "down" if k == timing else "normal"

            stg = rec.get("stage_key") or "child"
            self.lab_stage = stg
            for k, b in self.lab_stage_btns.items():
                b.state = "down" if k == stg else "normal"

            ohp_u = rec.get("ohp_unit") or "nmol/L"
            self.lab_ohp_unit = ohp_u
            for k, b in self.ohp_unit_btns.items():
                b.state = "down" if k == ohp_u else "normal"

            t_u = rec.get("testo_unit") or "nmol/L"
            self.lab_testo_unit = t_u
            for k, b in self.testo_unit_btns.items():
                b.state = "down" if k == t_u else "normal"

            r_u = rec.get("renin_unit") or "μIU/mL"
            self.lab_renin_unit = r_u
            for k, b in self.renin_unit_btns.items():
                b.state = "down" if k == r_u else "normal"

            self.in_hc_morn.text = str(rec.get("hc_morning_mg") or "")
            self.in_hc_noon.text = str(rec.get("hc_noon_mg") or "")
            self.in_hc_even.text = str(rec.get("hc_evening_mg") or "")
            self.in_fc_daily.text = str(rec.get("fc_daily_mg") or "")
            self.in_height.text = str(rec.get("height_cm") or "")
            self.in_weight.text = str(rec.get("weight_kg") or "")
            self.in_bone_age.text = str(rec.get("bone_age_yr") or "")
            self.in_sbp.text = str(rec.get("sbp") or "")
            self.in_dbp.text = str(rec.get("dbp") or "")
            self.in_ohp_ms.text = str(rec.get("ohp17_ms") or "")
            self.in_ohp_conv.text = str(rec.get("ohp17_conv") or "")
            self.in_acth.text = str(rec.get("acth_pg_ml") or "")
            self.in_ad.text = str(rec.get("ad_ng_ml") or "")
            if rec.get("ad_uln"):
                self.in_ad_uln.text = str(rec.get("ad_uln"))
            self.in_testo.text = str(rec.get("testo_val") or "")
            if rec.get("testo_uln"):
                self.in_testo_uln.text = str(rec.get("testo_uln"))
            self.in_renin.text = str(rec.get("renin_val") or "")
            if rec.get("renin_lln"):
                self.in_renin_lln.text = str(rec.get("renin_lln"))
            if rec.get("renin_uln"):
                self.in_renin_uln.text = str(rec.get("renin_uln"))
            self.in_na.text = str(rec.get("na_mmol") or "")
            self.in_k.text = str(rec.get("k_mmol") or "")

            self._switch_to_tab_programmatically("lab")
            self._handle_lab_evaluate(save_record=False)

        # =========================================================
        # 页签 3：历史表格与趋势折线图
        # =========================================================
        def _build_history_screen(self) -> Screen:
            scr = Screen(name="history")
            outer = BoxLayout(orientation="vertical", padding=[dp(12), dp(4), dp(12), dp(8)])

            h_scroll = ScrollView(do_scroll_x=False, do_scroll_y=True, bar_width=dp(5))
            content = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(10), padding=[0, 0, 0, dp(14)])
            content.bind(minimum_height=content.setter("height"))

            # --- 趋势图卡片 ---
            chart_card = CardBox(
                orientation="vertical",
                size_hint_y=None,
                height=dp(300),
                padding=[dp(10), dp(8), dp(10), dp(10)],
                spacing=dp(6),
            )
            chart_card.add_widget(make_left_label("[b][color=1E3A8A]核心指标变化趋势图（点击下方按钮切换指标）[/color][/b]", height_dp=20, font_sp=13))

            metric_grid = GridLayout(cols=4, spacing=dp(5), size_hint_y=None, height=dp(60))
            metric_buttons = [
                ("ohp17", "17-OHP双线"),
                ("ad", "雄烯二酮"),
                ("bone_age", "骨龄vs年龄"),
                ("hc_dose", "药量mg/m²"),
                ("height_bmi", "身高(cm)"),
                ("bmi", "BMI"),
                ("renin", "肾素浓度"),
                ("electrolyte", "血钾 K+"),
            ]
            for idx, (m_key, m_txt) in enumerate(metric_buttons):
                mb = PillToggle(
                    value_key=m_key,
                    text=m_txt,
                    group="trend_metric_grp",
                    allow_no_selection=False,
                    state="down" if idx == 0 else "normal",
                    font_sp=11,
                    radius=6,
                )
                mb.bind(on_press=lambda inst: self.trend_chart.set_metric(inst.value_key))
                metric_grid.add_widget(mb)
            chart_card.add_widget(metric_grid)

            self.trend_chart = TrendChartWidget(size_hint_y=None, height=dp(194))
            chart_card.add_widget(self.trend_chart)
            content.add_widget(chart_card)

            # --- 导出栏与总览表格说明 ---
            tool_bar = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(36), spacing=dp(8))
            self.record_count_lbl = make_left_label("[b]历次复查对比表（共 0 条）[/b]", height_dp=36, font_sp=13)
            self.record_count_lbl.size_hint_x = 0.62
            exp_btn = ActionBtn(
                text="[b]导出 CSV 表格[/b]",
                markup=True,
                font_size=sp(12),
                size_hint_x=0.38,
                normal_rgba=(0.059, 0.463, 0.431, 1),
                pressed_rgba=(0.047, 0.376, 0.349, 1),
            )
            exp_btn.bind(on_release=self._export_csv_action)
            tool_bar.add_widget(self.record_count_lbl)
            tool_bar.add_widget(exp_btn)
            content.add_widget(tool_bar)

            self.export_tip_lbl = make_left_label("", height_dp=18, font_sp=11, color=(0.059, 0.463, 0.431, 1))
            content.add_widget(self.export_tip_lbl)

            # --- 横向可滑动的结构化对比总表 ---
            table_card = CardBox(
                orientation="vertical",
                size_hint_y=None,
                height=dp(190),
                padding=[dp(8), dp(8), dp(8), dp(8)],
            )
            self.table_hscroll = ScrollView(do_scroll_x=True, do_scroll_y=True, bar_width=dp(4))
            self.table_grid = GridLayout(
                cols=9,
                size_hint=(None, None),
                spacing=[dp(2), dp(2)],
            )
            self.table_grid.bind(
                minimum_width=self.table_grid.setter("width"),
                minimum_height=self.table_grid.setter("height"),
            )
            self.table_hscroll.add_widget(self.table_grid)
            table_card.add_widget(self.table_hscroll)
            content.add_widget(table_card)

            # --- 逐条记录卡片列表（支持载入编辑与删除） ---
            content.add_widget(make_left_label("[b][color=1E3A8A]单次复查记录明细（点击可回看评估报告或修改）[/color][/b]", height_dp=22, font_sp=13))
            self.records_list_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8))
            self.records_list_box.bind(minimum_height=self.records_list_box.setter("height"))
            content.add_widget(self.records_list_box)

            h_scroll.add_widget(content)
            outer.add_widget(h_scroll)
            scr.add_widget(outer)
            return scr

        def _export_csv_action(self, *_):
            records = self.storage.load_records()
            if not records:
                self.export_tip_lbl.text = "[color=B45309]暂无记录可导出，请先在「化验评估」页保存数据。[/color]"
                return
            out_path = self.storage.export_csv()
            self.export_tip_lbl.text = f"✓ 已导出表格：{out_path}"

        def _make_table_cell(self, text: str, width_dp: float, is_header: bool = False, text_color=(0.12, 0.16, 0.23, 1)) -> Label:
            bg = (0.910, 0.937, 0.976, 1) if is_header else (0.976, 0.984, 0.992, 1)
            lbl = Label(
                text=f"[b]{text}[/b]" if is_header else text,
                markup=True,
                font_size=sp(11),
                color=(0.08, 0.18, 0.42, 1) if is_header else text_color,
                size_hint=(None, None),
                width=dp(width_dp),
                height=dp(30),
                halign="center",
                valign="middle",
            )
            lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
            with lbl.canvas.before:
                Color(*bg)
                rect = RoundedRectangle(pos=lbl.pos, size=lbl.size, radius=[dp(3)] * 4)
            lbl.bind(
                pos=lambda inst, val, r=rect: setattr(r, "pos", val),
                size=lambda inst, val, r=rect: setattr(r, "size", val),
            )
            return lbl

        def _refresh_history_view(self):
            records = self.storage.load_records()
            self._pending_delete_id = None
            self.export_tip_lbl.text = ""
            self.record_count_lbl.text = f"[b]历次复查对比表（共 {len(records)} 条）[/b]"

            # 1. 刷新折线趋势图
            self.trend_chart.set_data(records)

            # 2. 刷新横向对比总表（按日期倒序展示最新在最前）
            self.table_grid.clear_widgets()
            headers = [
                ("检查日期", 78),
                ("质谱17OHP", 74),
                ("常规17OHP", 74),
                ("AD(ng/mL)", 70),
                ("身高/BMI", 82),
                ("骨龄/年龄", 76),
                ("氢可mg/m²", 74),
                ("肾素/血钾", 82),
                ("氢可/氟氢评估", 96),
            ]
            for h_txt, w_dp in headers:
                self.table_grid.add_widget(self._make_table_cell(h_txt, w_dp, is_header=True))

            for rec in reversed(records):
                ms_s = rec.get("ohp17_ms_nmol_disp") or "-"
                cv_s = rec.get("ohp17_conv_nmol_disp") or "-"
                ad_s = rec.get("ad_ng_ml") or "-"
                hb_s = f"{rec.get('height_cm') or '-'}/{rec.get('bmi_disp') or '-'}"
                ba_s = f"{rec.get('bone_age_yr') or '-'}/{rec.get('age_years_disp') or '-'}"
                hc_s = f"{rec.get('hc_total_disp') or '-'}({rec.get('hc_per_m2_disp') or '-'})"
                rk_s = f"{rec.get('renin_val') or '-'}/{rec.get('k_mmol') or '-'}"
                vd_s = f"{rec.get('hc_verdict_disp', '-')}/{rec.get('fc_verdict_disp', '-')}"

                cells = [
                    (rec.get("check_date", "-"), 78),
                    (ms_s, 74),
                    (cv_s, 74),
                    (ad_s, 70),
                    (hb_s, 82),
                    (ba_s, 76),
                    (hc_s, 74),
                    (rk_s, 82),
                    (vd_s, 96),
                ]
                for c_txt, w_dp in cells:
                    self.table_grid.add_widget(self._make_table_cell(str(c_txt), w_dp))

            # 3. 刷新单条记录明细操作卡片
            self.records_list_box.clear_widgets()
            if not records:
                empty_card = CardBox(
                    orientation="vertical",
                    size_hint_y=None,
                    height=dp(66),
                    padding=[dp(12), dp(10), dp(12), dp(10)],
                )
                empty_card.add_widget(
                    make_left_label(
                        "尚无已保存的复查记录。请在底部「2. 化验评估」页填写化验单并点击「评估并保存到历史」。",
                        height_dp=44,
                        font_sp=12.5,
                        color=(0.40, 0.46, 0.55, 1),
                    )
                )
                self.records_list_box.add_widget(empty_card)
                return

            for rec in reversed(records):
                item_card = CardBox(
                    orientation="vertical",
                    size_hint_y=None,
                    height=dp(106),
                    padding=[dp(10), dp(8), dp(10), dp(8)],
                    spacing=dp(4),
                )
                top_line = (
                    f"[b][color=1E3A8A]{rec.get('check_date', '')}[/color][/b]  "
                    f"({rec.get('stage_label', '')} · {rec.get('draw_timing_disp', '')})  ｜  "
                    f"氢可:[b]{rec.get('hc_verdict_disp', '-')}[/b]  氟氢:[b]{rec.get('fc_verdict_disp', '-')}[/b]"
                )
                mid_line = (
                    f"质谱17-OHP: {rec.get('ohp17_ms_nmol_disp') or '-'}  "
                    f"常规17-OHP: {rec.get('ohp17_conv_nmol_disp') or '-'} nmol/L  "
                    f"AD: {rec.get('ad_ng_ml') or '-'}  "
                    f"身高: {rec.get('height_cm') or '-'}cm  骨龄: {rec.get('bone_age_yr') or '-'}岁"
                )
                item_card.add_widget(make_left_label(top_line, height_dp=22, font_sp=12.5))
                item_card.add_widget(make_left_label(mid_line, height_dp=22, font_sp=11.5, color=(0.30, 0.36, 0.45, 1)))

                b_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(32), spacing=dp(8))
                edit_b = ActionBtn(
                    text="查看详情 / 修改",
                    font_size=sp(12),
                    size_hint_x=0.65,
                    normal_rgba=(0.145, 0.388, 0.922, 1),
                    pressed_rgba=(0.114, 0.306, 0.847, 1),
                )
                edit_b.bind(on_release=lambda _, r=rec: self._load_record_into_lab_form(r))

                del_b = ActionBtn(
                    text="删除",
                    font_size=sp(12),
                    size_hint_x=0.35,
                    normal_rgba=(0.945, 0.890, 0.890, 1),
                    pressed_rgba=(0.900, 0.780, 0.780, 1),
                    text_rgba=(0.725, 0.110, 0.110, 1),
                )
                del_b.bind(on_release=lambda btn_inst, r=rec: self._confirm_or_delete(btn_inst, r.get("id")))
                b_row.add_widget(edit_b)
                b_row.add_widget(del_b)
                item_card.add_widget(b_row)
                self.records_list_box.add_widget(item_card)

        def _confirm_or_delete(self, btn_inst, rec_id: Optional[str]):
            if not rec_id:
                return
            if self._pending_delete_id != rec_id:
                self._pending_delete_id = rec_id
                btn_inst.text = "再点确认删除"
                return
            self.storage.delete_record(rec_id)
            if self.editing_record_id == rec_id:
                self.editing_record_id = None
            self._refresh_history_view()

    CAHCalculatorApp().run()


if __name__ == "__main__":
    run_app()
