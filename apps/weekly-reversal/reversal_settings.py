"""Editable thresholds with the approved scanner defaults."""
FIELDS = {
    'candidate_weeks': ('Recent weeks to scan', 1, 1, 12, 1),
    'support_weeks': ('Prior support lookback in weeks', 16, 2, 40, 1),
    'weekly_min_history': ('Minimum prior weeks for a candidate', 8, 2, 25, 1),
    'support_lower': ('Minimum rejection low as % of support', 94, 50, 105, .1),
    'support_upper': ('Maximum rejection low as % of support', 104, 75, 150, .1),
    'trend_weeks': ('Context high lookback in weeks', 4, 1, 20, 1),
    'trend_rise': ('Minimum context high above rejection low (%)', 8, 0, 100, .1),
    'weekly_close': ('Minimum weekly close position (%)', 70, 0, 100, .1),
    'consolidation_weeks': ('Consolidation length', 4, 4, 16, 1),
    'consolidation_range': ('Maximum consolidation close spread (%)', 12, 1, 30, .1),
    'weekly_wick': ('Minimum weekly lower wick (%)', 50, 50, 90, .1),
    'next_week': ('Allow confirmation on the following weekly close', False, 0, 1, 1),
    'daily_window': ('Daily confirmation window after rejection in sessions', 12, 3, 35, 1),
    'hive_proximity': ('HIVE maximum distance above rejection low (%)', 3.5, 0, 30, .1),
    'rejection_proximity': ('Sweep and rejection maximum distance above low (%)', 2.5, 0, 30, .1),
    'sweep_close': ('Minimum daily sweep close position (%)', 60, 0, 100, .1),
    'rejection_close': ('Minimum daily rejection close position (%)', 67, 0, 100, .1),
    'rejection_open': ('Minimum daily rejection open position (%)', 22, 0, 100, .1),
    'rebound_rise': ('Minimum rebound above rejection low (%)', 7, 0, 100, .1),
    'pause_floor': ('Minimum pause low above rejection low (%)', 1.5, 0, 50, .1),
    'pause_width': ('Maximum two session pause range (%)', 6.5, 0, 50, .1),
    'pause_retrace': ('Minimum rebound range held by pause (%)', 45, 0, 100, .1),
    'tighter_stop': ('Use tighter daily invalidation when available', True, 0, 1, 1),
    'risk_weight': ('Weekly invalidation distance weight', .35, 0, 5, .01),
    'generic_penalty': ('Generic daily pattern score penalty', .75, 0, 20, .05),
    'entry_days': ('Historical entry window in sessions', 5, 1, 20, 1),
    'exit_days': ('Historical maximum holding sessions', 10, 1, 40, 1),
    'reward_multiple': ('Historical target in multiples of initial risk', 2, .1, 20, .1),
    'cost_pct': ('Historical round trip cost (%)', .20, 0, 10, .01),
    'warmup_sessions': ('Historical warmup sessions', 60, 20, 160, 1),
    'sample_minimum': ('Historical triggers for a nonlimited sample', 30, 1, 100, 1),
    'comparison_weeks': ('Daily comparison context in sessions', 20, 6, 20, 1),
    'comparison_skip': ('Daily comparison recent sessions omitted from context high', 5, 1, 5, 1),
    'USD': ('Minimum price in USD', 5, 0, 10000, .01),
    'CAD': ('Minimum price in CAD', 5, 0, 10000, .01),
    'GBP': ('Minimum price in GBP', 1, 0, 10000, .01),
    'GBX': ('Minimum price in GBX', 100, 0, 1000000, .01),
    'HKD': ('Minimum price in HKD', 5, 0, 10000, .01),
}
DEFAULTS = {key: field[1] for key, field in FIELDS.items()}


def parse(values):
    if not isinstance(values, dict) or set(values) - FIELDS.keys():
        raise ValueError('Invalid weekly reversal settings.')
    result = DEFAULTS.copy()
    for key, value in values.items():
        label, default, lower, upper, step = FIELDS[key]
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ValueError(f'{label} requires an on or off setting.')
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not lower <= value <= upper:
            raise ValueError(f'{label} must be between {lower} and {upper}.')
        elif step == 1:
            if int(value) != value:
                raise ValueError(f'{label} requires a whole number.')
            value = int(value)
        result[key] = value
    if result['support_lower'] > result['support_upper']:
        raise ValueError('The lower support threshold must be at most the upper threshold.')
    return result
