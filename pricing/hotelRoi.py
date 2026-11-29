"""Owner-projected Kentucky hotel investments, using nominal dollars and pre-tax cash flows."""

from calendar import monthrange
from datetime import date
from math import expm1, fsum, isfinite, log1p
from re import sub

from pricing.localCosts import franchiseTerms, operatingPermit, validateBuildInputs


FIXED_EXPENSES = ("payroll", "admin", "marketing", "utilities", "repairs")
# Rounded shares from the app's illustrative 90-room, 65%-occupied, $140-ADR budget.
# Operations combines the $620,000 payroll and $8 per occupied night in supplies.
DEFAULT_OPERATING_RATES = {
    "operationsPct": 26.5,
    "adminPct": 3.7,
    "marketingPct": 2.0,
    "utilitiesPct": 3.8,
    "repairsPct": 2.5,
}
CAP_RATES = (9.0, 9.5, 10.0)


def readAmount(inputs, key, default=None, *, maximum=None, integer=False):
    raw = inputs.get(key)
    if raw is None or raw == "":
        raw = default
    label = sub(r"([a-z])([A-Z])", r"\1 \2", key).lower()
    if raw is None:
        raise ValueError(f"Enter {label}.")
    try:
        amount = float(raw)
    except (ValueError, TypeError):
        raise ValueError(f"Enter a number for {label}.") from None
    if isinstance(raw, bool) or not isfinite(amount) or amount < 0:
        raise ValueError(f"{label.capitalize()} must be a finite, nonnegative number.")
    if maximum is not None and amount > maximum:
        raise ValueError(f"{label.capitalize()} exceeds {maximum:g}.")
    if integer:
        if not amount.is_integer():
            raise ValueError(f"{label.capitalize()} must be a whole number.")
        return int(amount)
    return amount


def projectCosts(inputs, terms, loanRate):
    """Return individually additive uses. A signed GC saving reconciles to the all-in comparison."""
    remaining = None
    validateBuildInputs(inputs)
    if inputs.get("allInBudget") not in (None, ""):
        fixed = readAmount(inputs, "allInBudget")
        # External land is an allocation within the fixed total in both GC scenarios.
        costs = {"allInBudget": fixed}
    else:
        costs = {key: readAmount(inputs, key) for key in ("hardCost", "softCost", "ffe", "landPrice", "permits")}
        for key in ("preOpening", "constructionTax", "financeFees", "siteWork"):
            costs[key] = readAmount(inputs, key, 0)
        costs["initialFranchiseFee"] = readAmount(inputs, "initialFranchiseFee", terms["initial"])
        averageDebt = readAmount(inputs, "averageConstructionDebt", 0)
        months = readAmount(inputs, "constructionMonths", 0)
        if averageDebt and not months:
            raise ValueError("Enter the construction months for the average outstanding construction loan.")
        rate = readAmount(inputs, "constructionRate", loanRate, maximum=100)
        costs["constructionInterest"] = averageDebt * rate / 100 * months / 12
        costs["contingency"] = (costs["hardCost"] + costs["softCost"]) * readAmount(inputs, "contingencyPct", 10, maximum=100) / 100
    if not inputs.get("withGc", True):
        costs["ownerBuilderSaving"] = -sum(costs.values()) * .20
    total = sum(costs.values())
    if total <= 0:
        raise ValueError("Total investment cost must be positive.")
    if inputs.get("landPrice") not in (None, ""):
        land = readAmount(inputs, "landPrice")
        remaining = total - land
        if remaining < 0:
            raise ValueError("This site costs more than the entire project budget.")
    return costs, total, remaining


def monthlyRevenue(inputs, rooms, year):
    """For a target, exactly one of occupancy (%) or ADR must be provided."""
    schedule = inputs.get("monthProjections")
    if schedule is not None and (not isinstance(schedule, (list, tuple)) or len(schedule) != 12):
        raise ValueError("Enter all 12 monthly projections or use one annual projection.")
    available = [rooms * monthrange(year, month)[1] for month in range(1, 13)]
    if not schedule:
        forecast = {key: inputs.get(key) for key in ("occupancy", "adr")}
        if inputs.get("targetRoomRevenue") not in (None, ""):
            target = readAmount(inputs, "targetRoomRevenue")
            missing = [k for k,v in forecast.items() if v in (None, "")]
            if len(missing) != 1:
                raise ValueError("For a room-revenue target, leave exactly one of occupancy and ADR blank.")
            solve = missing[0]
            nights = sum(available)
            if solve == "occupancy":
                denominator = nights * readAmount(forecast, "adr")
                if denominator <= 0:
                    raise ValueError("Positive room availability and ADR are needed to solve occupancy.")
                forecast["occupancy"] = target * 100 / denominator
                if forecast["occupancy"] > 100:
                    raise ValueError("The revenue target needs occupancy above 100% at this ADR.")
            else:
                denominator = nights * readAmount(forecast, "occupancy", maximum=100) / 100
                if denominator <= 0:
                    raise ValueError("Positive room availability and occupancy are needed to solve ADR.")
                forecast["adr"] = target / denominator
        schedule = [forecast] * 12
    elif inputs.get("targetRoomRevenue") not in (None, ""):
        raise ValueError("For a target calculation, use one annual projection instead of the 12-month schedule.")
    months = []
    for month, (dayNights, forecast) in enumerate(zip(available, schedule), 1):
        if not isinstance(forecast, dict):
            raise ValueError(f"Enter occupancy and ADR for month {month}.")
        occupancy = readAmount(forecast, "occupancy", maximum=100)
        adr = readAmount(forecast, "adr")
        sold = dayNights * occupancy / 100
        months.append(dict(month=month, availableNights=dayNights, soldNights=sold,
                           occupancy=occupancy, adr=adr, roomRevenue=sold * adr))
    return months


def departmentalExpenses(inputs, totalRevenue, soldNights):
    """Calculate each line on the selected basis, preserving existing dollar budgets."""
    mode = inputs.get("operatingExpenseMode")
    if not mode:
        legacy = any(inputs.get(key) not in (None, "") for key in FIXED_EXPENSES)
        ratesProvided = any(inputs.get(key) not in (None, "") for key in DEFAULT_OPERATING_RATES)
        mode = "fixed" if legacy and not ratesProvided else "percent"
    if mode == "fixed":
        expenses = {key: readAmount(inputs, key) for key in FIXED_EXPENSES}
        expenses["roomsSupplies"] = soldNights * readAmount(inputs, "suppliesPerSoldNight", 0)
        return expenses, {}
    if mode != "percent":
        raise ValueError("Choose percentages of sales or annual dollar budgets for operating expenses.")
    rates = {key.removesuffix("Pct"): readAmount(inputs, key, default, maximum=100)
             for key, default in DEFAULT_OPERATING_RATES.items()}
    return {line: totalRevenue * rate / 100 for line, rate in rates.items()}, rates


def operatingYear(inputs, rooms, year, terms):
    months = monthlyRevenue(inputs, rooms, year)
    roomRevenue = sum(m["roomRevenue"] for m in months)
    otherPct = readAmount(inputs, "otherIncomePct", .01, maximum=100)
    if otherPct == 100:
        raise ValueError("Other income must be below 100% of total revenue.")
    total = roomRevenue / (1 - otherPct / 100)
    expenses, expenseRates = departmentalExpenses(inputs, total, sum(m["soldNights"] for m in months))
    expenses["propertyTax"] = readAmount(inputs, "propertyTax")
    expenses["operatingPermit"] = readAmount(inputs, "operatingPermit", operatingPermit(rooms))
    expenseRates["franchise"] = readAmount(inputs, "franchisePct", terms["recurringPct"], maximum=100)
    expenses["franchise"] = total * expenseRates["franchise"] / 100
    for name, default in (("management", 4), ("insurance", 4)):
        expenses[name] = total * readAmount(inputs, name + "Pct", default, maximum=100) / 100
    expenses["otherOperating"] = readAmount(inputs, "otherOperating", 0)
    reserve = total * readAmount(inputs, "reservePct", 5, maximum=100) / 100
    beforeReserve = total - sum(expenses.values())
    guestTaxes = None
    if inputs.get("localLodgingPct") not in ("", None) and inputs.get("taxableRoomSharePct") not in ("", None):
        # Applies to room receipts subject to both taxes. Exempt stays are excluded.
        taxable = roomRevenue * readAmount(inputs, "taxableRoomSharePct", maximum=100) / 100
        stateRoom = taxable * .01
        localRoom = taxable * readAmount(inputs, "localLodgingPct", maximum=100) / 100
        salesTax = (taxable + stateRoom + localRoom) * .06
        guestTaxes = dict(stateLodging=stateRoom, localLodging=localRoom, salesTax=salesTax,
                          total=stateRoom+localRoom+salesTax)
    return dict(year=year, months=months, roomRevenue=roomRevenue, totalRevenue=total,
                otherIncome=total-roomRevenue, expenses=expenses, expenseRates=expenseRates,
                reserve=reserve, guestTaxes=guestTaxes,
                noiBeforeReserve=beforeReserve, noiAfterReserve=beforeReserve-reserve)


def monthlyLoanPayment(principal, ratePct, termYears):
    if not principal:
        return 0.0
    if termYears <= 0:
        raise ValueError("Enter a positive loan amortization term.")
    months = termYears * 12
    monthlyRate = ratePct / 1200
    if monthlyRate == 0:
        return principal / months
    return principal * monthlyRate / -expm1(-months * log1p(monthlyRate))


def annualLoan(balance, monthlyRate, payment, monthsRemaining):
    principal = interest = 0.0
    for month in range(min(12, max(0, monthsRemaining))):
        accrued = balance * monthlyRate
        repaid = balance if month + 1 == monthsRemaining else min(balance, max(0, payment - accrued))
        balance -= repaid
        interest += accrued
        principal += repaid
    return interest, principal, balance


def loanRateDetails(inputs):
    """Resolve the opening rate and preserve the Treasury observation used to calculate it."""
    if inputs.get("loanRate") not in (None, ""):
        return dict(loanRate=readAmount(inputs, "loanRate", maximum=100), loanRateIsOverride=True,
                    treasuryRate=None, treasuryDate=None, treasurySource=None)
    benchmark = inputs.get("treasuryRate")
    observed = inputs.get("treasuryDate")
    source = inputs.get("treasurySource")
    if benchmark in (None, ""):
        from pricing.treasuryRates import getTreasuryRate

        today = date.today()
        year = readAmount(inputs, "year", today.year, integer=True, maximum=9999)
        if year < 1:
            raise ValueError("Enter a valid project year.")
        asOf = date(year, 1, 1) if year < today.year else today
        observation = getTreasuryRate(asOf=asOf)
        if observation is not None:
            benchmark, observed, source = observation.rate, observation.date.isoformat(), observation.source
    if benchmark in (None, ""):
        if inputs.get("loanAmount") not in (None, ""):
            allEquity = readAmount(inputs, "loanAmount") == 0
        else:
            allEquity = readAmount(inputs, "ownerEquityPct", 20, maximum=100) == 100
        needsConstructionRate = (readAmount(inputs, "averageConstructionDebt", 0) > 0
                                 and inputs.get("constructionRate") in (None, ""))
        if allEquity and not needsConstructionRate:
            return dict(loanRate=0.0, loanRateIsOverride=False,
                        treasuryRate=None, treasuryDate=None, treasurySource=None)
        raise ValueError("Enter a lender rate or supply a dated 10-year Treasury yield for this project.")
    treasuryRate = readAmount({"treasuryRate": benchmark}, "treasuryRate", maximum=98)
    return dict(loanRate=treasuryRate + 2, loanRateIsOverride=False,
                treasuryRate=treasuryRate, treasuryDate=observed, treasurySource=source)


def openingLoanRate(inputs):
    return loanRateDetails(inputs)["loanRate"]


def loanPrincipal(inputs, totalCost):
    """A fixed lender amount overrides the percentage of project cost funded by the owner."""
    if inputs.get("loanAmount") not in (None, ""):
        principal = readAmount(inputs, "loanAmount")
        if principal > totalCost:
            raise ValueError("The operating loan exceeds the total investment.")
        return principal
    ownerShare = readAmount(inputs, "ownerEquityPct", 20, maximum=100)
    return totalCost * ((100 - ownerShare) / 100)


def firstBalloonBalance(principal, ratePct, termYears, balloonYears):
    """Principal due after regular payments through the end of the first balloon term."""
    balloonYears = readAmount({"balloonYears": balloonYears}, "balloonYears", maximum=10, integer=True)
    if 0 < balloonYears < 5:
        raise ValueError("Choose a balloon term of 5 to 10 years, or 0 for a fully amortizing loan.")
    if not principal or not balloonYears or balloonYears >= termYears:
        return 0.0
    payment = monthlyLoanPayment(principal, ratePct, termYears)
    balance = principal
    for elapsed in range(balloonYears):
        _, _, balance = annualLoan(balance, ratePct / 1200, payment, 12 * (termYears - elapsed))
    return balance


def calculateRoi(inputs):
    """Estimate the cost and return of a new hotel. Rates and returns use percentage points.

    The first calendar year starts when the hotel opens. A 12-month projection
    repeats in successive years unless an entry in yearInputs overrides that year.
    Depreciation is straight-line book depreciation. Reserves represent expected
    replacement spending and are excluded from distributable cash and exit NOI.
    """
    validateBuildInputs(inputs)
    rooms = readAmount(inputs, "rooms", integer=True)
    year = readAmount(inputs, "year", integer=True)
    hold = readAmount(inputs, "holdYears", 10, maximum=100, integer=True)
    if rooms < 1 or hold < 1 or year < 1 or year + hold > 9999:
        raise ValueError("Use positive rooms and holding period, and a valid forecast year.")
    brand = inputs.get("brand", "Independent")
    terms = franchiseTerms(brand, rooms)
    if inputs.get("franchisePct") not in (None, ""):
        actualPct = readAmount(inputs, "franchisePct", maximum=100)
        if actualPct != terms["recurringPct"]:
            terms["basis"] = f"Owner-entered franchise allowance is {actualPct:g}% of total operating revenue."
    if terms["disclosedPct"] is not None and terms["source"]:
        terms["basis"] += f" | 2026 disclosed royalty and program fees: {terms['disclosedPct']:g}% of room revenue."
    rateDetails = loanRateDetails(inputs)
    rate = rateDetails["loanRate"]
    costs, totalCost, remaining = projectCosts(inputs, terms, rate)
    loan = loanPrincipal(inputs, totalCost)
    equity = totalCost - loan
    term = readAmount(inputs, "loanYears", 25, maximum=100, integer=True)
    if loan and not term:
        raise ValueError("Enter the loan amortization term in years.")
    balloon = readAmount(inputs, "balloonYears", 7, maximum=10, integer=True)
    refinanceRate = readAmount(inputs, "refinanceRate", rate, maximum=100)
    payment = monthlyLoanPayment(loan, rate, term)
    firstBalloon = firstBalloonBalance(loan, rate, term, balloon)
    saleCost = readAmount(inputs, "saleCostPct", 2, maximum=100) / 100
    bases = []
    if all(inputs.get(key) not in (None, "") for key in ("buildingBasis", "ffeBasis")):
        for key, lifeKey, default in (("buildingBasis","buildingYears",39), ("ffeBasis","ffeYears",7)):
            life = readAmount(inputs, lifeKey, default, integer=True)
            if not life:
                raise ValueError("Depreciation life must be positive.")
            bases.append((readAmount(inputs, key), life))
        knownLand = readAmount(inputs, "landPrice", 0)
        if sum(b for b, _ in bases) > totalCost - knownLand + .01:
            raise ValueError("Depreciable basis exceeds the known non-land investment cost.")
    openingOffer = inputs.get("openingOffer")
    openingProfit = None
    if openingOffer not in (None, ""):
        openingProfit = readAmount(inputs, "openingOffer") * (1 - saleCost) - totalCost
    years = []
    regular = dict(inputs)
    overrides = inputs.get("yearInputs") or {}
    balance = loan
    activeRate = rate
    activePayment = payment
    balloonEvents = []
    for offset in range(hold + 1):
        operating = {**regular, **overrides.get(year + offset, overrides.get(str(year + offset), {}))}
        record = operatingYear(operating, rooms, year + offset, terms)
        if offset == 0 and regular.get("targetRoomRevenue") not in (None, ""):
            # Preserve the opening-year solution when availability changes in later years.
            firstMonth = record["months"][0]
            regular.update(occupancy=firstMonth["occupancy"], adr=firstMonth["adr"], targetRoomRevenue=None)
        if offset == hold:
            terminal = record["noiAfterReserve"]
            break
        record.update(loanRate=activeRate if balance else 0.0,
                      monthlyLoanPayment=activePayment if balance else 0.0,
                      balloonAmount=0.0, balloonAction=None)
        interest, principal, balance = annualLoan(balance, activeRate / 1200, activePayment, 12 * (term - offset))
        elapsed = offset + 1
        if balloon and balance > 0 and elapsed % balloon == 0:
            selling = elapsed == hold
            action = "sale" if selling else "refinance"
            if not selling:
                activeRate = refinanceRate
                activePayment = monthlyLoanPayment(balance, activeRate, term - elapsed)
            balloonEvents.append(dict(year=record["year"], amount=balance, action=action,
                                      rate=None if selling else activeRate,
                                      monthlyPayment=None if selling else activePayment))
            record.update(balloonAmount=balance, balloonAction=action)
        cash = record["noiAfterReserve"] - interest - principal
        dep = sum(b/life for b, life in bases if offset < life) if bases else None
        record.update(interest=interest, principal=principal, loanBalance=balance, cashAfterDebt=cash,
                      cashOnCash=cash / equity * 100 if equity else None, depreciation=dep,
                      accountingProfit=None if dep is None else record["noiBeforeReserve"]-interest-dep)
        years.append(record)
    cashTotal = fsum(r["cashAfterDebt"] for r in years)
    # Cash after debt already includes the principal repaid during ownership.
    # Only the remaining balance is payable at closing.
    neededAfterSellingCosts = fsum((equity, balance, -cashTotal))
    if neededAfterSellingCosts <= 0:
        breakEvenGross = 0.0
    elif saleCost < 1:
        breakEvenGross = neededAfterSellingCosts / (1 - saleCost)
    else:
        breakEvenGross = None
    exitReason = ""
    if terminal <= 0:
        exitReason = "Positive operating income after reserves is needed for a cap-rate sale estimate."
    exits = {}
    for cap in CAP_RATES:
        gross = terminal / (cap / 100) if not exitReason else None
        selling = gross * saleCost if gross is not None else None
        net = fsum((gross, -selling, -balance)) if gross is not None else None
        exits[cap] = dict(gross=gross, sellingCosts=selling, net=net,
                          profit=fsum((cashTotal, net, -equity)) if net is not None else None)
    return {**years[0], **rateDetails, "totalCost":totalCost, "remainingBudget":remaining, "equity":equity,
            "openingLoan":loan, "monthlyLoanPayment":payment, "loanYears":term,
            "ownerEquityPct":100 * equity / totalCost, "balloonYears":balloon, "refinanceRate":refinanceRate,
            "balloonEvents":balloonEvents, "firstBalloonAmount":firstBalloon,
            "firstBalloonYear":year + balloon - 1 if firstBalloon else None,
            "costs":costs, "years":years, "exitValues":exits, "openingProfit":openingProfit,
            "exitReason":exitReason, "breakEvenGross":breakEvenGross, "saleCostPct":saleCost * 100,
            "terminalNoi":terminal, "cashTotal":cashTotal, "exitDebt":balance, "franchiseTerms":terms}

