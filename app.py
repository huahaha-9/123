import streamlit as st
import pandas as pd
from ortools.sat.python import cp_model
from datetime import datetime, timedelta

st.set_page_config(page_title="智能藥局排班系統", layout="wide")

st.title("🏥 智能藥局排班系統 (Streamlit + CP-SAT)")

# -----------------------------------------------------------------------------
# 1. 前端參數設定 (Sidebar)
# -----------------------------------------------------------------------------
st.sidebar.header("⚙️ 1. 基本與營業設定")
days = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]

# 營業時間與特殊日
operating_hours_weekday = st.sidebar.text_input("平日營業時間 (週一~週五)", "09:00-22:00")
operating_hours_weekend = st.sidebar.text_input("假日營業時間 (週六~週日)", "09:00-22:30")
special_days = st.sidebar.multiselect("特殊日選擇", days, default=["週六", "週日"])

st.sidebar.header("👥 2. 班別人力需求設定")
req_mon_fri_m = st.sidebar.number_input("平日 早班需求人數", min_value=0, value=2)
req_mon_fri_a = st.sidebar.number_input("平日 中班需求人數", min_value=0, value=0)
req_mon_fri_e = st.sidebar.number_input("平日 晚班需求人數", min_value=0, value=3)

req_spec_m = st.sidebar.number_input("特殊日 早班需求人數", min_value=0, value=2)
req_spec_a = st.sidebar.number_input("特殊日 中班需求人數", min_value=0, value=1)
req_spec_e = st.sidebar.number_input("特殊日 晚班需求人數", min_value=0, value=3)

st.sidebar.header("🔓 3. 軟性規範解鎖順位 (數字越小越優先解鎖/放寬)")
p_one_shift_per_day = st.sidebar.number_input("同一天人力不重複", value=1)
p_one_rest_one_off = st.sidebar.number_input("一例一休 (一週至少休2天)", value=2)
p_no_e_to_m = st.sidebar.number_input("晚班不能接早班", value=3)
p_demand_match = st.sidebar.number_input("滿足基本排班人數需求", value=4)
p_min_2_on_duty = st.sidebar.number_input("任一營業時間不可僅1人", value=5)

# 人力名冊設定
employees = {
    'F1': {'type': 'FT', 'is_pharmacist': True,  'is_senior': True,  'target_days': 5, 'hours_per_shift': 8.0, 'can_reduce': False},
    'F2': {'type': 'FT', 'is_pharmacist': True,  'is_senior': True,  'target_days': 5, 'hours_per_shift': 8.0, 'can_reduce': False},
    'F3': {'type': 'FT', 'is_pharmacist': False, 'is_senior': True,  'target_days': 5, 'hours_per_shift': 8.0, 'can_reduce': False},
    'F4': {'type': 'FT', 'is_pharmacist': False, 'is_senior': False, 'target_days': 5, 'hours_per_shift': 8.0, 'can_reduce': False},
    'P1': {'type': 'PT', 'is_pharmacist': False, 'is_senior': True,  'target_days': 4, 'hours_per_shift': 7.0, 'can_reduce': True},
    'P2': {'type': 'PT', 'is_pharmacist': False, 'is_senior': True,  'target_days': 4, 'hours_per_shift': 7.0, 'can_reduce': True},
    'P3': {'type': 'PT', 'is_pharmacist': False, 'is_senior': False, 'target_days': 4, 'hours_per_shift': 7.0, 'can_reduce': False},
    'P4': {'type': 'PT', 'is_pharmacist': False, 'is_senior': False, 'target_days': 4, 'hours_per_shift': 7.0, 'can_reduce': False},
    'P5': {'type': 'PT', 'is_pharmacist': False, 'is_senior': False, 'target_days': 4, 'hours_per_shift': 7.0, 'can_reduce': False},
}

# -----------------------------------------------------------------------------
# 2. 排班條件定義 (預設輸入與自訂)
# -----------------------------------------------------------------------------
st.subheader("📋 目前班別與人員規則設定")

shifts = ["M", "A", "E", "MT", "OFF"] 
# M: 早班, A: 中班, E: 晚班, MT: 會議班, OFF: 休假
shift_names = {"M": "早班", "A": "中班", "E": "晚班", "MT": "會議班", "OFF": "休假"}

col1, col2 = st.columns(2)

with col1:
    st.write("#### 📌 排假與預約班別 (Leave & Specific Shifts)")
    # 範例模擬：F1 8/12(週三) 休、P2 8/13-14(週四五) 休、F3 8/15-17(週六日一) 休、F2 8/12(週三) 早班
    requests = {
        ('F1', '週三'): 'OFF',
        ('P2', '週四'): 'OFF',
        ('P2', '週五'): 'OFF',
        ('F3', '週六'): 'OFF',
        ('F3', '週日'): 'OFF',
        ('F3', '週一'): 'OFF',
        ('F2', '週三'): 'M',
        ('F1', '週五'): 'MT', # 8/14 會議班
    }
    st.json(requests)

with col2:
    st.write("#### 📌 固定班與偏好 (Fixed Shifts & Preferences)")
    # 固定班: P3固定晚班, P4固定休週日
    fixed_shifts = {
        ('P3', '週一'): 'E', ('P3', '週二'): 'E', ('P3', '週三'): 'E', ('P3', '週四'): 'E', ('P3', '週五'): 'E', ('P3', '週六'): 'E',
        ('P4', '週日'): 'OFF'
    }
    # 偏好：F4偏好早班、P2偏好休週四、P5偏好週三早班
    preferences = [
        ('F4', 'ALL', 'M'),
        ('P2', '週四', 'OFF'),
        ('P5', '週三', 'M')
    ]
    st.write("**固定班別**:", fixed_shifts)
    st.write("**偏好設定**:", preferences)

# -----------------------------------------------------------------------------
# 3. CP-SAT 求解核心引擎
# -----------------------------------------------------------------------------
def solve_schedule():
    model = cp_model.CpModel()
    
    # 變數定義: x[emp, day, shift] -> Boolean
    x = {}
    for emp in employees:
        for day in days:
            for shift in shifts:
                x[emp, day, shift] = model.NewBoolVar(f'x_{emp}_{day}_{shift}')

    # 1. 每日每人只能剛好排一個狀態
    for emp in employees:
        for day in days:
            model.AddExactlyOne(x[emp, day, shift] for shift in shifts)

    # 2. 排班鐵律 1: 兩班之間間隔 11 小時 (晚班 E 接 隔天早班/會議班 M/MT 禁忌)
    for emp in employees:
        for d in range(len(days) - 1):
            today = days[d]
            next_day = days[d+1]
            # 晚班結束接隔天早班或早晨會議班違規
            model.Add(x[emp, today, 'E'] + x[emp, next_day, 'M'] <= 1)
            model.Add(x[emp, today, 'E'] + x[emp, next_day, 'MT'] <= 1)

    # 3. 排班鐵律 2: 一個現場班別不能全部都是 PT (至少要有一位 FT)
    for day in days:
        for shift in ['M', 'A', 'E']:
            ft_on_duty = [x[emp, day, shift] for emp, info in employees.items() if info['type'] == 'FT']
            pt_on_duty = [x[emp, day, shift] for emp, info in employees.items() if info['type'] == 'PT']
            # 如果現場有 PT，則 FT 人數必須 >= 1
            # 寫法：sum(PT) > 0 => sum(FT) >= 1
            has_pt = model.NewBoolVar(f'has_pt_{day}_{shift}')
            model.Add(sum(pt_on_duty) >= 1).OnlyEnforceIf(has_pt)
            model.Add(sum(pt_on_duty) == 0).OnlyEnforceIf(has_pt.Not())
            model.Add(sum(ft_on_duty) >= 1).OnlyEnforceIf(has_pt)

    # 4. 會議班 (MT) 限制：不列入現場人力、現場藥師或成熟人力
    # 由於 MT 獨立成單獨 Shift，天然不參與 M, A, E 的現場人數與屬性計算，規範已達成。
    for e, info in employees.items():

        off_days = sum(x[e, d, 'OFF'] for d in days)

    if info['type'] == 'FT':
        # 正職固定休 2 天
        model.Add(off_days == 2)

    else:
        # 兼職休 3~5 天
        model.Add(off_days >= 3)
        model.Add(off_days <= 5)

# ------------------------------------------------------------
# （可選）依 target_days 限制實際上班天數
# ------------------------------------------------------------
for e, info in employees.items():

    work_days = sum(
        x[e, d, s]
        for d in days
        for s in shifts
        if s != 'OFF'
    )

    model.Add(work_days == info['target_days'])

    # 5. 硬性/軟性 constraints 與軟性權重 penalities
    penalties = []

    # 排假與固定班強行帶入
    for (emp, day), shift in {**requests, **fixed_shifts}.items():
        if emp in employees and day in days:
            model.Add(x[emp, day, shift] == 1)

    # 每日需求人數滿足 (軟性/硬性混合調整)
    for day in days:
        is_spec = day in special_days
        req_m = req_spec_m if is_spec else req_mon_fri_m
        req_a = req_spec_a if is_spec else req_mon_fri_a
        req_e = req_spec_e if is_spec else req_mon_fri_e

        # 班別需求人數
        for shift, req_num in [('M', req_m), ('A', req_a), ('E', req_e)]:
            duty_count = sum(x[emp, day, shift] for emp in employees)
            # 盡量等於需求
            diff = model.NewIntVar(-10, 10, f'diff_{day}_{shift}')
            model.Add(diff == duty_count - req_num)
            abs_diff = model.NewIntVar(0, 10, f'abs_diff_{day}_{shift}')
            model.AddAbsEquality(abs_diff, diff)
            penalties.append(abs_diff * (100 * p_demand_match))

    # 人力配置準則:
    # 1. 每一班(M, A, E)至少一位成熟人力
    for day in days:
        for shift in ['M', 'A', 'E']:
            seniors = [x[emp, day, shift] for emp, info in employees.items() if info['is_senior']]
            # 懲罰未滿 1 人的情況
            no_senior = model.NewBoolVar(f'no_senior_{day}_{shift}')
            model.Add(sum(seniors) == 0).OnlyEnforceIf(no_senior)
            model.Add(sum(seniors) >= 1).OnlyEnforceIf(no_senior.Not())
            penalties.append(no_senior * 50)

    # 2. 藥師盡量在不同班別，且每日至少 1 位藥師
    for day in days:
        pharmacists_m = sum(x[emp, day, 'M'] for emp, info in employees.items() if info['is_pharmacist'])
        pharmacists_e = sum(x[emp, day, 'E'] for emp, info in employees.items() if info['is_pharmacist'])
        pharmacists_day = pharmacists_m + pharmacists_e
        
        no_pharma = model.NewBoolVar(f'no_pharma_{day}')
        model.Add(pharmacists_day == 0).OnlyEnforceIf(no_pharma)
        model.Add(pharmacists_day >= 1).OnlyEnforceIf(no_pharma.Not())
        penalties.append(no_pharma * 500) # 缺乏藥師跳出高額懲罰/警示

    # 偏好極小化懲罰
    for emp, p_day, p_shift in preferences:
        target_days = days if p_day == 'ALL' else [p_day]
        for d in target_days:
            penalties.append((1 - x[emp, d, p_shift]) * 10)

    # 目標：懲罰最小化
    model.Minimize(sum(penalties))

    # 求解器執行
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    status = solver.Solve(model)

    return status, solver, x

# -----------------------------------------------------------------------------
# 4. 主程式觸發與結果呈現
# -----------------------------------------------------------------------------
if st.button("🚀 開始智慧排班求解", type="primary"):
    status, solver, x = solve_schedule()

    if status == cp_model.OPTIMAL or status == cp_model.FEASIBLE:
        st.success("🎉 成功生成最佳班表！")

        # 建構班表 DataFrame
        schedule_data = []
        emp_work_hours = {emp: 0.0 for emp in employees}
        emp_work_days = {emp: 0 for emp in employees}
        daily_total_hours = {day: 0.0 for day in days}

        for emp, info in employees.items():
            row = {"員工": emp, "身份": info['type'], "藥師": "Yes" if info['is_pharmacist'] else "No"}
            for day in days:
                assigned_shift = "OFF"
                for shift in shifts:
                    if solver.Value(x[emp, day, shift]) == 1:
                        assigned_shift = shift
                        break
                
                display_text = shift_names[assigned_shift]
                
                # 計算工時 (會議班不算入現場時數，但算個人工時與天數)
                shift_hours = 0.0
                if assigned_shift in ['M', 'A', 'E']:
                    shift_hours = info['hours_per_shift']
                    daily_total_hours[day] += shift_hours
                    emp_work_hours[emp] += shift_hours
                    emp_work_days[emp] += 1
                elif assigned_shift == 'MT':
                    shift_hours = 8.0 # 會議班計入個人工時 8小時
                    emp_work_hours[emp] += shift_hours
                    emp_work_days[emp] += 1
                    display_text = "會議班(8h)"

                row[day] = display_text
            
            row["週總時數(h)"] = emp_work_hours[emp]
            row["出勤天數"] = emp_work_days[emp]
            schedule_data.append(row)

        df_schedule = pd.DataFrame(schedule_data)

        # 呈現班表
        st.write("### 📅 本週總體排班結果")
        st.dataframe(df_schedule, use_container_width=True)

        # 呈現統計資訊
        st.write("### 📊 人力與時數數據統計")
        col_stat1, col_stat2 = st.columns(2)

        with col_stat1:
            st.write("#### 🔹 每日現場總上班時數")
            df_daily = pd.DataFrame([daily_total_hours])
            st.dataframe(df_daily)

        with col_stat2:
            st.write("#### 🔹 FT / PT 分組工時統計")
            ft_hours = sum(emp_work_hours[e] for e, i in employees.items() if i['type'] == 'FT')
            pt_hours = sum(emp_work_hours[e] for e, i in employees.items() if i['type'] == 'PT')
            st.metric("FT 正職總工時", f"{ft_hours} 小時")
            st.metric("PT 兼職總工時", f"{pt_hours} 小時")

        # 診斷提醒與警示
        st.write("### ⚠️ 系統診斷與建議警示")
        warnings = []
        for day in days:
            pharma_count = sum(1 for emp, info in employees.items() if info['is_pharmacist'] and solver.Value(x[emp, day, 'M']) + solver.Value(x[emp, day, 'E']) > 0)
            if pharma_count == 0:
                warnings.append(f"🚨 **{day}** 當日現場（早班與晚班）完全沒有藥師值班！請確認是否合規。")
        
        if warnings:
            for w in warnings:
                st.warning(w)
        else:
            st.info("✅ 每日均有確保藥師值班，無藥師缺口。")

    else:
        st.error("❌ 無法找到滿足硬性限制的排班可行解！")
        st.write("### 💡 建議診斷處置：")
        st.markdown("""
        1. **人力不足缺口**：請檢查是否有員工在同一天重複請假導致排班卡死。
        2. **彈性開放建言**：
           - 建議調整休假超過 2 天者 (如 F3) 之排假。
           - 或於前端放寬軟性規範順序（如解鎖「晚班接早班」或「降低班別人力 demand」）。
           - 嘗試開放 PT 減班機制或加入外調支援人力 (FT/PT)。
        """)
