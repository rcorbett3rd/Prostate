# DTI SPIDERplan Scorecard™ – Prostate

## Overview

The **DTI SPIDERplan Scorecard™ – Prostate Edition** is a Streamlit-based treatment-plan review application designed to closely match the workflow and visual presentation of the DTI Head & Neck SPIDERplan Scorecard while applying prostate-specific target and organ-at-risk scoring.

The application accepts RT Plan, RT Structure Set, and RT Dose DICOM files and produces:

- An overall SPIDERplan scorecard
- A target-only SPIDERplan scorecard
- An OAR-only SPIDERplan scorecard
- A comparative DVH
- Plan grades and treatability classifications
- Better-plan highlighting in comparison mode
- Modulation Unit Factor evaluation
- Downloadable PDF reports

## Supported Prostate Planning

The current configuration supports:

- Prostate
- Prostate and seminal vesicles
- Prostate with or without pelvic lymph nodes
- Simultaneous integrated boost plans

Default prescription mapping:

| Target label | Assumed prescription |
|---|---:|
| High | 79.2 Gy |
| Mid | 59.4 Gy |
| Low | 45.0 Gy |

When a recognizable dose appears in the PTV, CTV, or TV name, that dose overrides the High/Mid/Low assumption.

Examples:

| Structure | Evaluated prescription |
|---|---:|
| PTV_7920 | 79.2 Gy |
| PTV_5940 | 59.4 Gy |
| PTV_4500 | 45.0 Gy |
| PTV_High | 79.2 Gy |
| PTV_Mid | 59.4 Gy |
| PTV_Low | 45.0 Gy |

## Target Scoring

Target evaluation includes:

- V100% prescription coverage
- D0.03cc hotspot evaluation
- V105%
- Target coverage domain scoring
- Target dose-quality domain scoring

Prostate coverage uses a tighter scoring range:

- Preferred performance: 90–100
- Acceptable performance: 75–89.9
- Below the minimum acceptable threshold: Fail, score 0

## OAR Scoring

Configured prostate OARs include:

- Rectum
- Bladder
- Bowel Bag
- Sigmoid Colon
- Left Femoral Head
- Right Femoral Head
- Penile Bulb
- Kidneys, when present
- Cauda Equina
- Skin

Structures without configured scoring metrics are not automatically treated as failures.

## Modulation Unit Factor

The application calculates:

**MUF = Total treatment MU per fraction ÷ highest prescription dose per fraction in cGy**

The constraint is:

**MUF ≤ 5.00**

A value equal to 5.00 is acceptable. A value greater than 5.00 fails.

## Treatability Classification

| Overall score | Classification |
|---:|---|
| 75–100 | Treatable |
| 60–74.9 | Marginally Treatable |
| Below 60 | Non-Treatable / REPLAN |

## Required DICOM Files

For each plan, upload:

- RT Plan
- RT Structure Set
- RT Dose

Comparison mode requires a complete RP/RS/RD set for both Plan A and Plan B.

## Deploying to GitHub and Streamlit Community Cloud

1. Create a new, empty GitHub repository.
2. Extract this ZIP file.
3. Upload the **contents inside the extracted folder** directly to the repository root.
4. Confirm that the repository root contains `app.py` and `requirements.txt`.
5. In Streamlit Community Cloud, create a new app from the repository.
6. Set the main file path to:

```text
app.py
```

7. Deploy the app.

The repository should look like:

```text
app.py
dicom_engine.py
scoring_engine.py
reporting.py
prostate_config.json
requirements.txt
runtime.txt
README.md
.streamlit/
    config.toml
```

## Local Installation

Python 3.11 is recommended.

```bash
python -m venv .venv
```

Activate the environment:

**Windows**

```bash
.venv\Scripts\activate
```

**macOS/Linux**

```bash
source .venv/bin/activate
```

Install and run:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
streamlit run app.py
```

## Important Validation Notice

DICOM exports and contour naming vary between institutions and treatment-planning systems. All calculations, prescription assignments, structure matching, MUF values, DVHs, and scores must be validated against Eclipse/ARIA before clinical reliance.

## Legal Disclaimer

This application is an R. A. Corbett III creation and property under Varian, Siemens Healthineers.

This tool is for research, development, and plan-review support only and does not replace physician approval, physicist QA, chart rounds, institutional policy, or clinical TPS review.
