"""Monthly projections and expanding-window evaluation on contiguous history."""

import numpy as np
import pandas as pd

# Lead 1 bridges the open month. Select one model for the whole path at
# the first displayed lead, regardless of how many targets a backtest has.
FIRST_DISPLAYED_LEAD = 2
HORIZONS = (1, 3, 6, 12)
INPUTS = ("Revenue", "Units", "COGS", "Expenses")
OUTPUTS = (*INPUTS, "Gross Profit", "Operating Result")


def training_window(history, today):
    current = pd.Timestamp(today).replace(day=1).normalize()
    closed = history[history["Month"] < current]
    if closed.empty or closed.iloc[-1]["Month"] != current - pd.offsets.MonthBegin():
        raise ValueError("The last closed month has no records. Check reporting coverage.")
    # A gap can mean missing records. Never learn a zero or test across it.
    gaps = np.flatnonzero(~closed["Recorded"].to_numpy())
    recent = closed.iloc[gaps[-1] + 1:] if gaps.size else closed
    if len(recent) < 3:
        raise ValueError("At least three consecutive closed months with records are required.")
    return recent


def candidates(values, steps):
    n = len(values)
    paths = {
        "Last month": np.repeat(values[-1], steps),
        "3-month mean": np.repeat(values[-3:].mean(), steps),
    }
    x = np.arange(n) - (n - 1) / 2
    slope = x @ values / (x @ x)
    paths["Linear trend"] = np.maximum(0, values.mean() + slope * (np.arange(1, steps + 1) - x[0]))
    if n >= 12:
        paths["Seasonal (12)"] = np.resize(values[-12:], steps)
    return paths


def predict(values, steps):
    """Minimize first-displayed-month MAE on equal, strictly historical folds."""
    values = np.asarray(values, dtype=float)
    if len(values) < 3 or not np.isfinite(values).all():
        raise ValueError("Three or more finite observations are required.")
    paths = candidates(values, steps)
    lead = FIRST_DISPLAYED_LEAD
    start = max(3 + lead - 1, len(values) - 6)
    if len(values) - start < 3:
        return "3-month mean", paths["3-month mean"]
    errors = {name: [] for name in paths}
    for target in range(start, len(values)):
        train = values[:target - lead + 1]
        for name, path in candidates(train, lead).items():
            errors[name].append(abs(values[target] - path[-1]))
    # Require equal validation windows, including for the seasonal candidate.
    eligible = [name for name in paths if len(errors[name]) == len(values) - start]
    best = min(eligible, key=lambda name: np.mean(errors[name]))
    return best, paths[best]


def scenario(paths, growth=0, inflation=0):
    result = pd.DataFrame({key: paths[key] for key in INPUTS})
    steps = np.arange(1, len(result) + 1)
    for key in ("Revenue", "COGS"):
        result[key] *= (1 + growth / 100) ** steps
    result["Expenses"] *= (1 + inflation / 100) ** steps
    result["Gross Profit"] = result["Revenue"] - result["COGS"]
    result["Operating Result"] = result["Gross Profit"] - result["Expenses"]
    return result


def project(history, steps):
    selected = {key: predict(history[key], steps) for key in INPUTS}
    models = {key: pair[0] for key, pair in selected.items()}
    return models, scenario({key: pair[1] for key, pair in selected.items()})


def backtest(history, steps):
    """Outer evaluation of the selection rule, including short-history fallback.

    Inner folds end within each training prefix. Outer outcomes can enter later
    prefixes, so errors overlap and there is no permanent holdout.
    """
    rows = []
    for i in range(max(3, len(history) - 36), len(history)):
        length = min(steps, len(history) - i)
        train = history.iloc[:i]
        _, estimates = project(train, length)
        for j in range(length):
            actual = history.iloc[i + j]
            for key in OUTPUTS:
                rows.append((train.iloc[-1]["Month"], actual["Month"], j + 1, key,
                             float(actual[key]), estimates[key].iat[j], float(train[key].iat[-1])))
    return pd.DataFrame(rows, columns=[
        "Through", "Target", "Lead", "Measure", "Actual", "Estimate", "Last month"
    ])


def accuracy(trials):
    rows = []
    for (key, lead), group in trials.groupby(["Measure", "Lead"]):
        total = group["Actual"].abs().sum()
        row = {"Measure": key, "Lead": lead, "Tests": len(group)}
        for method in ("Estimate", "Last month"):
            errors = (group["Actual"] - group[method]).abs()
            row[method + " MAE"] = errors.mean()
            row[method + " WAPE %"] = errors.sum() * 100 / total if total else None
        rows.append(row)
    return pd.DataFrame(rows)


def error_radius(trials, key, lead):
    group = trials[(trials["Measure"] == key) & (trials["Lead"] == lead)]
    if len(group) < 12:
        return None
    errors = (group["Actual"] - group["Estimate"]).abs()
    return errors.quantile(.9, interpolation="higher")
