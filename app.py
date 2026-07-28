from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dicom_engine import (
    calculate_dvh,
    classify_files,
    dose_at_volume_cc,
    dvh_arrays,
    is_target,
    max_dose,
    mean_dose,
    modulation_factor,
    normalize_name,
    plan_label,
    structure_names,
    target_rx_from_name,
    volume_at_dose,
)
from reporting import make_pdf
from scoring_engine import (
    coverage_score,
    grade,
    hotspot_score,
    min_dose_score,
    muf_score,
    oar_score,
    safe_mean,
    treatability,
    v105_score,
)

st.set_page_config(page_title="DTI – Prostate SPIDERplan Scorecard", page_icon="🕸️", layout="wide")



# H&N-style sidebar controls
with st.sidebar:
    st.caption("Sidebar")
    sidebar_section = st.radio(
        "Navigation",
        ["Options", "Plan scores", "Save as PDF"],
        label_visibility="collapsed",
        key="sidebar_section",
    )

    if sidebar_section == "Options":
        st.header("Options")
        st.number_input(
            "Structure calculation limit",
            min_value=20,
            max_value=500,
            value=120,
            step=10,
            key="structure_calculation_limit",
            help="Maximum number of structures to include in one calculation run.",
        )
        st.checkbox(
            "Require Rx for scored targets",
            value=True,
            key="require_rx_for_scored_targets",
            help="Targets without a recognizable prescription remain unscored.",
        )
        st.divider()
        st.caption("Upload Plan B to activate comparison mode.")


if st.session_state.get("sidebar_section") == "Plan scores":
    st.sidebar.info("Plan scores remain displayed in the main scorecard after plan analysis.")
elif st.session_state.get("sidebar_section") == "Save as PDF":
    st.sidebar.info("PDF download controls remain available in the main scorecard after plan analysis.")

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / "prostate_config.json").read_text())


@st.cache_data(show_spinner=False)
def analyze_uploaded(file_payloads: tuple[tuple[str, bytes], ...]) -> dict[str, Any]:
    class Upload:
        def __init__(self, name: str, raw: bytes):
            import io
            self.name = name
            self._bio = io.BytesIO(raw)
        def seek(self, n: int): self._bio.seek(n)
        def read(self): return self._bio.read()

    uploads = [Upload(name, raw) for name, raw in file_payloads]
    files = classify_files(uploads)
    names = structure_names(files.structures)
    standards = CONFIG["standard_prescriptions_gy"]

    rows: list[dict[str, Any]] = []
    domain_scores: dict[str, list[float]] = {
        "Target Coverage": [], "Target Dose Quality": [], "Rectum": [], "Bladder": [],
        "GI Structures": [], "GU Structures": [], "Femoral Heads": [], "Other OARs": [],
        "Plan Modulation": []
    }
    dvhs: dict[str, dict[str, list[float]]] = {}
    detected_target_rxs: list[float] = []

    normalized_oars = {
        display: [normalize_name(a) for a in cfg["aliases"]]
        for display, cfg in CONFIG["oars"].items()
    }

    for roi, name in names.items():
        low_norm = normalize_name(name)
        if name.lower().startswith("z") or "opti" in name.lower():
            continue
        try:
            dvh = calculate_dvh(files, roi)
        except Exception:
            continue
        doses, cum_cc, total_cc = dvh_arrays(dvh)
        if doses.size and cum_cc.size and total_cc > 0:
            dvhs[name] = {
                "dose": doses.tolist(),
                "volume_pct": (100.0 * cum_cc / total_cc).tolist(),
            }

        if is_target(name):
            rx = target_rx_from_name(name, standards)
            if rx is None:
                rows.append({"structure": name, "metric": "Prescription", "value": math.nan,
                             "value_text": "Not determined", "goal": "Dose in name or High/Mid/Low", "score": math.nan,
                             "domain": "Target Coverage", "category": "TV"})
                continue
            detected_target_rxs.append(rx)
            v100 = volume_at_dose(dvh, rx, True)
            s = coverage_score(v100, CONFIG["target_defaults"]["preferred_v100_percent"], CONFIG["target_defaults"]["minimum_acceptable_v100_percent"])
            rows.append({"structure": name, "metric": f"V100% ({rx:.1f} Gy)", "value": v100,
                         "value_text": f"{v100:.1f}%", "goal": ">98% preferred; >=95% acceptable", "score": s,
                         "domain": "Target Coverage", "category": "TV"})
            domain_scores["Target Coverage"].append(s)

            d003 = dose_at_volume_cc(dvh, min(0.03, total_cc))
            d003_pct = 100.0 * d003 / rx if rx > 0 else math.nan
            # D0.03cc is used as the near-maximum metric for hotspots.
            hs = hotspot_score(d003_pct, CONFIG["target_defaults"]["hotspot_preferred_percent_rx"], CONFIG["target_defaults"]["hotspot_maximum_percent_rx"])
            rows.append({"structure": name, "metric": "D0.03cc", "value": d003_pct,
                         "value_text": f"{d003:.2f} Gy ({d003_pct:.1f}% Rx)", "goal": "<=107% preferred; <=110% acceptable", "score": hs,
                         "domain": "Target Dose Quality", "category": "TV"})
            domain_scores["Target Dose Quality"].append(hs)

            v105 = volume_at_dose(dvh, 1.05 * rx, True)
            vs = v105_score(v105, CONFIG["target_defaults"]["v105_ideal_percent"], CONFIG["target_defaults"]["v105_acceptable_percent"])
            rows.append({"structure": name, "metric": "V105%", "value": v105,
                         "value_text": f"{v105:.1f}%", "goal": "<5% ideal; <=10% acceptable", "score": vs,
                         "domain": "Target Dose Quality", "category": "TV"})
            domain_scores["Target Dose Quality"].append(vs)
            continue

        matched = None
        for display, aliases in normalized_oars.items():
            if any(a == low_norm or a in low_norm for a in aliases):
                matched = display
                break
        if not matched:
            continue
        oar_cfg = CONFIG["oars"][matched]
        if matched == "Rectum": domain = "Rectum"
        elif matched == "Bladder": domain = "Bladder"
        elif matched in {"Bowel Bag", "Colon Sigmoid"}: domain = "GI Structures"
        elif matched == "Penile Bulb": domain = "GU Structures"
        elif matched.startswith("Femoral Head"): domain = "Femoral Heads"
        else: domain = "Other OARs"

        for metric in oar_cfg["metrics"]:
            mtype = metric["type"]
            limit = float(metric["limit"])
            if mtype == "Vx_pct":
                val = volume_at_dose(dvh, float(metric["dose_gy"]), True)
                label = f"V{metric['dose_gy']:g}Gy"
                value_text = f"{val:.1f}%"
                goal = f"<{limit:g}%"
            elif mtype == "Vx_cc":
                val = volume_at_dose(dvh, float(metric["dose_gy"]), False)
                label = f"V{metric['dose_gy']:g}Gy"
                value_text = f"{val:.2f} cc"
                goal = f"<{limit:g} cc"
            elif mtype == "Mean":
                val = mean_dose(dvh)
                label = "Mean"
                value_text = f"{val:.2f} Gy"
                goal = f"<{limit:g} Gy"
            elif mtype == "D003cc":
                val = dose_at_volume_cc(dvh, min(0.03, total_cc))
                label = "D0.03cc"
                value_text = f"{val:.2f} Gy"
                goal = f"<{limit:g} Gy"
            elif mtype == "D01cc":
                val = dose_at_volume_cc(dvh, min(0.1, total_cc))
                label = "D0.1cc"
                value_text = f"{val:.2f} Gy"
                goal = f"<{limit:g} Gy"
            else:
                continue
            score = oar_score(val, limit)
            rows.append({"structure": name, "metric": label, "value": val, "value_text": value_text,
                         "goal": goal, "score": score, "domain": domain, "category": "OAR"})
            domain_scores[domain].append(score)

    fallback_rx = max(detected_target_rxs) if detected_target_rxs else None
    muf = modulation_factor(files.plan, fallback_rx)
    ms = muf_score(muf["muf"])
    rows.append({"structure": "Plan", "metric": "MUF", "value": muf["muf"] if muf["muf"] is not None else math.nan,
                 "value_text": (f"{muf['muf']:.2f}" if muf["muf"] is not None else "Not evaluable"),
                 "goal": "<=5.00", "score": ms, "domain": "Plan Modulation", "category": "PLAN"})
    if not math.isnan(ms): domain_scores["Plan Modulation"].append(ms)

    domains = {k: safe_mean(v) for k, v in domain_scores.items() if v}
    overall = safe_mean(list(domains.values()))
    return {
        "label": plan_label(files.plan), "metrics": rows, "domains": domains, "overall": overall,
        "grade": grade(overall), "treatability": treatability(overall), "dvhs": dvhs,
        "muf": muf, "structures": list(names.values())
    }


def radar_figure(results: list[dict[str, Any]], title: str, category_filter: str | None = None) -> go.Figure:
    domain_union = []
    for r in results:
        for d in r["domains"]:
            if category_filter == "TV" and not d.startswith("Target"):
                continue
            if category_filter == "OAR" and (d.startswith("Target") or d == "Plan Modulation"):
                continue
            if d not in domain_union:
                domain_union.append(d)
    fig = go.Figure()
    for r in results:
        vals = [r["domains"].get(d, 0) for d in domain_union]
        fig.add_trace(go.Scatterpolar(r=vals + vals[:1], theta=domain_union + domain_union[:1], fill="toself", name=r["label"]))
    fig.update_layout(title=title, polar=dict(radialaxis=dict(visible=True, range=[0, 100])), height=520, legend=dict(orientation="h"))
    return fig


def dvh_figure(results: list[dict[str, Any]]) -> go.Figure:
    fig = go.Figure()
    for i, r in enumerate(results):
        for name, arr in r["dvhs"].items():
            fig.add_trace(go.Scatter(x=arr["dose"], y=arr["volume_pct"], mode="lines", name=f"{r['label']} – {name}", legendgroup=f"p{i}"))
    fig.update_layout(title="Comparison DVH", xaxis_title="Dose (Gy)", yaxis_title="Volume (%)", yaxis_range=[0, 105], height=650)
    return fig


st.title("DTI – Prostate SPIDERplan Scorecard™")
st.caption("Prostate ± pelvic lymph-node DICOM RT plan review and comparison prototype")
with st.expander("Clinical / security disclaimer", expanded=False):
    st.write("This application is an R. A. Corbett III creation and property under Varian, Siemens Healthineers. This tool is for research, development, and plan-review support only and does not replace physician approval, physicist QA, chart rounds, institutional policy, or clinical TPS review.")

mode = st.radio("Review mode", ["Single plan", "Compare two plans"], horizontal=True)
col1, col2 = st.columns(2)
with col1:
    files_a = st.file_uploader("Plan A: upload RP, RS, and RD DICOM files", type=["dcm"], accept_multiple_files=True, key="a")
with col2:
    files_b = st.file_uploader("Plan B: upload RP, RS, and RD DICOM files", type=["dcm"], accept_multiple_files=True, key="b", disabled=(mode == "Single plan"))

results = []
for uploads in ([files_a] if mode == "Single plan" else [files_a, files_b]):
    if uploads:
        payload = tuple((f.name, f.getvalue()) for f in uploads)
        try:
            with st.spinner("Reading DICOM and calculating DVHs..."):
                results.append(analyze_uploaded(payload))
        except Exception as exc:
            st.error(f"Could not analyze this upload: {exc}")

if results:
    if len(results) == 2:
        winner = 0 if results[0]["overall"] >= results[1]["overall"] else 1
    else:
        winner = None
    cols = st.columns(len(results))
    for i, (c, r) in enumerate(zip(cols, results)):
        with c:
            if winner == i:
                st.success(f"✓ Better plan: {r['label']}")
            st.metric(r["label"], f"{r['overall']:.1f} / 100", f"Grade {r['grade']}")
            st.write(f"**{r['treatability']}**")
            m = r["muf"]
            st.write(f"MUF: **{m['muf']:.2f}**" if m["muf"] is not None else "MUF: **Not evaluable**")
            if m["muf"] is not None:
                st.caption(f"{m['total_mu']:.1f} MU ÷ {m['fraction_dose_cgy']:.1f} cGy/fraction")
            st.download_button("Download PDF report", make_pdf(r), file_name=f"{r['label']}_Prostate_SPIDERplan.pdf", mime="application/pdf", key=f"pdf{i}")

    st.plotly_chart(radar_figure(results, "Overall SPIDERplan Scorecard"), use_container_width=True)
    c1, c2 = st.columns(2)
    with c1: st.plotly_chart(radar_figure(results, "Target-Only SPIDERplan", "TV"), use_container_width=True)
    with c2: st.plotly_chart(radar_figure(results, "OAR-Only SPIDERplan", "OAR"), use_container_width=True)
    st.plotly_chart(dvh_figure(results), use_container_width=True)

    st.subheader("Scoring details")
    for r in results:
        with st.expander(r["label"], expanded=True):
            df = pd.DataFrame(r["metrics"])
            show = df[["structure", "metric", "value_text", "goal", "score", "domain", "category"]].copy()
            show.columns = ["Structure", "Metric", "Result", "Goal", "Score", "Domain", "Category"]
            st.dataframe(show, use_container_width=True, hide_index=True)
else:
    st.info("Upload a complete RT Plan, RT Structure Set, and RT Dose set to begin.")
