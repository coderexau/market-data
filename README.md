# market-data
Free data robot for Rex's Market Watch. GitHub runs `fetch.py` every weekday morning and Saturday (Melbourne time). It downloads figures straight from FRED, Yahoo Finance (Stooq as backup), the RBA, Robert Shiller's data and WorldPERatio, checks them, and saves them in `data/`. `data/manifest.json` shows the latest date of each series and any problem.

To add a stock, add its Yahoo symbol to `watchlist.txt`. To run it now: Actions tab → Update market data → Run workflow.
