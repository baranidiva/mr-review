def money(amount_cents):
    return "%d.%02d" % (amount_cents // 100, amount_cents % 100)
