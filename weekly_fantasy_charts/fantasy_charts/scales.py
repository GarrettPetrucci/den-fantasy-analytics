"""Presentation-only linear scales. Statistical player records never change."""
import math


def quantile(values, fraction):
    values = sorted(values)
    index = (len(values)-1)*fraction
    low = math.floor(index)
    return values[low] + (values[math.ceil(index)]-values[low])*(index-low)


def padded_y_bounds(values):
    low, high = min(0, min(values)), max(0, max(values))
    padding = max(.5, (high-low)*.05)
    zero_room = max(1, math.ceil((high-low)*.1))
    low, high = min(-zero_room, math.floor(low-padding)), max(zero_room, math.ceil(high+padding))
    while high-low < 6:
        low -= 1
        high += 1
    return low, high


def y_bounds(values):
    """Keep all ordinary values; cap only isolated, material extreme tails.

    At most 5% per tail may be beyond a 3-IQR outer fence and separated from
    the retained distribution by >= max(2, IQR/2). Require a 1.4x increase
    in pixels per unit after padding/rounding; samples below 20 never clip.
    """
    ordered = sorted(values)
    full = padded_y_bounds(ordered)
    if len(ordered) < 20:
        return full
    q1, q3 = quantile(ordered, .25), quantile(ordered, .75)
    spread = max(1, q3-q1)
    limit = max(1, len(ordered)//20)
    low, high = 0, len(ordered)
    while low < limit and ordered[low] < q1-3*spread:
        low += 1
    while len(ordered)-high < limit and ordered[high-1] > q3+3*spread:
        high -= 1
    gap = max(2, spread/2)
    if low and ordered[low]-ordered[low-1] < gap:
        low = 0
    if high < len(ordered) and ordered[high]-ordered[high-1] < gap:
        high = len(ordered)
    candidate = padded_y_bounds(ordered[low:high])
    return candidate if (full[1]-full[0])/(candidate[1]-candidate[0]) >= 1.4 else full


def x_bounds(values):
    low, high = min(values), max(values)
    padding = max(.6, (high-low)*.04)
    return math.floor(low-padding), math.ceil(high+padding)


def tick_step(lower, upper, pixels, preferred=2, minimum_pixels=44):
    target = max(preferred, (upper-lower)*minimum_pixels/pixels)
    magnitude = 10**math.floor(math.log10(target))
    return next(scale*magnitude for scale in (1, 2, 5, 10) if scale*magnitude >= target)


def ticks(lower, upper, step):
    return list(range(math.ceil(lower/step)*step, math.floor(upper/step)*step+1, step))


def signed_value(value):
    rounded = round(value, 1)
    return '0.0' if rounded == 0 else f'{rounded:+.1f}'
