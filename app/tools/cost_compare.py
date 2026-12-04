"""Monthly mess plan vs eating out: a deterministic calculator (never let an LLM do arithmetic)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CostComparison(BaseModel):
    plan_price: float
    meals_per_day: int
    days_per_month: int
    meals_eaten: float
    plan_cost_per_meal: float
    eating_out_price_per_meal: float
    eating_out_total: float
    monthly_savings: float = Field(description="positive = plan is cheaper")
    break_even_meals: float = Field(description="meals/month you must eat at the mess for the plan to pay off")
    verdict: str


def cost_compare(
    monthly_plan_price: float, meals_per_day: int, eating_out_price_per_meal: float,
    days_per_month: int = 26, skipped_meals_per_week: int = 0,
) -> CostComparison:
    """Compare a monthly plan against paying per meal for the same meals.

    ``days_per_month`` defaults to 26 (most messes close one day a week).
    ``skipped_meals_per_week`` models meals you pay for in the plan but don't eat
    (weekend trips, exams); those are not bought when eating out.
    """
    if monthly_plan_price <= 0 or eating_out_price_per_meal <= 0 or meals_per_day <= 0:
        raise ValueError("prices and meals_per_day must be positive")
    planned = meals_per_day * days_per_month
    eaten = max(planned - skipped_meals_per_week * days_per_month / 7, 1)
    out_total = eaten * eating_out_price_per_meal
    savings = out_total - monthly_plan_price
    per_meal = monthly_plan_price / eaten
    breakeven = monthly_plan_price / eating_out_price_per_meal
    if savings > 0:
        verdict = (f"The plan saves about Rs {savings:,.0f}/month (Rs {per_meal:.0f} per meal vs "
                   f"Rs {eating_out_price_per_meal:.0f}). It pays off if you eat at least "
                   f"{breakeven:.0f} of the {planned} planned meals.")
    else:
        verdict = (f"Eating out is cheaper by about Rs {-savings:,.0f}/month at this attendance; the plan "
                   f"only pays off if you eat at least {breakeven:.0f} meals there a month.")
    return CostComparison(
        plan_price=monthly_plan_price, meals_per_day=meals_per_day, days_per_month=days_per_month,
        meals_eaten=round(eaten, 1), plan_cost_per_meal=round(per_meal, 1),
        eating_out_price_per_meal=eating_out_price_per_meal, eating_out_total=round(out_total),
        monthly_savings=round(savings), break_even_meals=round(breakeven, 1), verdict=verdict,
    )
