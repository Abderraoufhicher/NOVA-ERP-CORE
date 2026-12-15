"""Deterministic Decimal tax calculation core; configured rules only."""
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN, ROUND_UP
ROUNDING={"half_up":ROUND_HALF_UP,"half_even":ROUND_HALF_EVEN,"down":ROUND_DOWN,"up":ROUND_UP}
def D(v): return v if isinstance(v,Decimal) else Decimal(str(v))
def q(v,p,m): return v.quantize(Decimal("1").scaleb(-p),rounding=ROUNDING[m])
def calculate_tax(*,code,rule,amount,discount=Decimal("0"),quantity=Decimal("1"),direction="sales",currency="USD",base_currency="USD",exchange_rate=Decimal("1"),price_inclusive=None):
    amount,discount,quantity,exchange_rate=map(D,(amount,discount,quantity,exchange_rate))
    if amount<0 or discount<0 or discount>amount: raise ValueError("Amount and discount are invalid")
    if quantity<=0 or exchange_rate<=0: raise ValueError("Quantity and exchange rate must be positive")
    if direction not in {"sales","purchase"}: raise ValueError("Direction must be sales or purchase")
    if code.supply_direction not in {"both",direction}: raise ValueError("Tax code is not configured for this supply direction")
    currency,base_currency=str(currency).upper(),str(base_currency).upper()
    if rule.calculation_method=="fixed" and (not rule.currency or currency!=rule.currency.upper()): raise ValueError("Fixed tax rule currency must match transaction currency")
    p,m=int(rule.rounding_precision),rule.rounding_mode
    rate,treatment=D(rule.rate),code.treatment
    inclusive=bool(price_inclusive if price_inclusive is not None else (rule.price_inclusive or code.price_inclusive_default))
    consideration=amount-discount
    if treatment in {"exempt","out_of_scope","zero_rated"} and rate!=0: raise ValueError("Exempt, out-of-scope and zero-rated codes require a zero-rate rule")
    if treatment in {"withholding","reverse_charge"} and inclusive: raise ValueError("Withholding and reverse-charge taxes are calculated outside the invoice consideration")
    if rule.compound: raise ValueError("Compound tax is not supported by this single-component calculator")
    if rule.calculation_method=="percentage":
        if inclusive:
            gross=q(consideration,p,m); base=q(gross/(Decimal("1")+rate/100),p,m); tax=gross-base
        else:
            base=q(consideration,p,m); tax=q(base*rate/100,p,m); gross=base+tax
    elif rule.calculation_method=="fixed":
        tax=q(rate*quantity,p,m)
        if inclusive:
            gross=q(consideration,p,m); base=gross-tax
            if base<0: raise ValueError("Fixed tax exceeds tax-inclusive consideration")
        else: base=q(consideration,p,m); gross=base+tax
    else: raise ValueError("Unsupported tax calculation method")
    if treatment in {"withholding","reverse_charge"}: gross=base
    recoverability=D(code.recoverability_percent)/100
    zero=Decimal("0").quantize(Decimal("1").scaleb(-p))
    if treatment == "withholding":
        recoverable=zero
        nonrecoverable=zero
    else:
        recoverable=q(tax*recoverability,p,m) if direction=="purchase" else zero
        nonrecoverable=tax-recoverable if direction=="purchase" else zero
    withholding=tax if treatment=="withholding" else zero
    reverse_charge=treatment=="reverse_charge"
    amount_due=base-withholding if treatment=="withholding" else base if reverse_charge else gross
    def base_value(v): return q(v*exchange_rate,p,m)
    return {"tax_code_id":code.id,"tax_code":code.code,"rule_id":rule.id,"rule_version":rule.version_number,
        "treatment":treatment,"direction":direction,"transaction_currency":currency,"base_currency":base_currency,
        "exchange_rate":str(exchange_rate),"price_inclusive":inclusive,"quantity":str(quantity),
        "discount_amount":str(q(discount,p,m)),"taxable_base":str(base),"tax_rate_or_unit_amount":str(rate),
        "calculation_method":rule.calculation_method,"tax_amount":str(tax),"recoverable_tax_amount":str(recoverable),
        "nonrecoverable_tax_amount":str(nonrecoverable),"withholding_amount":str(withholding),
        "reverse_charge":reverse_charge,"gross_amount":str(gross),"amount_due":str(amount_due),
        "base_currency_taxable_base":str(base_value(base)),"base_currency_tax_amount":str(base_value(tax)),
        "base_currency_recoverable_tax":str(base_value(recoverable)),"base_currency_amount_due":str(base_value(amount_due)),
        "rounding_mode":m,"rounding_precision":p}
