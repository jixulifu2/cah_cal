# -*- coding: utf-8 -*-
"""
CAH 临床核心计算与化验单药量评估引擎（纯 Python，无 UI 依赖）

功能：
1. Mosteller 体表面积(BSA)、BMI、实际年龄、年化生长速度、骨龄差计算
2. 分年龄/发育阶段的推荐剂量计算
3. 医院化验单多指标综合评估（支持常规 17-OHP + 质谱 17-OHP 双通道）：
   - 评估氢化可的松：偏高（替代过度）/ 合适 / 偏低（替代不足）/ 指标存在分歧
   - 评估氟氢可的松：偏高（替代过度）/ 合适 / 偏低（盐皮质不足）
"""

from datetime import date, datetime
import math
from typing import Dict, List, Optional, Tuple


# 单位换算系数
# 17-OHP (分子量 330.46): 1 ng/mL = 3.026 nmol/L
OHP17_NG_ML_TO_NMOL_L = 3.026
# 睾酮 Testosterone (分子量 288.42): 1 ng/mL = 3.467 nmol/L
TESTO_NG_ML_TO_NMOL_L = 3.467


STAGE_CONFIGS: Dict[str, dict] = {
    "infant": {
        "label": "婴儿期 (<1岁)",
        "short_label": "婴儿期",
        "mode": "bsa",
        "hc_low_per_m2": 8.0,
        "hc_mid_per_m2": 10.0,
        "hc_high_per_m2": 12.0,
        "expected_height": (40.0, 90.0),
        "expected_weight": (2.0, 15.0),
        "bp_high": (105.0, 70.0),
        "bp_low_sbp": 65.0,
        "k_high": 5.8,
        "min_growth_cm_yr": 10.0,
        "default_ad_uln_male": 0.60,
        "default_ad_uln_female": 0.60,
        "default_t_uln_nmol_male": 0.80,
        "default_t_uln_nmol_female": 0.70,
        "stage_note": (
            "1岁以内婴儿对糖皮质激素的生长抑制较敏感，国内共识推荐维持量 8～12 mg/m²/天。"
            "未添加辅食的失盐型小婴儿通常还需额外补充氯化钠（食盐）1～2 g/天，分次随奶喂入。"
        ),
        "fc_note": "0.05 ～ 0.20 mg/天（约 150～200 μg/m²/天，分 1～2 次；仅失盐型适用）",
    },
    "child": {
        "label": "儿童期 (1岁~青春期前)",
        "short_label": "儿童期",
        "mode": "bsa",
        "hc_low_per_m2": 10.0,
        "hc_mid_per_m2": 12.5,
        "hc_high_per_m2": 15.0,
        "expected_height": (70.0, 155.0),
        "expected_weight": (7.0, 55.0),
        "bp_high": (115.0, 75.0),
        "bp_low_sbp": 80.0,
        "k_high": 5.5,
        "min_growth_cm_yr": 4.0,
        "default_ad_uln_male": 0.50,
        "default_ad_uln_female": 0.50,
        "default_t_uln_nmol_male": 0.70,
        "default_t_uln_nmol_female": 0.70,
        "stage_note": (
            "生长期儿童标准维持量为 10～15 mg/m²/天，首选短效氢化可的松分 3 次口服，"
            "以兼顾雄激素控制与线性生长。"
        ),
        "fc_note": "0.05 ～ 0.20 mg/天（多数儿童维持在 0.05～0.10 mg/天，分 1～2 次；仅失盐型适用）",
    },
    "puberty": {
        "label": "青春期 (骨骺未闭合)",
        "short_label": "青春期",
        "mode": "bsa",
        "hc_low_per_m2": 10.0,
        "hc_mid_per_m2": 13.5,
        "hc_high_per_m2": 17.0,
        "expected_height": (125.0, 195.0),
        "expected_weight": (25.0, 100.0),
        "bp_high": (125.0, 80.0),
        "bp_low_sbp": 88.0,
        "k_high": 5.5,
        "min_growth_cm_yr": 3.5,
        "default_ad_uln_male": 2.20,
        "default_ad_uln_female": 2.50,
        "default_t_uln_nmol_male": 25.0,
        "default_t_uln_nmol_female": 1.70,
        "stage_note": (
            "青春期药物清除率加快，部分患儿需适当上调剂量，但指南建议一般不超过 17 mg/m²/天，"
            "以免抑制终身高或引起医源性库欣综合征。"
        ),
        "fc_note": "0.05 ～ 0.20 mg/天（常用 0.05～0.10 mg/天，分 1～2 次；仅失盐型适用）",
    },
    "adult": {
        "label": "成人期 (骨骺已闭合)",
        "short_label": "成人期",
        "mode": "fixed",
        "hc_fixed_low": 15.0,
        "hc_fixed_mid": 20.0,
        "hc_fixed_high": 25.0,
        "expected_height": (135.0, 220.0),
        "expected_weight": (35.0, 160.0),
        "bp_high": (135.0, 85.0),
        "bp_low_sbp": 90.0,
        "k_high": 5.5,
        "min_growth_cm_yr": 0.0,
        "default_ad_uln_male": 2.20,
        "default_ad_uln_female": 2.50,
        "default_t_uln_nmol_male": 28.0,
        "default_t_uln_nmol_female": 1.70,
        "stage_note": (
            "骨骺闭合后的成年患者通常不再按体表面积乘算（避免体重较大时剂量超标），"
            "指南推荐氢化可的松固定维持量 15～25 mg/天，分 2～3 次口服。"
        ),
        "fc_note": "0.05 ～ 0.20 mg/天（常用 0.05～0.10 mg/天；仅失盐型适用）",
    },
}


def parse_optional_float(val) -> Optional[float]:
    """将输入解析为可选浮点数，空字符串或 None 返回 None，非法字符抛出 ValueError。"""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    s = str(val).strip()
    if not s:
        return None
    f = float(s)
    if not math.isfinite(f):
        raise ValueError("数值无效")
    return f


def parse_iso_date(date_str: str) -> Optional[date]:
    """解析 YYYY-MM-DD（也兼容 YYYY/MM/DD 或 YYYY.MM.DD）日期字符串。"""
    s = (date_str or "").strip()
    if not s:
        return None
    normalized = s.replace("/", "-").replace(".", "-")
    return datetime.strptime(normalized, "%Y-%m-%d").date()


def calculate_age_years(birth_date_str: str, check_date_str: str) -> Optional[float]:
    """根据出生日期和检查日期计算精确年龄（岁）。"""
    try:
        b_date = parse_iso_date(birth_date_str)
        c_date = parse_iso_date(check_date_str)
    except ValueError:
        return None
    if not b_date or not c_date or c_date < b_date:
        return None
    return (c_date - b_date).days / 365.2425


def format_age_human(age_years: Optional[float]) -> str:
    """将浮点岁数格式化为易读的 'X岁Y个月'。"""
    if age_years is None or age_years < 0:
        return "未填"
    total_months = int(round(age_years * 12))
    yrs = total_months // 12
    mos = total_months % 12
    if yrs == 0:
        return f"{mos}个月 ({age_years:.2f}岁)"
    return f"{yrs}岁{mos}个月 ({age_years:.2f}岁)"


def compute_bsa_and_bmi(height_cm: Optional[float], weight_kg: Optional[float]) -> Tuple[Optional[float], Optional[float]]:
    """计算 Mosteller BSA (m²) 与 BMI (kg/m²)。"""
    if not height_cm or not weight_kg or height_cm <= 0 or weight_kg <= 0:
        return None, None
    bsa = math.sqrt((height_cm * weight_kg) / 3600.0)
    height_m = height_cm / 100.0
    bmi = weight_kg / (height_m * height_m)
    return bsa, bmi


def validate_inputs(height_str: str, weight_str: str) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """校验身高(cm)和体重(kg)，返回 (height, weight, error_message)。"""
    h_raw = (height_str or "").strip()
    w_raw = (weight_str or "").strip()

    if not h_raw or not w_raw:
        return None, None, "请完整输入身高（cm）和体重（kg）。"

    try:
        height = float(h_raw)
        weight = float(w_raw)
    except ValueError:
        return None, None, "身高和体重必须是有效的数字。"

    if not (math.isfinite(height) and math.isfinite(weight)):
        return None, None, "请输入有效的有限数值。"

    if 0 < height <= 3.0:
        return (
            None,
            None,
            f"检测到身高输入为 {height}，单位应为厘米（cm）。\n例如 1.2 米请填写 120。",
        )

    if height < 30.0 or height > 250.0:
        return None, None, "身高超出合理生理范围（30 ～ 250 cm），请核对输入。"

    if weight < 1.5 or weight > 250.0:
        return None, None, "体重超出合理生理范围（1.5 ～ 250 kg），请核对输入。"

    return height, weight, None


def calculate_cah_plan(height_cm: float, weight_kg: float, stage_key: str = "child") -> dict:
    """根据身高(cm)、体重(kg)及发育阶段计算 CAH 用药参考方案。"""
    if stage_key not in STAGE_CONFIGS:
        raise ValueError(f"未知的发育阶段: {stage_key}")

    cfg = STAGE_CONFIGS[stage_key]
    bsa, bmi = compute_bsa_and_bmi(height_cm, weight_kg)

    if cfg["mode"] == "bsa":
        hydro_low = cfg["hc_low_per_m2"] * bsa
        hydro_mid = cfg["hc_mid_per_m2"] * bsa
        hydro_high = cfg["hc_high_per_m2"] * bsa
        basis_text = (
            f"按体表面积 {cfg['hc_low_per_m2']:.0f}～{cfg['hc_high_per_m2']:.0f} mg/m²/天 "
            f"（中间值 {cfg['hc_mid_per_m2']:g} mg/m²/天）"
        )
    else:
        hydro_low = cfg["hc_fixed_low"]
        hydro_mid = cfg["hc_fixed_mid"]
        hydro_high = cfg["hc_fixed_high"]
        basis_text = (
            f"成人固定剂量 {hydro_low:.0f}～{hydro_high:.0f} mg/天 "
            f"（中间值 {hydro_mid:.0f} mg/天，不按 BSA 乘算）"
        )

    morning = hydro_mid * 0.50
    noon = hydro_mid * 0.25
    evening = hydro_mid * 0.25

    h_min, h_max = cfg["expected_height"]
    w_min, w_max = cfg["expected_weight"]
    stage_mismatch_warning = None
    if not (h_min <= height_cm <= h_max) or not (w_min <= weight_kg <= w_max):
        stage_mismatch_warning = (
            f"提示：当前输入的身高/体重超出「{cfg['label']}」常见区间"
            f"（{h_min:.0f}～{h_max:.0f} cm，{w_min:.0f}～{w_max:.0f} kg），请确认上方年龄阶段是否选择正确。"
        )

    return {
        "stage_key": stage_key,
        "stage_label": cfg["label"],
        "bsa": bsa,
        "bmi": bmi,
        "basis_text": basis_text,
        "hydro_low": hydro_low,
        "hydro_mid": hydro_mid,
        "hydro_high": hydro_high,
        "morning": morning,
        "noon": noon,
        "evening": evening,
        "fludro_low": 0.05,
        "fludro_high": 0.20,
        "fc_note": cfg["fc_note"],
        "stage_note": cfg["stage_note"],
        "stage_mismatch_warning": stage_mismatch_warning,
    }


def format_plan_markup(plan: dict) -> str:
    """将速算结果格式化为带 Kivy Markup 的富文本字符串。"""
    lines = []
    if plan["stage_mismatch_warning"]:
        lines.append(f"[color=B45309][b]{plan['stage_mismatch_warning']}[/b][/color]")
        lines.append("")

    lines.extend(
        [
            "[b][color=1E3A8A]【基础评估】[/color][/b]",
            f"发育阶段：{plan['stage_label']}",
            f"体表面积（Mosteller）：[b]{plan['bsa']:.2f} m²[/b]    BMI：[b]{plan['bmi']:.1f} kg/m²[/b]",
            "",
            "[b][color=1E3A8A]【氢化可的松（糖皮质激素）】[/color][/b]",
            f"计算标准：{plan['basis_text']}",
            f"推荐总剂量范围：[b][color=0F766E]{plan['hydro_low']:.1f} ～ {plan['hydro_high']:.1f} mg/天[/color][/b]",
            f"推荐中间剂量：[b]{plan['hydro_mid']:.1f} mg/天[/b]",
            "",
            "[b]每日三次参考分配（早 50% / 中 25% / 晚 25%）：[/b]",
            f"  • 早晨（起床）：[b]{plan['morning']:.1f} mg[/b]",
            f"  • 中午（午餐）：[b]{plan['noon']:.1f} mg[/b]",
            f"  • 晚上（晚餐/睡前）：[b]{plan['evening']:.1f} mg[/b]",
            "[color=475569]注：早高晚低旨在模拟正常皮质醇昼夜节律；临床也可根据血生化监测采用三等分或个体化微调，并结合药片规格折算。[/color]",
            "",
            "[b][color=1E3A8A]【氟氢可的松（盐皮质激素）】[/color][/b]",
            f"常用维持范围：{plan['fc_note']}",
            "",
            "[b][color=1E3A8A]【本阶段临床要点】[/color][/b]",
            f"{plan['stage_note']}",
            "",
            "[b][color=B91C1C]【应激状态加量警示】[/color][/b]",
            "[color=991B1B]遇发热（尤其 >38.5℃）、感染、呕吐腹泻、外伤或手术等应激情况，氢化可的松须遵医嘱临时增至维持量的 2～3 倍或更高，以预防肾上腺危象；若持续呕吐无法口服须立即就医静滴/肌注给药！[/color]",
            "",
            "[color=64748B]免责声明：本计算器仅供医学速算参考，实际用药须由内分泌专科医师结合 17-OHP、雄烯二酮、肾素/电解质、生长速度及骨龄综合制定。[/color]",
        ]
    )
    return "\n".join(lines)


def _find_previous_record(current_date_str: str, history_records: Optional[List[dict]]) -> Optional[dict]:
    """在历史记录中查找早于当前检查日期且间隔 >= 25 天的最近一次记录，用于计算生长速度。"""
    if not history_records:
        return None
    try:
        cur_dt = parse_iso_date(current_date_str)
    except ValueError:
        return None
    if not cur_dt:
        return None

    candidates = []
    for rec in history_records:
        try:
            r_dt = parse_iso_date(rec.get("check_date", ""))
        except ValueError:
            continue
        if r_dt and (cur_dt - r_dt).days >= 25:
            candidates.append((r_dt, rec))

    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def evaluate_lab_sheet(
    record: dict,
    profile: Optional[dict] = None,
    history_records: Optional[List[dict]] = None,
) -> dict:
    """
    根据单次复查化验单数据，综合评估氢化可的松与氟氢可的松的药量高低。

    返回结构：
    {
      "hc_verdict": "high" | "ok" | "low" | "mixed" | "insufficient",
      "hc_title": "...",
      "hc_details": [...],
      "fc_verdict": "high" | "ok" | "low" | "mixed" | "insufficient",
      "fc_title": "...",
      "fc_details": [...],
      "metrics": { 衍生计算指标如 bsa, bmi, age_years, hc_total_mg, hc_per_m2, bone_age_diff, growth_velocity ... },
      "urgent_alerts": [...]
    }
    """
    profile = profile or {}
    stage_key = record.get("stage_key") or "child"
    if stage_key not in STAGE_CONFIGS:
        stage_key = "child"
    cfg = STAGE_CONFIGS[stage_key]

    sex = record.get("sex") or profile.get("sex") or "female"
    birth_date = record.get("birth_date") or profile.get("birth_date") or ""
    check_date = record.get("check_date") or ""
    draw_timing = record.get("draw_timing") or "pre_dose"  # "pre_dose" (清晨服药前) | "post_dose" (服药后)

    height_cm = parse_optional_float(record.get("height_cm"))
    weight_kg = parse_optional_float(record.get("weight_kg"))
    bsa, bmi = compute_bsa_and_bmi(height_cm, weight_kg)
    age_years = parse_optional_float(record.get("age_years"))
    if age_years is None and birth_date and check_date:
        age_years = calculate_age_years(birth_date, check_date)

    # 当次实际服药量
    hc_morning = parse_optional_float(record.get("hc_morning_mg"))
    hc_noon = parse_optional_float(record.get("hc_noon_mg"))
    hc_evening = parse_optional_float(record.get("hc_evening_mg"))
    hc_total_explicit = parse_optional_float(record.get("hc_total_mg"))

    if any(v is not None for v in (hc_morning, hc_noon, hc_evening)):
        hc_total_mg = (hc_morning or 0.0) + (hc_noon or 0.0) + (hc_evening or 0.0)
    else:
        hc_total_mg = hc_total_explicit

    hc_per_m2 = (hc_total_mg / bsa) if (hc_total_mg is not None and bsa and bsa > 0) else None
    fc_daily_mg = parse_optional_float(record.get("fc_daily_mg"))

    # 骨龄与生长速度
    bone_age = parse_optional_float(record.get("bone_age_yr"))
    bone_age_diff = (bone_age - age_years) if (bone_age is not None and age_years is not None) else None

    growth_velocity_cm_yr = None
    prev_rec = _find_previous_record(check_date, history_records)
    if prev_rec and height_cm is not None:
        prev_h = parse_optional_float(prev_rec.get("height_cm"))
        prev_dt = parse_iso_date(prev_rec.get("check_date", ""))
        cur_dt = parse_iso_date(check_date)
        if prev_h is not None and prev_dt and cur_dt and (cur_dt - prev_dt).days >= 25:
            years_elapsed = (cur_dt - prev_dt).days / 365.2425
            growth_velocity_cm_yr = (height_cm - prev_h) / years_elapsed

    # 两组 17-OHP（统一换算为 nmol/L 判读）
    ohp_unit = record.get("ohp_unit") or "nmol/L"
    ohp_ms_raw = parse_optional_float(record.get("ohp17_ms"))       # 质谱 17-OHP
    ohp_conv_raw = parse_optional_float(record.get("ohp17_conv"))   # 常规 17-OHP

    factor_ohp = OHP17_NG_ML_TO_NMOL_L if ohp_unit == "ng/mL" else 1.0
    ohp_ms_nmol = (ohp_ms_raw * factor_ohp) if ohp_ms_raw is not None else None
    ohp_conv_nmol = (ohp_conv_raw * factor_ohp) if ohp_conv_raw is not None else None

    acth_pg_ml = parse_optional_float(record.get("acth_pg_ml"))
    ad_ng_ml = parse_optional_float(record.get("ad_ng_ml"))
    ad_uln = parse_optional_float(record.get("ad_uln")) or parse_optional_float(profile.get("ad_uln"))
    if ad_uln is None or ad_uln <= 0:
        ad_uln = cfg["default_ad_uln_male"] if sex == "male" else cfg["default_ad_uln_female"]

    testo_unit = record.get("testo_unit") or "nmol/L"
    testo_raw = parse_optional_float(record.get("testo_val"))
    testo_uln_raw = parse_optional_float(record.get("testo_uln")) or parse_optional_float(profile.get("testo_uln"))
    factor_t = TESTO_NG_ML_TO_NMOL_L if testo_unit == "ng/mL" else 1.0
    testo_nmol = (testo_raw * factor_t) if testo_raw is not None else None
    if testo_uln_raw is not None and testo_uln_raw > 0:
        testo_uln_nmol = testo_uln_raw * factor_t
    else:
        testo_uln_nmol = cfg["default_t_uln_nmol_male"] if sex == "male" else cfg["default_t_uln_nmol_female"]

    # 盐皮质激素相关指标
    renin_val = parse_optional_float(record.get("renin_val"))
    renin_lln = parse_optional_float(record.get("renin_lln")) or parse_optional_float(profile.get("renin_lln")) or 4.0
    renin_uln = parse_optional_float(record.get("renin_uln")) or parse_optional_float(profile.get("renin_uln")) or 40.0
    if renin_uln <= renin_lln:
        renin_uln = renin_lln + 30.0

    na_mmol = parse_optional_float(record.get("na_mmol"))
    k_mmol = parse_optional_float(record.get("k_mmol"))
    sbp = parse_optional_float(record.get("sbp"))
    dbp = parse_optional_float(record.get("dbp"))

    urgent_alerts: List[str] = []

    # =====================================================
    # 一、 氢化可的松（糖皮质激素）多维信号评估
    # 信号定义：+1/+2 表示“药量偏高(替代过度)”，-1/-2 表示“药量偏低(控制不足)”，0 表示“合适”
    # =====================================================
    hc_signals: List[int] = []
    hc_details: List[str] = []

    # 1. 当前实际服药剂量参考对比
    if hc_total_mg is not None:
        if cfg["mode"] == "bsa" and hc_per_m2 is not None:
            low_std, high_std = cfg["hc_low_per_m2"], cfg["hc_high_per_m2"]
            if hc_per_m2 > high_std + 1.0:
                hc_details.append(
                    f"• 当前氢化可的松：{hc_total_mg:g} mg/天（折合 [b]{hc_per_m2:.1f} mg/m²/天[/b]），"
                    f"高于本阶段常规上限（{low_std:g}～{high_std:g} mg/m²/天）。"
                )
            elif hc_per_m2 < low_std - 1.0:
                hc_details.append(
                    f"• 当前氢化可的松：{hc_total_mg:g} mg/天（折合 [b]{hc_per_m2:.1f} mg/m²/天[/b]），"
                    f"低于本阶段常规下限（{low_std:g}～{high_std:g} mg/m²/天）。"
                )
            else:
                hc_details.append(
                    f"• 当前氢化可的松：{hc_total_mg:g} mg/天（折合 [b]{hc_per_m2:.1f} mg/m²/天[/b]），"
                    f"处于本阶段指南推荐区间（{low_std:g}～{high_std:g} mg/m²/天）。"
                )
        else:
            hc_details.append(f"• 当前氢化可的松总剂量：[b]{hc_total_mg:g} mg/天[/b]。")

    # 2. 17-OHP 判读（有质谱优先用质谱！）
    primary_ohp_nmol = None
    primary_ohp_source = None
    if ohp_ms_nmol is not None:
        primary_ohp_nmol = ohp_ms_nmol
        primary_ohp_source = "质谱 17-OHP"
    elif ohp_conv_nmol is not None:
        primary_ohp_nmol = ohp_conv_nmol
        primary_ohp_source = "常规 17-OHP"

    if ohp_ms_nmol is not None and ohp_conv_nmol is not None:
        diff_ratio = (ohp_conv_nmol / ohp_ms_nmol) if ohp_ms_nmol > 0.1 else 1.0
        note_cross = "（常规发光法受类固醇前体交叉反应影响常偏高，已优先按更精准的质谱法判读）" if diff_ratio > 1.35 else "（已优先按质谱法金标准判读）"
        hc_details.append(
            f"• 双 17-OHP 对比：质谱法 [b]{ohp_ms_nmol:.1f} nmol/L[/b] ｜ 常规法 {ohp_conv_nmol:.1f} nmol/L {note_cross}。"
        )

    if primary_ohp_nmol is not None:
        if draw_timing == "pre_dose":
            if primary_ohp_nmol < 3.0:
                hc_signals.append(+2)
                hc_details.append(
                    f"• {primary_ohp_source}（清晨服药前）：[b][color=B91C1C]{primary_ohp_nmol:.1f} nmol/L（过低/被过度压制）[/color][/b] "
                    "→ 提示氢化可的松药量偏高！指南强调不宜将 17-OHP 压至完全正常低值（理想约 6～36 nmol/L），以免抑制生长。"
                )
            elif primary_ohp_nmol < 6.0:
                hc_signals.append(+1)
                hc_details.append(
                    f"• {primary_ohp_source}（清晨服药前）：[b][color=B45309]{primary_ohp_nmol:.1f} nmol/L（偏低限）[/color][/b] "
                    "→ 压制偏紧，需结合生长速度与雄烯二酮警惕药量略偏高（理想目标约 6～36 nmol/L）。"
                )
            elif primary_ohp_nmol <= 36.0:
                hc_signals.append(0)
                hc_details.append(
                    f"• {primary_ohp_source}（清晨服药前）：[b][color=0F766E]{primary_ohp_nmol:.1f} nmol/L（控制理想）[/color][/b] "
                    "→ 处于指南推荐的略高于正常上限目标区间（约 6～36 nmol/L）。"
                )
            elif primary_ohp_nmol <= 60.0:
                hc_signals.append(-1)
                hc_details.append(
                    f"• {primary_ohp_source}（清晨服药前）：[b][color=B45309]{primary_ohp_nmol:.1f} nmol/L（轻中度偏高）[/color][/b] "
                    "→ 高于清晨理想窗口（6～36 nmol/L），提示氢化可的松总量略偏低或晚间药覆盖不足。"
                )
            else:
                hc_signals.append(-2)
                hc_details.append(
                    f"• {primary_ohp_source}（清晨服药前）：[b][color=B91C1C]{primary_ohp_nmol:.1f} nmol/L（明显升高）[/color][/b] "
                    "→ 显著高于目标区间，提示氢化可的松药量偏低（也请排查近期是否有漏服或感冒应激）。"
                )
        else:
            # 服药后抽血
            if primary_ohp_nmol < 1.5:
                hc_signals.append(+1)
                hc_details.append(
                    f"• {primary_ohp_source}（服药后）：[b][color=B45309]{primary_ohp_nmol:.1f} nmol/L（压制较深）[/color][/b] "
                    "→ 服药后血药高峰期会显著压低 17-OHP，若持续极低需警惕单次或总药量偏高；建议下次固定在清晨服早药前抽血。"
                )
            elif primary_ohp_nmol <= 22.0:
                hc_signals.append(0)
                hc_details.append(
                    f"• {primary_ohp_source}（服药后）：[b][color=0F766E]{primary_ohp_nmol:.1f} nmol/L（服药后可接受范围）[/color][/b] "
                    "→ 建议后续尽量统一在清晨服早药前空腹采血，以便更准确评估全天覆盖情况。"
                )
            else:
                hc_signals.append(-2)
                hc_details.append(
                    f"• {primary_ohp_source}（服药后）：[b][color=B91C1C]{primary_ohp_nmol:.1f} nmol/L（服药后仍偏高）[/color][/b] "
                    "→ 服药后未能有效压制，提示氢化可的松药量偏低。"
                )

    # 3. 雄烯二酮 (AD, ng/mL)
    if ad_ng_ml is not None:
        if ad_uln >= 0.40 and ad_ng_ml < 0.15 * ad_uln:
            hc_signals.append(+1)
            hc_details.append(
                f"• 雄烯二酮 (AD)：[b][color=B45309]{ad_ng_ml:.2f} ng/mL（明显偏低，参考上限 {ad_uln:g}）[/color][/b] "
                "→ 肾上腺雄激素被深度压制，倾向提示氢化可的松药量偏高。"
            )
        elif ad_ng_ml <= 1.25 * ad_uln:
            hc_signals.append(0)
            hc_details.append(
                f"• 雄烯二酮 (AD)：[b][color=0F766E]{ad_ng_ml:.2f} ng/mL（控制达标，参考上限 {ad_uln:g}）[/color][/b] "
                "→ 处于正常至略高于上限的理想控制范围。"
            )
        elif ad_ng_ml <= 2.0 * ad_uln:
            hc_signals.append(-1)
            hc_details.append(
                f"• 雄烯二酮 (AD)：[b][color=B45309]{ad_ng_ml:.2f} ng/mL（偏高，参考上限 {ad_uln:g}）[/color][/b] "
                "→ 高雄激素控制欠佳，提示氢化可的松药量偏低。"
            )
        else:
            hc_signals.append(-2)
            hc_details.append(
                f"• 雄烯二酮 (AD)：[b][color=B91C1C]{ad_ng_ml:.2f} ng/mL（显著升高，参考上限 {ad_uln:g}）[/color][/b] "
                "→ 雄激素明显超标，提示氢化可的松药量偏低，需警惕骨龄加速。"
            )

    # 4. 睾酮 (Testosterone)
    if testo_nmol is not None:
        disp_val = f"{testo_raw:g} {testo_unit}"
        if sex == "male" and stage_key in ("puberty", "adult"):
            hc_details.append(
                f"• 睾酮 (T)：{disp_val}（青春期及成年男性睾酮主要由睾丸分泌，请以雄烯二酮和 17-OHP 判断肾上腺控制）。"
            )
        else:
            if testo_nmol > 1.20 * testo_uln_nmol:
                hc_signals.append(-2)
                hc_details.append(
                    f"• 睾酮 (T)：[b][color=B91C1C]{disp_val}（高于参考上限）[/color][/b] "
                    "→ 提示肾上腺源性雄激素未完全压住，倾向氢化可的松药量偏低。"
                )
            else:
                hc_signals.append(0)
                hc_details.append(f"• 睾酮 (T)：[b][color=0F766E]{disp_val}（正常范围内）[/color][/b] → 雄激素控制良好。")

    # 5. ACTH (pg/mL) —— 辅助权重（指南强调不单纯追逐压低 ACTH）
    if acth_pg_ml is not None:
        if draw_timing == "pre_dose" and acth_pg_ml < 8.0:
            hc_signals.append(+1)
            hc_details.append(
                f"• ACTH：[b][color=B45309]{acth_pg_ml:.1f} pg/mL（清晨偏低）[/color][/b] "
                "→ 清晨服药前 ACTH 被完全抑制，辅助提示糖皮质激素可能偏高。"
            )
        elif acth_pg_ml <= 180.0:
            hc_details.append(
                f"• ACTH：{acth_pg_ml:.1f} pg/mL（ACTH 呈脉冲分泌波动较大，指南不建议单纯为压低 ACTH 而盲目加药）。"
            )
        else:
            hc_signals.append(-1)
            hc_details.append(
                f"• ACTH：[b][color=B45309]{acth_pg_ml:.1f} pg/mL（明显升高）[/color][/b] "
                "→ 清晨垂体驱动较强，需结合 17-OHP 与雄烯二酮评估药量或晚间分次是否不足。"
            )

    # 6. 骨龄差 (BA - CA) 与年化长高速度
    if bone_age_diff is not None and stage_key != "adult":
        if bone_age_diff >= 1.5:
            hc_signals.append(-1)
            hc_details.append(
                f"• 骨龄评估：骨龄 {bone_age:g} 岁 vs 实际年龄 {age_years:.1f} 岁（[b][color=B91C1C]超前 +{bone_age_diff:.1f} 岁[/color][/b]）"
                " → 提示既往雄激素暴露偏高，需核查药量是否偏低。"
            )
        elif bone_age_diff <= -1.5:
            hc_signals.append(+1)
            hc_details.append(
                f"• 骨龄评估：骨龄 {bone_age:g} 岁 vs 实际年龄 {age_years:.1f} 岁（[b][color=B45309]落后 {bone_age_diff:.1f} 岁[/color][/b]）"
                " → 若同时伴长高变慢，需警惕长期激素偏高抑制生长。"
            )
        else:
            hc_details.append(
                f"• 骨龄评估：骨龄 {bone_age:g} 岁 vs 实际年龄 {age_years:.1f} 岁（差值 {bone_age_diff:+.1f} 岁，匹配良好）。"
            )

    if growth_velocity_cm_yr is not None and stage_key in ("infant", "child"):
        min_gv = cfg["min_growth_cm_yr"]
        if growth_velocity_cm_yr < min_gv:
            hc_signals.append(+2)
            hc_details.append(
                f"• 年化长高速度：[b][color=B91C1C]{growth_velocity_cm_yr:.1f} cm/年（生长偏慢，低于 {min_gv:g} cm/年）[/color][/b] "
                "→ 高度警惕氢化可的松药量偏高抑制线性生长！"
            )
        elif stage_key == "child" and growth_velocity_cm_yr > 9.0:
            hc_signals.append(-1)
            hc_details.append(
                f"• 年化长高速度：[b][color=B45309]{growth_velocity_cm_yr:.1f} cm/年（青春期前生长过快）[/color][/b] "
                "→ 警惕雄激素未压住导致的骨龄加速透支。"
            )
        else:
            hc_details.append(f"• 年化长高速度：[b][color=0F766E]{growth_velocity_cm_yr:.1f} cm/年（速度正常）[/color][/b]。")

    # 汇总氢化可的松判读结论
    has_high_hc = any(s > 0 for s in hc_signals)
    has_low_hc = any(s < 0 for s in hc_signals)
    if not hc_signals:
        hc_verdict = "insufficient"
        hc_title = "未填写足够的糖皮质评估指标（请至少填写 17-OHP 或雄烯二酮）"
    elif has_high_hc and has_low_hc:
        hc_verdict = "mixed"
        hc_title = "指标存在分歧（例如总药量不低但清晨指标高，可能与服药分次比例、采血时间或漏服有关，请由专科医生复核）"
    elif sum(hc_signals) >= 2 or (sum(hc_signals) == 1 and all(s >= 0 for s in hc_signals)):
        hc_verdict = "high"
        hc_title = "疑似【氢化可的松药量偏高】（存在过度抑制风险，请咨询医生是否下调）"
    elif sum(hc_signals) <= -2 or (sum(hc_signals) == -1 and all(s <= 0 for s in hc_signals)):
        hc_verdict = "low"
        hc_title = "疑似【氢化可的松药量偏低】（高雄激素/前体压制不足，请咨询医生是否调整）"
    else:
        hc_verdict = "ok"
        hc_title = "【氢化可的松药量合适】（当前核心指标处于理想控制范围）"

    # =====================================================
    # 二、 氟氢可的松（盐皮质激素）多维信号评估
    # =====================================================
    fc_signals: List[int] = []
    fc_details: List[str] = []

    if fc_daily_mg is not None:
        fc_details.append(f"• 当前氟氢可的松剂量：[b]{fc_daily_mg:g} mg/天[/b]（指南常规范围 0.05～0.20 mg/天）。")

    # 1. 肾素浓度
    if renin_val is not None:
        r_unit = record.get("renin_unit") or "μIU/mL"
        if renin_val < renin_lln:
            fc_signals.append(+2)
            fc_details.append(
                f"• 肾素浓度：[b][color=B91C1C]{renin_val:g} {r_unit}（低于参考下限 {renin_lln:g}，被过度抑制）[/color][/b] "
                "→ 提示氟氢可的松（或补盐）药量偏高！指南建议肾素保持在正常中上限附近。"
            )
        elif renin_val < renin_lln + 0.30 * (renin_uln - renin_lln):
            fc_signals.append(+1)
            fc_details.append(
                f"• 肾素浓度：[b][color=B45309]{renin_val:g} {r_unit}（正常偏低区，参考 {renin_lln:g}～{renin_uln:g}）[/color][/b] "
                "→ 压制略紧，若同时伴血压偏高则提示氟氢可的松略偏高。"
            )
        elif renin_val <= 1.30 * renin_uln:
            fc_signals.append(0)
            fc_details.append(
                f"• 肾素浓度：[b][color=0F766E]{renin_val:g} {r_unit}（控制理想，参考 {renin_lln:g}～{renin_uln:g}）[/color][/b] "
                "→ 处于指南推荐的正常中上限至轻度偏高范围。"
            )
        else:
            fc_signals.append(-2)
            fc_details.append(
                f"• 肾素浓度：[b][color=B91C1C]{renin_val:g} {r_unit}（明显升高，参考上限 {renin_uln:g}）[/color][/b] "
                "→ 提示体内盐皮质激素或钠盐补充不足（氟氢可的松药量偏低）。"
            )

    # 2. 血电解质（血钠 Na+、血钾 K+）
    if na_mmol is not None or k_mmol is not None:
        k_high = cfg["k_high"]
        if (na_mmol is not None and na_mmol < 130.0) or (k_mmol is not None and k_mmol >= 6.0):
            urgent_alerts.append(
                "紧急警示：血钠显著偏低 (<130) 或血钾显著升高 (≥6.0)，高度警惕失盐型肾上腺危象，请立即就医处理！"
            )

        low_na = na_mmol is not None and na_mmol < 135.0
        high_na = na_mmol is not None and na_mmol > 145.0
        high_k = k_mmol is not None and k_mmol > k_high
        low_k = k_mmol is not None and k_mmol < 3.5

        na_str = f"血钠 {na_mmol:.1f} mmol/L" if na_mmol is not None else "血钠未填"
        k_str = f"血钾 {k_mmol:.2f} mmol/L" if k_mmol is not None else "血钾未填"

        if low_na or high_k:
            fc_signals.append(-2)
            fc_details.append(
                f"• 血电解质：[b][color=B91C1C]{na_str}，{k_str}（低钠/高钾失盐倾向）[/color][/b] "
                "→ 强烈提示氟氢可的松药量偏低（小婴儿还需核查每日氯化钠补盐量是否足够）。"
            )
        elif high_na or low_k:
            fc_signals.append(+2)
            fc_details.append(
                f"• 血电解质：[b][color=B91C1C]{na_str}，{k_str}（高钠/低钾潴留倾向）[/color][/b] "
                "→ 强烈提示氟氢可的松药量偏高！"
            )
        else:
            fc_signals.append(0)
            fc_details.append(f"• 血电解质：[b][color=0F766E]{na_str}，{k_str}（水盐电解质正常平衡）[/color][/b]。")

    # 3. 血压 (SBP / DBP)
    if sbp is not None or dbp is not None:
        sbp_lim, dbp_lim = cfg["bp_high"]
        bp_str = f"{sbp:.0f}/{dbp:.0f} mmHg" if (sbp is not None and dbp is not None) else f"收缩压 {sbp or '-'} / 舒张压 {dbp or '-'} mmHg"
        if (sbp is not None and sbp >= sbp_lim) or (dbp is not None and dbp >= dbp_lim):
            fc_signals.append(+2)
            fc_details.append(
                f"• 血压：[b][color=B91C1C]{bp_str}（高于本年龄段警戒线 {sbp_lim:.0f}/{dbp_lim:.0f}）[/color][/b] "
                "→ 警惕氟氢可的松药量偏高导致水钠潴留性高血压（儿童哭闹也会短暂升压，建议安静状态复测确认）。"
            )
        elif sbp is not None and sbp < cfg["bp_low_sbp"]:
            fc_signals.append(-1)
            fc_details.append(
                f"• 血压：[b][color=B45309]{bp_str}（收缩压偏低）[/color][/b] "
                "→ 需结合电解质与精神状态排查是否存在血容量或盐皮质激素不足。"
            )
        else:
            fc_signals.append(0)
            fc_details.append(f"• 血压：[b][color=0F766E]{bp_str}（血压正常）[/color][/b]。")

    # 汇总氟氢可的松判读结论
    has_high_fc = any(s > 0 for s in fc_signals)
    has_low_fc = any(s < 0 for s in fc_signals)
    if not fc_signals:
        fc_verdict = "insufficient"
        fc_title = "未填写盐皮质评估指标（失盐型请填写肾素浓度、血钠/血钾或血压）"
    elif has_high_fc and has_low_fc:
        fc_verdict = "mixed"
        fc_title = "盐皮质相关指标存在分歧（例如抽血哭闹升压但肾素仍高，请结合安静血压与电解质由医生复核）"
    elif sum(fc_signals) >= 1 and has_high_fc:
        fc_verdict = "high"
        fc_title = "疑似【氟氢可的松药量偏高】（水钠潴留/肾素受抑倾向，请咨询医生是否下调）"
    elif sum(fc_signals) <= -1 and has_low_fc:
        fc_verdict = "low"
        fc_title = "疑似【氟氢可的松（或补盐）偏低】（盐皮质不足倾向，请咨询医生是否上调）"
    else:
        fc_verdict = "ok"
        fc_title = "【氟氢可的松药量合适】（肾素、电解质与血压平衡良好）"

    return {
        "hc_verdict": hc_verdict,
        "hc_title": hc_title,
        "hc_details": hc_details,
        "fc_verdict": fc_verdict,
        "fc_title": fc_title,
        "fc_details": fc_details,
        "urgent_alerts": urgent_alerts,
        "metrics": {
            "bsa": bsa,
            "bmi": bmi,
            "age_years": age_years,
            "hc_total_mg": hc_total_mg,
            "hc_per_m2": hc_per_m2,
            "fc_daily_mg": fc_daily_mg,
            "bone_age_yr": bone_age,
            "bone_age_diff": bone_age_diff,
            "growth_velocity_cm_yr": growth_velocity_cm_yr,
            "ohp_ms_nmol": ohp_ms_nmol,
            "ohp_conv_nmol": ohp_conv_nmol,
            "ad_ng_ml": ad_ng_ml,
            "testo_nmol": testo_nmol,
            "acth_pg_ml": acth_pg_ml,
            "renin_val": renin_val,
            "na_mmol": na_mmol,
            "k_mmol": k_mmol,
            "sbp": sbp,
            "dbp": dbp,
        },
    }


VERDICT_COLOR_MAP = {
    "high": "B91C1C",          # 醒目红（偏高过量）
    "low": "D97706",           # 琥珀橙（偏低不足）
    "ok": "0F766E",            # 医疗绿（控制合适）
    "mixed": "7C3AED",         # 紫色（指标分歧需复核）
    "insufficient": "64748B",  # 灰蓝（未填指标）
}


def format_evaluation_markup(eval_res: dict) -> str:
    """将化验单药量评估结果格式化为 Kivy Markup 富文本。"""
    lines: List[str] = []

    for alert in eval_res.get("urgent_alerts", []):
        lines.append(f"[b][color=DC2626]【!! {alert} !!】[/color][/b]")
        lines.append("")

    m = eval_res["metrics"]
    summary_parts = []
    if m["age_years"] is not None:
        summary_parts.append(f"实际年龄：{format_age_human(m['age_years'])}")
    if m["bsa"] is not None:
        summary_parts.append(f"BSA：{m['bsa']:.2f} m²")
    if m["bmi"] is not None:
        summary_parts.append(f"BMI：{m['bmi']:.1f} kg/m²")

    if summary_parts:
        lines.append("[b][color=1E3A8A]【本次体格衍生指标】[/color][/b]")
        lines.append("  ｜  ".join(summary_parts))
        lines.append("")

    hc_color = VERDICT_COLOR_MAP.get(eval_res["hc_verdict"], "1E293B")
    lines.append("[b][color=1E3A8A]【一、氢化可的松（糖皮质激素）评估结论】[/color][/b]")
    lines.append(f"[b][color={hc_color}]▶ {eval_res['hc_title']}[/color][/b]")
    for item in eval_res["hc_details"]:
        lines.append(item)
    lines.append("")

    fc_color = VERDICT_COLOR_MAP.get(eval_res["fc_verdict"], "1E293B")
    lines.append("[b][color=1E3A8A]【二、氟氢可的松（盐皮质激素）评估结论】[/color][/b]")
    lines.append(f"[b][color={fc_color}]▶ {eval_res['fc_title']}[/color][/b]")
    for item in eval_res["fc_details"]:
        lines.append(item)
    lines.append("")

    lines.append(
        "[color=64748B]重要说明：以上判读基于国内外 21-OHD 诊治指南目标区间自动生成，仅供复诊沟通与家庭记录参考；"
        "切勿自行增减激素，请务必以小儿内分泌/内分泌专科医师面诊医嘱为准！[/color]"
    )
    return "\n".join(lines)
