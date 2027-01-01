"""The risk model. checker/web/model.js is the same model for the browser; tests/test_checker.py keeps them equal.

Scaled historical simulation (Hull and White, 1998). Take every four-week stretch in the past ten years,
divide it by how jumpy the mix was going into it, multiply by how jumpy the mix is now. That gives about
500 "months that could happen next", with the fat tails and links between holdings that really occurred.
"""
import numpy as np
from scipy.signal import lfilter

HORIZON = 4      # weeks in a "month"
DECAY = 0.90     # weight kept each week when measuring current jumpiness
BLEND = 0.5      # half current jumpiness, half the long-run average
WARMUP = 26      # weeks used to start the jumpiness estimate


def jumpiness(weekly, decay=DECAY, blend=BLEND):
    """Variance forecast standing at the start of each week, plus one for the week after the data ends."""
    squares = np.asarray(weekly) ** 2
    average = squares.mean()
    start = squares[:WARMUP].mean()
    later, _ = lfilter([1 - decay], [1, -decay], squares, zi=[decay * start])
    forecast = np.concatenate([[start], later])
    return np.sqrt(blend * forecast + (1 - blend) * average)


def four_week(weekly):
    growth = np.cumprod(np.concatenate([[1.0], 1 + np.asarray(weekly)]))
    return growth[HORIZON:] / growth[:-HORIZON] - 1


def scenarios(weekly, decay=DECAY, blend=BLEND):
    level = jumpiness(weekly, decay, blend)
    months = four_week(weekly)
    return np.maximum(months * level[-1] / level[: len(months)], -1.0)


def bad_month(months, chance=0.05):
    """(loss reached 1 month in 20, average loss in those worst months), as positive fractions."""
    cut = np.quantile(months, chance)
    return -cut, -months[months <= cut].mean()
