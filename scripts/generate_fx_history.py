"""Write Orvane's synthetic FX flow history and payroll register (ORDER PERMUTATIO-10).

The generator lives in ``permutatio/fx_history.py`` so the tests and the demo can build a
longer, labelled history in memory. SIMULATOR, NO REAL MONEY, NOT A BANK.
"""

from permutatio.fx_history import main

if __name__ == "__main__":
    main()
