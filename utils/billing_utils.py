from datetime import datetime, timedelta, timezone
from typing import Tuple
from models.stripe import BillingCycleType
import calendar

class BillingUtils:
    @staticmethod
    def calculate_days_remaining_in_cycle(
        current_date: datetime,
        next_billing_date: datetime
    ) -> int:
        """Calculate how many days are remaining in the current billing cycle"""
        if next_billing_date <= current_date:
            return 0
        
        delta = next_billing_date - current_date
        return delta.days

    @staticmethod
    def calculate_prorated_amount(
        monthly_price: float,
        days_remaining: int,
        total_days_in_cycle: int = 30
    ) -> float:
        """
        Calculate prorated amount for an addon based on remaining days in cycle
        
        Args:
            monthly_price: The full monthly price of the addon
            days_remaining: Days remaining in the current billing cycle
            total_days_in_cycle: Total days in the billing cycle (default 30)
        
        Returns:
            Prorated amount to charge
        """
        if days_remaining <= 0:
            return 0.0
        
        if days_remaining >= total_days_in_cycle:
            return monthly_price
        
        # Calculate prorated amount: (days_remaining / total_days) * monthly_price
        prorated_amount = (days_remaining / total_days_in_cycle) * monthly_price
        
        # Round to 2 decimal places
        return round(prorated_amount, 2)

    @staticmethod
    def get_total_days_in_billing_cycle(
        start_date: datetime,
        billing_cycle_type: BillingCycleType,
        billing_anchor_day: int = None
    ) -> int:
        """
        Get the total number of days in a billing cycle
        
        Args:
            start_date: The subscription start date
            billing_cycle_type: Type of billing cycle
            billing_anchor_day: Day of month for monthly_anchor billing
        
        Returns:
            Total days in the billing cycle
        """
        if billing_cycle_type == BillingCycleType.ANNIVERSARY:
            return 30  # Standard 30-day cycle
        
        elif billing_cycle_type == BillingCycleType.MONTHLY_ANCHOR:
            # For monthly anchor, get days in current month
            if billing_anchor_day:
                current_month = start_date.month
                current_year = start_date.year
                days_in_month = calendar.monthrange(current_year, current_month)[1]
                return days_in_month
            return 30  # Fallback
        
        else:  # CUSTOM
            return 30  # Default fallback

    @staticmethod
    def calculate_next_billing_date(
        current_period_end: datetime,
        billing_cycle_type: BillingCycleType,
        billing_anchor_day: int = None
    ) -> datetime:
        """
        Calculate the next billing date based on billing cycle type
        
        Args:
            current_period_end: Current period end date
            billing_cycle_type: Type of billing cycle
            billing_anchor_day: Day of month for monthly_anchor billing
        
        Returns:
            Next billing date
        """
        if billing_cycle_type == BillingCycleType.ANNIVERSARY:
            # Add 30 days to current period end
            return current_period_end + timedelta(days=30)
        
        elif billing_cycle_type == BillingCycleType.MONTHLY_ANCHOR:
            if billing_anchor_day:
                # Get next month with the same anchor day
                next_month = current_period_end.month + 1
                next_year = current_period_end.year
                
                if next_month > 12:
                    next_month = 1
                    next_year += 1
                
                # Ensure anchor day is valid for the month
                days_in_next_month = calendar.monthrange(next_year, next_month)[1]
                actual_anchor_day = min(billing_anchor_day, days_in_next_month)
                
                return datetime(next_year, next_month, actual_anchor_day, 
                              current_period_end.hour, current_period_end.minute, current_period_end.second)
        
        # Fallback: add 30 days
        return current_period_end + timedelta(days=30)

    @staticmethod
    def calculate_addon_billing_details(
        addon_price: float,
        subscription_next_billing_date: datetime,
        current_date: datetime = None
    ) -> Tuple[float, int]:
        """
        Calculate billing details for a new addon
        
        Args:
            addon_price: Monthly price of the addon
            subscription_next_billing_date: When the subscription will be billed next
            current_date: Current date (defaults to now)
        
        Returns:
            Tuple of (prorated_amount, days_remaining)
        """
        if current_date is None:
            current_date = datetime.now(timezone.utc)
        
        days_remaining = BillingUtils.calculate_days_remaining_in_cycle(
            current_date, subscription_next_billing_date
        )
        
        # For monthly billing, assume 30-day cycle
        prorated_amount = BillingUtils.calculate_prorated_amount(
            addon_price, days_remaining, 30
        )
        
        return prorated_amount, days_remaining

# Example usage and testing
if __name__ == "__main__":
    # Test scenario: User buys phone number on 20th, billing cycle ends on 27th (7 days left)
    current_date = datetime(2025, 6, 20)  # June 20th
    next_billing_date = datetime(2025, 6, 27)  # June 27th
    phone_number_cost = 10.0  # $10/month for phone number
    
    prorated_amount, days_remaining = BillingUtils.calculate_addon_billing_details(
        phone_number_cost, next_billing_date, current_date
    )
    
    print(f"Phone number cost: ${phone_number_cost}/month")
    print(f"Days remaining in cycle: {days_remaining}")
    print(f"Prorated amount to charge: ${prorated_amount}")
    print(f"Savings: ${phone_number_cost - prorated_amount}")
