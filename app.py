import streamlit as st
import anthropic
import json
import math
from datetime import datetime

# ── Page config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="ESG Copilot",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Session state defaults ────────────────────────────────────────────────────
defaults = {
    "page": "landing",
    "profile": {},
    "scores": {},
    "overall": None,
    "ai_summary": "",
    "ai_recs": "",
    "recommendations": [],
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ── Helpers ───────────────────────────────────────────────────────────────────
def go(page: str):
    st.session_state.page = page
    st.rerun()


def score_grade(s: int) -> tuple[str, str]:
    if s >= 80: return "🌟 Excellent",  "#1B5E20"
    if s >= 65: return "✅ Good",       "#2E7D32"
    if s >= 50: return "⚡ Average",    "#E65100"
    if s >= 35: return "⚠️ Below Avg", "#BF360C"
    return "🔴 Needs Work",             "#B71C1C"


def bar_color(s: int) -> str:
    if s >= 70: return "#2D6A4F"
    if s >= 50: return "#52B788"
    if s >= 35: return "#E9A13A"
    return "#E07B6A"


# ── Scoring engine ────────────────────────────────────────────────────────────
def calc_energy(kwh: float, emp: int, renew: str) -> int:
    per = kwh / max(emp, 1)
    if per <= 100:  raw = 90
    elif per <= 200: raw = 75
    elif per <= 400: raw = 58
    elif per <= 700: raw = 42
    elif per <= 1200: raw = 28
    else:            raw = 12
    if renew == "Mostly renewable":  raw = min(100, raw + 15)
    elif renew == "Partially (some solar/wind)": raw = min(100, raw + 7)
    return round(raw)


def calc_water(litres: float, emp: int) -> int:
    per = litres / max(emp, 1)
    if per <= 500:  return 90
    if per <= 1000: return 75
    if per <= 2000: return 60
    if per <= 4000: return 42
    if per <= 7000: return 26
    return 12


def calc_waste(kg: float, emp: int) -> int:
    per = kg / max(emp, 1)
    if per <= 5:   return 90
    if per <= 15:  return 75
    if per <= 30:  return 58
    if per <= 60:  return 40
    if per <= 100: return 24
    return 10


def calc_employee(train: str, waste_seg: str, green: str, remote: str) -> int:
    t = {"No training": 0, "Informal awareness": 15, "Formal programmes": 30}.get(train, 0)
    w = {"Not done": 0, "Partially done": 15, "Fully segregated": 30}.get(waste_seg, 0)
    g = {"No policy": 0, "Informal preference": 15, "Formal policy": 25}.get(green, 0)
    r = {"Not offered": 0, "Some flexibility": 10, "Widely offered": 15}.get(remote, 0)
    return min(100, t + w + g + r)


# ── AI helpers ────────────────────────────────────────────────────────────────
def get_client():
    try:
        return anthropic.Anthropic(api_key=st.secrets["ANTHROPIC_API_KEY"])
    except Exception:
        return None


def ai_summary(profile: dict, scores: dict, overall: int) -> str:
    client = get_client()
    if not client:
        return _fallback_summary(profile, scores, overall)
    grade, _ = score_grade(overall)
    prompt = (
        f"You are an ESG sustainability analyst. A small business completed a sustainability assessment.\n"
        f"Business: {profile['name']} ({profile['type']}), {profile['emp']} employees.\n"
        f"Scores: Energy {scores['energy']}/100, Water {scores['water']}/100, "
        f"Waste {scores['waste']}/100, Employee {scores['employee']}/100, Overall {overall}/100 ({grade}).\n"
        f"Monthly: {profile['kwh']} kWh electricity, {profile['water']}L water, {profile['waste']}kg waste. "
        f"Renewable: {profile['renew']}.\n\n"
        "Write a concise 2–3 sentence encouraging summary. Mention the strongest area, the weakest, "
        "and end with one high-impact action they could take."
    )
    try:
        msg = client.messages.create(model="claude-sonnet-4-6", max_tokens=300,
                                     messages=[{"role": "user", "content": prompt}])
        return msg.content[0].text
    except Exception:
        return _fallback_summary(profile, scores, overall)


def ai_recs_intro(profile: dict, scores: dict, overall: int) -> str:
    client = get_client()
    if not client:
        return _fallback_recs(scores, overall)
    prompt = (
        f"You are an ESG sustainability advisor for small businesses.\n"
        f"Business: {profile['name']} ({profile['type']}), {profile['emp']} employees.\n"
        f"Scores: Energy {scores['energy']}/100, Water {scores['water']}/100, "
        f"Waste {scores['waste']}/100, Employee {scores['employee']}/100, Overall {overall}/100.\n\n"
        "Write 2–3 sentences: acknowledge their standing, highlight the most urgent improvement area, "
        "and be encouraging and practical."
    )
    try:
        msg = client.messages.create(model="claude-sonnet-4-6", max_tokens=250,
                                     messages=[{"role": "user", "content": prompt}])
        return msg.content[0].text
    except Exception:
        return _fallback_recs(scores, overall)


def _fallback_summary(profile, scores, overall):
    best  = max(scores, key=scores.get)
    worst = min(scores, key=scores.get)
    names = {"energy": "energy management", "water": "water efficiency",
             "waste": "waste management", "employee": "employee practices"}
    return (f"{profile['name']} achieved an overall sustainability score of {overall}/100. "
            f"Your strongest area is {names[best]} ({scores[best]}/100). "
            f"Focusing on {names[worst]} ({scores[worst]}/100) will have the highest impact on your next assessment.")


def _fallback_recs(scores, overall):
    worst = min(scores, key=scores.get)
    names = {"energy": "energy consumption", "water": "water usage",
             "waste": "waste generation", "employee": "employee engagement"}
    return (f"Based on your score of {overall}/100, we've identified targeted actions to improve your sustainability. "
            f"Your {names[worst]} requires the most immediate attention — addressing it will have the highest impact.")


# ── Rule-based recommendations ────────────────────────────────────────────────
def build_recs(profile: dict, scores: dict) -> list[dict]:
    recs = []
    if scores["energy"] < 70:
        p = "🔴 High" if scores["energy"] < 45 else "🟡 Medium"
        recs += [
            {"priority": p, "cat": "Energy", "title": "Switch to LED Lighting",
             "benefit": "Reduce lighting electricity costs by up to 80%"},
            {"priority": p, "cat": "Energy", "title": "Install Motion Sensors",
             "benefit": "Auto-cut lighting/HVAC in unoccupied areas"},
            {"priority": "🟡 Medium", "cat": "Energy", "title": "Reduce Idle Equipment Usage",
             "benefit": "Power down equipment during off-hours — saves 10–20% energy"},
        ]
    if profile.get("renew") == "None" and scores["energy"] < 75:
        recs.append({"priority": "🟡 Medium", "cat": "Energy", "title": "Explore Solar / Renewable Energy",
                     "benefit": "Reduce bills and carbon footprint long-term"})
    if scores["water"] < 70:
        p = "🔴 High" if scores["water"] < 45 else "🟡 Medium"
        recs += [
            {"priority": p, "cat": "Water", "title": "Monitor Monthly Water Consumption",
             "benefit": "Identify leaks and usage patterns"},
            {"priority": "🟡 Medium", "cat": "Water", "title": "Install Water-Efficient Fixtures",
             "benefit": "Aerators and dual-flush toilets cut usage by 30–50%"},
            {"priority": "🟢 Low", "cat": "Water", "title": "Fix Leaks Promptly",
             "benefit": "A dripping tap wastes 5,000+ litres per year"},
        ]
    if scores["waste"] < 70:
        p = "🔴 High" if scores["waste"] < 45 else "🟡 Medium"
        recs += [
            {"priority": p, "cat": "Waste", "title": "Introduce Waste Segregation",
             "benefit": "Enable recycling & composting, reducing landfill by 50%+"},
            {"priority": "🟡 Medium", "cat": "Waste", "title": "Reduce Packaging Waste",
             "benefit": "Switch to minimal or reusable packaging"},
            {"priority": "🟢 Low", "cat": "Waste", "title": "Partner with a Recycling Agency",
             "benefit": "Professional waste handling reduces environmental impact"},
        ]
    if scores["employee"] < 70:
        if profile.get("train") == "No training":
            recs.append({"priority": "🟡 Medium", "cat": "Employee",
                         "title": "Run a Staff Sustainability Workshop",
                         "benefit": "Engaged staff implement green practices 3× more effectively"})
        if profile.get("waste_seg") != "Fully segregated":
            recs.append({"priority": "🟡 Medium", "cat": "Employee",
                         "title": "Implement Waste Segregation at Desks",
                         "benefit": "Colour-coded bins increase recycling compliance"})
        if profile.get("green") == "No policy":
            recs.append({"priority": "🟢 Low", "cat": "Employee",
                         "title": "Create a Green Procurement Policy",
                         "benefit": "Prefer eco-certified suppliers to reduce supply chain impact"})
    recs.append({"priority": "🟢 Low", "cat": "General",
                 "title": "Go Paperless for Internal Comms",
                 "benefit": "Switch to digital documents — saves trees and printing costs"})
    return recs


# ── CSS injection ─────────────────────────────────────────────────────────────
def inject_css():
    st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&display=swap');

html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

/* Hide default Streamlit chrome */
#MainMenu, footer, header { visibility: hidden; }
.block-container { padding-top: 1.5rem !important; padding-bottom: 3rem !important; }

/* Metric overrides */
[data-testid="metric-container"] {
    background: white;
    border-radius: 12px;
    padding: 1rem 1.2rem !important;
    border-top: 4px solid #52B788;
    box-shadow: 0 4px 20px rgba(26,71,49,.09);
}
[data-testid="stMetricLabel"]  { font-size: .78rem !important; font-weight: 700 !important; text-transform: uppercase; letter-spacing: .5px; color: #4A5E58 !important; }
[data-testid="stMetricValue"]  { font-size: 2rem !important; font-weight: 800 !important; color: #1A4731 !important; }

/* Buttons */
.stButton > button {
    border-radius: 50px !important;
    font-weight: 700 !important;
    border: none !important;
    padding: .55rem 1.6rem !important;
    transition: .2s;
}
.stButton > button:first-child {
    background: linear-gradient(135deg, #2D6A4F, #1A4731) !important;
    color: white !important;
}
.stButton > button:first-child:hover { transform: translateY(-1px); box-shadow: 0 6px 20px rgba(45,106,79,.4) !important; }

/* Expander */
.streamlit-expanderHeader { font-weight: 700 !important; color: #1A4731 !important; }

/* Divider */
hr { border-color: #B7E4C7 !important; }

/* Info / success boxes */
.stAlert { border-radius: 10px !important; }

/* Progress */
.stProgress > div > div > div { background: linear-gradient(90deg, #52B788, #2D6A4F) !important; border-radius: 4px !important; }

/* Sidebar */
[data-testid="stSidebar"] { background: #1A4731 !important; }
[data-testid="stSidebar"] * { color: #B7E4C7 !important; }
</style>
""", unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: LANDING
# ══════════════════════════════════════════════════════════════════════════════
def page_landing():
    st.markdown("""
<div style="background:linear-gradient(145deg,#1A4731,#0D2B1D);border-radius:16px;
            padding:3rem 2rem;text-align:center;margin-bottom:1.5rem;position:relative;overflow:hidden;">
  <div style="font-size:2.6rem;font-weight:800;letter-spacing:2px;color:#52B788;text-transform:uppercase;line-height:1.1;margin-bottom:.7rem;">
🌿 ESG COPILOT
</div>
  <div style="display:inline-block;background:rgba(82,183,136,.2);border:1.5px solid #52B788;
              color:#B7E4C7;font-size:.75rem;font-weight:700;letter-spacing:1.5px;
              text-transform:uppercase;padding:6px 18px;border-radius:40px;margin-bottom:1.2rem;">
    ✦ AI-Powered Sustainability
  </div>
  <h1 style="font-size:1.25rem;font-weight:800;color:white;
             letter-spacing:-1px;line-height:1.15;margin-bottom:.8rem;">
    Helping Small Businesses<br>Become More Sustainable
  </h1>
  <p style="color:rgba(255,255,255,.72);font-size:1.05rem;max-width:560px;margin:0 auto;">
    Assess your ESG performance, understand your impact, and get personalised AI recommendations — all in under 5 minutes.
  </p>
</div>
""", unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)
    for col, icon, title, desc in [
        (c1, "⚡", "Energy Analysis", "Benchmark your electricity and energy usage against industry norms"),
        (c2, "💧", "Water & Waste",   "Track consumption and waste generation per employee"),
        (c3, "🤖", "AI Insights",     "Personalised tips and summaries powered by Claude AI"),
        (c4, "📊", "Live Dashboard",  "Visual score cards, charts, and progress indicators"),
    ]:
        col.markdown(f"""
<div style="background:white;border-radius:12px;padding:1.2rem;
            border-top:3px solid #52B788;box-shadow:0 4px 16px rgba(26,71,49,.08);
            height:100%;margin-bottom:.5rem;">
  <div style="font-size:1.6rem;margin-bottom:.5rem;">{icon}</div>
  <h4 style="color:#1A4731;margin:0 0 .3rem;font-size:.95rem;">{title}</h4>
  <p style="color:#4A5E58;font-size:.82rem;margin:0;">{desc}</p>
</div>""", unsafe_allow_html=True)

    st.markdown("<br>", unsafe_allow_html=True)
    col_btn, _ = st.columns([1, 3])
    with col_btn:
        if st.button("🚀  Get Started →", use_container_width=True):
            go("profile")

    st.caption("No account needed · Free to use · Your data stays local to this session")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: PROFILE
# ══════════════════════════════════════════════════════════════════════════════
def page_profile():
    st.markdown("### 🏢 Business Profile")
    st.caption("Step 1 of 4 — Tell us about your business")
    st.progress(0.25)
    st.markdown("---")

    with st.form("profile_form"):
        st.markdown("#### Basic Information")
        c1, c2 = st.columns(2)
        name = c1.text_input("Business Name *", placeholder="e.g. Green Leaf Café")
        btype = c2.selectbox("Business Type *", [
            "", "Café / Coffee Shop", "Restaurant", "Retail Store",
            "Office / Professional Service", "Manufacturing / Workshop",
            "Hotel / Accommodation", "Salon / Beauty", "Other SME"])
        c3, c4 = st.columns(2)
        emp  = c3.number_input("Number of Employees *", min_value=1, value=None, placeholder="e.g. 8")
        city = c4.text_input("City (optional)", placeholder="e.g. Mumbai")

        st.markdown("#### ⚡ Energy & Resources")
        c5, c6 = st.columns(2)
        kwh   = c5.number_input("Monthly Electricity (kWh) *", min_value=0.0, value=None, placeholder="e.g. 1200")
        water = c6.number_input("Monthly Water Use (Litres) *",  min_value=0.0, value=None, placeholder="e.g. 8000")
        c7, c8 = st.columns(2)
        waste = c7.number_input("Monthly Waste Generated (kg) *", min_value=0.0, value=None, placeholder="e.g. 150")
        renew = c8.selectbox("Renewable Energy Used?", ["None", "Partially (some solar/wind)", "Mostly renewable"])

        st.markdown("#### 👥 Employee Practices")
        c9, c10 = st.columns(2)
        train     = c9.selectbox("Staff sustainability training?",
                                  ["No training", "Informal awareness", "Formal programmes"])
        waste_seg = c10.selectbox("Waste segregation at work?",
                                   ["Not done", "Partially done", "Fully segregated"])
        c11, c12 = st.columns(2)
        green  = c11.selectbox("Green procurement policy?",
                                ["No policy", "Informal preference", "Formal policy"])
        remote = c12.selectbox("Remote / flexible working?",
                                ["Not offered", "Some flexibility", "Widely offered"])

        submitted = st.form_submit_button("Calculate My Sustainability Score →", use_container_width=True)

    if submitted:
        errors = []
        if not name:    errors.append("Business name is required.")
        if not btype:   errors.append("Please select a business type.")
        if not emp:     errors.append("Number of employees is required.")
        if kwh  is None: errors.append("Monthly electricity consumption is required.")
        if water is None: errors.append("Monthly water use is required.")
        if waste is None: errors.append("Monthly waste generated is required.")
        if errors:
            for e in errors:
                st.error(e)
            return

        e_score   = calc_energy(kwh, int(emp), renew)
        w_score   = calc_water(water, int(emp))
        wa_score  = calc_waste(waste, int(emp))
        emp_score = calc_employee(train, waste_seg, green, remote)
        overall   = round(e_score * .4 + w_score * .2 + wa_score * .2 + emp_score * .2)

        st.session_state.profile = dict(
            name=name, type=btype, emp=int(emp), city=city,
            kwh=kwh, water=water, waste=waste, renew=renew,
            train=train, waste_seg=waste_seg, green=green, remote=remote)
        st.session_state.scores  = dict(energy=e_score, water=w_score, waste=wa_score, employee=emp_score)
        st.session_state.overall = overall
        st.session_state.ai_summary = ""
        st.session_state.ai_recs    = ""
        go("assessment")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: ASSESSMENT
# ══════════════════════════════════════════════════════════════════════════════
def page_assessment():
    profile = st.session_state.profile
    scores  = st.session_state.scores
    overall = st.session_state.overall

    if not profile:
        st.warning("Please complete the Business Profile first.")
        if st.button("← Go to Profile"): go("profile")
        return

    st.markdown("### 📊 Sustainability Assessment")
    st.caption("Step 2 of 4 — Your ESG performance breakdown")
    st.progress(0.50)
    st.markdown("---")

    grade_label, grade_color = score_grade(overall)

    # Score hero
    st.markdown(f"""
<div style="background:linear-gradient(135deg,#1A4731,#2D6A4F);border-radius:16px;
            padding:2.5rem;text-align:center;margin-bottom:1.2rem;">
  <div style="font-size:4rem;font-weight:800;color:white;line-height:1;">{overall}</div>
  <div style="color:rgba(255,255,255,.7);font-size:.95rem;margin:.3rem 0 .8rem;">out of 100</div>
  <span style="background:rgba(255,255,255,.15);color:#B7E4C7;
               padding:6px 20px;border-radius:20px;font-weight:700;font-size:.95rem;">
    {grade_label}
  </span>
  <div style="color:rgba(255,255,255,.6);margin-top:.8rem;font-size:.85rem;">
    Overall Sustainability Score — {profile['name']}
  </div>
</div>""", unsafe_allow_html=True)

    # AI Summary
    if not st.session_state.ai_summary:
        with st.spinner("✦ Generating AI performance summary…"):
            st.session_state.ai_summary = ai_summary(profile, scores, overall)

    st.info(f"✦ **AI Insight** — {st.session_state.ai_summary}")

    # Category cards
    st.markdown("#### Category Scores")
    c1, c2, c3, c4 = st.columns(4)
    for col, key, label, weight in [
        (c1, "energy",   "⚡ Energy",           "40% weight"),
        (c2, "water",    "💧 Water",             "20% weight"),
        (c3, "waste",    "♻️ Waste",             "20% weight"),
        (c4, "employee", "👥 Employee",          "20% weight"),
    ]:
        s = scores[key]
        col.metric(f"{label}", f"{s}/100", delta=weight)
        col.progress(s / 100)

    # Breakdown
    st.markdown("---")
    st.markdown("#### Score Breakdown")
    per_e  = round(profile["kwh"]   / profile["emp"])
    per_w  = round(profile["water"] / profile["emp"])
    per_wa = round(profile["waste"] / profile["emp"])

    with st.expander("⚡ Energy (40% weight)", expanded=True):
        st.write(f"**{profile['kwh']} kWh/month** · {per_e} kWh per employee · Renewable: {profile['renew']}")
        st.progress(scores["energy"] / 100)
        st.caption(f"Score: {scores['energy']}/100")

    with st.expander("💧 Water (20% weight)"):
        st.write(f"**{int(profile['water']):,} L/month** · {per_w:,} L per employee")
        st.progress(scores["water"] / 100)
        st.caption(f"Score: {scores['water']}/100")

    with st.expander("♻️ Waste (20% weight)"):
        st.write(f"**{profile['waste']} kg/month** · {per_wa} kg per employee")
        st.progress(scores["waste"] / 100)
        st.caption(f"Score: {scores['waste']}/100")

    with st.expander("👥 Employee Practices (20% weight)"):
        st.write(f"Training: {profile['train']} · Waste segregation: {profile['waste_seg']}")
        st.write(f"Green procurement: {profile['green']} · Remote work: {profile['remote']}")
        st.progress(scores["employee"] / 100)
        st.caption(f"Score: {scores['employee']}/100")

    st.markdown("---")
    c_a, c_b = st.columns(2)
    with c_a:
        if st.button("📊 View Dashboard →", use_container_width=True): go("dashboard")
    with c_b:
        if st.button("🎯 See Recommendations →", use_container_width=True): go("recs")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: DASHBOARD
# ══════════════════════════════════════════════════════════════════════════════
def page_dashboard():
    profile = st.session_state.profile
    scores  = st.session_state.scores
    overall = st.session_state.overall

    if not profile:
        st.warning("Please complete the Business Profile first.")
        if st.button("← Go to Profile"): go("profile")
        return

    st.markdown(f"### 📊 {profile['name']} — Dashboard")
    st.caption(f"Step 3 of 4 · {profile['type']} · {profile['emp']} employees{' · ' + profile['city'] if profile.get('city') else ''}")
    st.progress(0.75)
    st.markdown("---")

    grade_label, _ = score_grade(overall)

    # Top metrics
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("🌿 Overall Score", f"{overall}/100", grade_label)
    c2.metric("⚡ Energy",        f"{scores['energy']}/100",   "40% weight")
    c3.metric("💧 Water",         f"{scores['water']}/100",    "20% weight")
    c4.metric("♻️ Waste",         f"{scores['waste']}/100",    "20% weight")
    c5.metric("👥 Employee",      f"{scores['employee']}/100", "20% weight")

    st.markdown("---")

    # Charts using Streamlit native
    import pandas as pd

    col_left, col_right = st.columns([3, 2])

    with col_left:
        st.markdown("**Performance by Category**")
        chart_df = pd.DataFrame({
            "Category": ["Energy (40%)", "Water (20%)", "Waste (20%)", "Employee (20%)", "Overall"],
            "Score":    [scores["energy"], scores["water"], scores["waste"], scores["employee"], overall]
        }).set_index("Category")
        st.bar_chart(chart_df, color="#52B788")

    with col_right:
        st.markdown("**Score Distribution**")
        radar_df = pd.DataFrame({
            "Dimension": ["Energy", "Water", "Waste", "Employee"],
            "Score":     [scores["energy"], scores["water"], scores["waste"], scores["employee"]]
        }).set_index("Dimension")
        st.bar_chart(radar_df, color="#2D6A4F", horizontal=True)

    # Insights
    st.markdown("---")
    st.markdown("#### 💡 Key Insights")
    insights = []
    if scores["energy"] >= 70: insights.append(("✅", f"Energy efficiency is a strength ({scores['energy']}/100). Keep it up!"))
    elif scores["energy"] < 50: insights.append(("⚠️", f"Energy use is high per employee — your biggest improvement opportunity."))
    if scores["water"] >= 70: insights.append(("✅", f"Water consumption is well-managed ({scores['water']}/100)."))
    elif scores["water"] < 50: insights.append(("⚠️", f"Water usage per employee is above average. Consider efficiency measures."))
    if scores["waste"] >= 70: insights.append(("✅", f"Waste management is performing well ({scores['waste']}/100)."))
    elif scores["waste"] < 50: insights.append(("♻️", f"Waste generation is significant. Segregation & reduction can help."))
    if scores["employee"] >= 70: insights.append(("🌟", f"Employee engagement in sustainability is a highlight ({scores['employee']}/100)."))
    elif scores["employee"] < 40: insights.append(("👥", f"Strengthening employee practices could significantly boost your score."))
    if not insights:
        insights.append(("📊", "Scores are balanced. Focus on your lowest area to make the biggest impact."))

    i_cols = st.columns(min(len(insights), 2))
    for i, (icon, text) in enumerate(insights):
        with i_cols[i % 2]:
            st.markdown(f"""<div style="background:#F0FAF5;border-radius:10px;padding:1rem;
                margin-bottom:.6rem;border-left:4px solid #52B788;">
                <span style="font-size:1.2rem;">{icon}</span>
                <span style="color:#1C2826;font-size:.9rem;margin-left:.5rem;">{text}</span>
            </div>""", unsafe_allow_html=True)

    # Tips
    st.markdown("---")
    st.markdown("#### 🌱 Sustainability Quick Tips")
    tips = [
        ("💡", "LED Lighting",       "Saves 60–80% energy vs traditional bulbs"),
        ("🚿", "Tap Aerators",       "Reduce water flow by 30% with no difference felt"),
        ("♻️", "Segregate Waste",    "Separate dry, wet & recyclables to cut landfill"),
        ("📋", "Green Suppliers",    "Prefer eco-certified suppliers for packaging"),
        ("📱", "Go Paperless",       "Digital receipts, invoices, and internal docs"),
        ("🌡", "Smart Thermostats",  "Programme cooling/heating around occupancy"),
    ]
    t_cols = st.columns(3)
    for i, (icon, title, desc) in enumerate(tips):
        with t_cols[i % 3]:
            st.markdown(f"""<div style="background:white;border-radius:10px;padding:1rem;
                border-top:3px solid #52B788;box-shadow:0 2px 12px rgba(26,71,49,.07);
                margin-bottom:.6rem;">
                <div style="font-size:1.4rem;margin-bottom:.3rem;">{icon}</div>
                <div style="font-weight:700;color:#1A4731;font-size:.88rem;">{title}</div>
                <div style="color:#4A5E58;font-size:.8rem;">{desc}</div>
            </div>""", unsafe_allow_html=True)

    st.markdown("---")
    ca, cb, cc = st.columns(3)
    with ca:
        if st.button("🎯 AI Recommendations →", use_container_width=True): go("recs")
    with cb:
        if st.button("🔄 New Assessment", use_container_width=True): go("profile")
    with cc:
        # Download CSV report
        import csv
        from io import StringIO

        report_rows = {
            "Generated": datetime.now().isoformat(),
            "Business Name": profile.get("name", ""),
            "Business Type": profile.get("type", ""),
            "Employees": profile.get("emp", ""),
            "City": profile.get("city", ""),
            "Monthly Electricity (kWh)": profile.get("kwh", ""),
            "Monthly Water (L)": profile.get("water", ""),
            "Monthly Waste (kg)": profile.get("waste", ""),
            "Renewable Energy": profile.get("renew", ""),
            "Staff Training": profile.get("train", ""),
            "Waste Segregation": profile.get("waste_seg", ""),
            "Green Procurement": profile.get("green", ""),
            "Remote Work": profile.get("remote", ""),
            "Energy Score": scores.get("energy", ""),
            "Water Score": scores.get("water", ""),
            "Waste Score": scores.get("waste", ""),
            "Employee Score": scores.get("employee", ""),
            "Overall Score": overall,
            "Grade": score_grade(overall)[0],
        }

        csv_buffer = StringIO()
        writer = csv.writer(csv_buffer)
        writer.writerow(["Field", "Value"])
        for k, v in report_rows.items():
            writer.writerow([k, v])

        st.download_button(
            "⬇ Download CSV Report",
            data=csv_buffer.getvalue(),
            file_name=f"ESG-Report-{profile['name'].replace(' ','-')}.csv",
            mime="text/csv",
            use_container_width=True,
        )


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: RECOMMENDATIONS
# ══════════════════════════════════════════════════════════════════════════════
def page_recs():
    profile = st.session_state.profile
    scores  = st.session_state.scores
    overall = st.session_state.overall

    if not profile:
        st.warning("Please complete the Business Profile first.")
        if st.button("← Go to Profile"): go("profile")
        return

    st.markdown("### 🎯 AI Recommendations")
    st.caption("Step 4 of 4 — Personalised actions to improve your sustainability")
    st.progress(1.0)
    st.markdown("---")

    # AI intro
    if not st.session_state.ai_recs:
        with st.spinner("✦ Generating personalised recommendations…"):
            st.session_state.ai_recs = ai_recs_intro(profile, scores, overall)

    st.info(f"✦ **AI Advisor** — {st.session_state.ai_recs}")

    # Build & display recs
    if not st.session_state.recommendations:
        st.session_state.recommendations = build_recs(profile, scores)

    recs = st.session_state.recommendations

    # Filter by priority
    priority_filter = st.selectbox("Filter by priority", ["All", "🔴 High", "🟡 Medium", "🟢 Low"])
    if priority_filter != "All":
        recs = [r for r in recs if r["priority"] == priority_filter]

    st.markdown(f"**{len(recs)} recommendation{'s' if len(recs) != 1 else ''} found**")
    st.markdown("---")

    priority_colors = {"🔴 High": "#FFEDE8", "🟡 Medium": "#FFF6E0", "🟢 Low": "#E8F5E9"}

    for r in recs:
        bg = priority_colors.get(r["priority"], "#F0FAF5")
        st.markdown(f"""
<div style="background:white;border-radius:12px;padding:1.2rem;margin-bottom:.8rem;
            border-left:5px solid #52B788;box-shadow:0 2px 12px rgba(26,71,49,.07);">
  <div style="display:flex;gap:.7rem;align-items:flex-start;flex-wrap:wrap;">
    <span style="background:{bg};padding:3px 12px;border-radius:20px;
                 font-size:.72rem;font-weight:700;white-space:nowrap;">{r['priority']}</span>
    <span style="background:#E4F4ED;color:#1A4731;padding:3px 12px;border-radius:20px;
                 font-size:.72rem;font-weight:700;">{r['cat']}</span>
  </div>
  <h4 style="color:#1A4731;margin:.6rem 0 .3rem;font-size:.98rem;">{r['title']}</h4>
  <p style="color:#2D6A4F;font-size:.85rem;font-weight:600;margin:0;">✦ {r['benefit']}</p>
</div>""", unsafe_allow_html=True)

    st.markdown("---")
    ca, cb = st.columns(2)
    with ca:
        if st.button("← Back to Dashboard", use_container_width=True): go("dashboard")
    with cb:
        if st.button("🔄 Start New Assessment", use_container_width=True):
            for k in ["profile","scores","overall","ai_summary","ai_recs","recommendations"]:
                st.session_state[k] = defaults[k]
            go("landing")


# ══════════════════════════════════════════════════════════════════════════════
# SIDEBAR NAV
# ══════════════════════════════════════════════════════════════════════════════
def sidebar():
    with st.sidebar:
        st.markdown("## 🌿 ESG Copilot")
        st.markdown("---")
        pages_map = {
            "🏠 Home":          "landing",
            "🏢 Business Profile": "profile",
            "📊 Assessment":    "assessment",
            "📈 Dashboard":     "dashboard",
            "🎯 Recommendations": "recs",
        }
        for label, pg in pages_map.items():
            active = "→ " if st.session_state.page == pg else "   "
            if st.button(f"{active}{label}", key=f"nav_{pg}", use_container_width=True):
                go(pg)
        st.markdown("---")
        if st.session_state.overall is not None:
            grade, _ = score_grade(st.session_state.overall)
            st.markdown(f"**Current Score**")
            st.markdown(f"# {st.session_state.overall}/100")
            st.caption(grade)
        st.markdown("---")
        st.caption("ESG Copilot v1.0\nPowered by Claude AI")


# ══════════════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════════════
def main():
    inject_css()
    sidebar()

    pg = st.session_state.page
    if pg == "landing":      page_landing()
    elif pg == "profile":    page_profile()
    elif pg == "assessment": page_assessment()
    elif pg == "dashboard":  page_dashboard()
    elif pg == "recs":       page_recs()


if __name__ == "__main__":
    main()
